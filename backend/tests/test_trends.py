"""Google Trends: parsing, spike vs sustained, caching, scoring impact."""
from datetime import date, datetime, timedelta, timezone

from app.winners import trends
from app.winners.collectors.base import AdRecord
from app.winners.scoring import aggregate, score, trend_status

TODAY = date(2026, 10, 28)
NOW = datetime(2026, 10, 28, tzinfo=timezone.utc)


def series(vals):
    start = date(2025, 11, 2)
    return [{"date": (start + timedelta(weeks=i)).isoformat(), "value": v} for i, v in enumerate(vals)]


def test_parse_apify_item_drops_partial_week():
    item = {"searchTerm": "posture corrector", "interestOverTime_timelineData": [
        {"time": "1673136000", "value": [40]}, {"time": "1673740800", "value": [55]},
        {"time": "1674345600", "value": [60], "isPartial": True}]}
    pts = trends.series_from_item(item)
    assert [p["value"] for p in pts] == [40, 55]


def test_rising_falling_spike_low():
    assert trends.analyze(series([20] * 40 + [20] * 8 + [40, 45, 50, 55]))["status"] == "rising"
    assert trends.analyze(series([60] * 40 + [60] * 8 + [20, 22, 18, 25]))["status"] == "falling"
    spike = trends.analyze(series([5] * 46 + [8, 15, 100, 70, 40, 30]))
    assert spike["status"] == "spike" and spike["peak_weeks_ago"] <= 6
    assert trends.analyze(series([1, 0, 2] * 17 + [1]))["status"] == "low"
    assert trends.analyze(series([0] * 52))["status"] == "no_data"
    assert trends.analyze(series([30] * 52))["status"] == "stable"


def test_cache_ttl():
    assert trends.needs_refresh(None, TODAY)
    assert not trends.needs_refresh({"at": "2026-10-25"}, TODAY)
    assert trends.needs_refresh({"at": "2026-10-01"}, TODAY)
    assert trends.geo_for("UK") == "GB" and trends.geo_for("FR") == "FR"


async def test_step_fetches_only_stale_and_maps_terms(monkeypatch):
    prods = {
        "a": ({"title": "Posture Corrector", "attributes": {}}, []),
        "b": ({"title": "LED Projector", "attributes": {"trends": {"US": {"at": "2026-10-27", "status": "stable"}}}}, []),
    }
    saved = []

    async def fetch(terms, market):
        assert terms == ["posture corrector"]
        return {"posture corrector": series([20] * 48 + [40, 45, 50, 55])}

    async def save(pid, market, data):
        saved.append((pid, data["status"]))
    monkeypatch.setattr(trends, "trends_on", lambda: True)
    monkeypatch.setattr(trends, "llm_available", lambda: False)
    monkeypatch.setattr(trends, "fetch", fetch)
    monkeypatch.setattr(trends, "save", save)
    stats: dict = {}
    got = await trends.trends_step("US", ["a", "b"], prods, TODAY, stats)
    assert saved == [("a", "rising")] and set(got) == {"a", "b"}
    assert stats == {"trends_cached": 1, "trends_fetched": 1}


def _ads():
    return [AdRecord(platform="meta", external_id=f"m{i}", market="US", advertiser_id=f"s{i}",
                     started_at=NOW - timedelta(days=40)) for i in range(4)]


def test_search_signal_moves_demand_and_trend():
    base = score(aggregate(_ads(), now=NOW, sell_price_usd=30, cost_usd=6))
    rising = score(aggregate(_ads(), now=NOW, sell_price_usd=30, cost_usd=6, search_status="rising",
                             search_growth=1.6, search_level=40, search_term="posture corrector", search_geo="US"))
    falling = score(aggregate(_ads(), now=NOW, sell_price_usd=30, cost_usd=6, search_status="falling",
                              search_growth=0.5, search_level=10, search_term="x", search_geo="US"))
    assert rising.breakdown["demand"] > falling.breakdown["demand"]
    assert rising.signals["trend"] == "growing" and "60%" in rising.signals["trend_why"]
    texts = " ".join(e["text"] for e in rising.signals["criteria"]["demand"]["evidence"])
    assert "Google searches rising in US" in texts and "not sales" in texts
    assert base.signals["trend"] in ("stable", "unknown")


def test_spike_is_its_own_trend_and_lowers_sustainability():
    sig = aggregate(_ads(), now=NOW, search_status="spike", search_growth=4.0, search_level=60, search_term="x")
    assert trend_status(sig)[0] == "spike"
    res = score(sig)
    assert any("spike" in e["text"] for e in res.signals["criteria"]["risk"]["evidence"])


async def test_async_actor_run_polls_until_done(monkeypatch):
    import httpx
    from app import config
    from app.winners.collectors import apify
    calls = []

    class R:
        def __init__(self, code, data):
            self.status_code, self._d, self.text = code, data, ""

        def json(self):
            return self._d

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, **k):
            calls.append(("post", url))
            assert "Bearer tok" in k["headers"]["Authorization"] and "token" not in (k.get("params") or {})
            return R(201, {"data": {"id": "run1", "status": "RUNNING"}})

        async def get(self, url, **k):
            calls.append(("get", url))
            if url.endswith("/actor-runs/run1"):
                n = sum(1 for c in calls if c[1].endswith("run1"))
                return R(200, {"data": {"id": "run1", "status": "SUCCEEDED" if n >= 2 else "RUNNING",
                                        "defaultDatasetId": "ds1"}})
            return R(200, [{"searchTerm": "x", "interestOverTime_timelineData": []}])

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(config, "APIFY_TOKEN", "tok")
    items = await apify.run_actor_async("apify~google-trends-scraper", {"searchTerms": ["x"]})
    assert items == [{"searchTerm": "x", "interestOverTime_timelineData": []}]
    assert calls[-1][1].endswith("/datasets/ds1/items")


async def test_apify_hard_limit_is_reported_clearly(monkeypatch):
    import httpx
    import pytest
    from app import config
    from app.winners.collectors import apify

    class R:
        status_code = 403
        text = '{"error":{"type":"platform-feature-disabled","message":"Monthly usage hard limit exceeded"}}'

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k): return R()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(config, "APIFY_TOKEN", "tok")
    monkeypatch.setattr(apify, "_blocked", None)
    with pytest.raises(apify.ApifyLimitError, match="monthly usage hard limit"):
        await apify.run_actor("curious_coder~facebook-ads-library-scraper", {})
    with pytest.raises(apify.ApifyLimitError):            # later calls fail fast, no request
        await apify.run_actor_async("apify~google-trends-scraper", {})
    monkeypatch.setattr(apify, "_blocked", None)


async def test_meta_count_is_the_whole_budget(monkeypatch):
    """The Ad Library actor's "count" is the total for the run: it must be the
    market's whole budget, not budget / number of URLs (that gave ~25 ads)."""
    from app import config
    from app.winners.collectors import apify
    from app.winners.markets import get_market
    sent = {}

    async def fake_run(actor, payload, timeout=600):
        sent.update(payload)
        return []
    monkeypatch.setattr(apify, "run_actor", fake_run)
    monkeypatch.setattr(config, "APIFY_META_MAX", 150)
    await apify.ApifyMetaCollector().collect(get_market("US"))
    assert sent["count"] == 150
    # 3 rotated phrases for fresh ads + the lead phrase without a date filter,
    # with the budget split across them so one phrase can't use it all
    urls = [u["url"] for u in sent["urls"]]
    assert len(urls) == config.META_TERMS_PER_RUN + 1
    assert sum("start_date[min]=" in u for u in urls) == config.META_TERMS_PER_RUN
    assert sent["limitPerSource"] * len(urls) >= 150
    phrases = {u.split("&q=")[1].split("&")[0] for u in urls}
    assert len(phrases) == config.META_TERMS_PER_RUN


async def test_paid_sources_skipped_when_scraped_recently(monkeypatch):
    from app.winners import pipeline, store

    class Paid:
        name, paid = "apify_meta", True
        calls = 0

        async def collect(self, market):
            Paid.calls += 1
            return []

    async def recent(m):
        return 3.0

    async def noop(*a, **k):
        return 1 if a and a[0] == "US" else None

    monkeypatch.setattr(store, "hours_since_collected", recent)
    monkeypatch.setattr(store, "start_run", noop)
    monkeypatch.setattr(store, "finish_run", noop)

    async def skip(*a, **k):
        return None
    for fn in ("extract_step", "enrich_step", "score_step"):
        monkeypatch.setattr(pipeline, fn, skip)
    res = await pipeline.run_market("US", collectors=[Paid()])
    assert Paid.calls == 0 and "already scraped" in res["stats"]["collect_skipped"]
    res = await pipeline.run_market("US", collectors=[Paid()], collect="always")
    assert Paid.calls == 1
    res = await pipeline.run_market("US", collectors=[Paid()], collect="never")
    assert Paid.calls == 1 and "no scraping" in res["stats"]["collect_skipped"]


# ── API-based actor (signalbench) + fallback + partial results ──────────────
def test_series_from_signalbench_item():
    item = {"searchTerm": "ski guards", "interestOverTime": [
        {"date": "Dec 28 – Jan 3, 2026", "value": 40, "isPartial": False},
        {"date": "Jan 4 – 10, 2026", "value": 55, "isPartial": False},
        {"date": "Jan 11 – 17, 2026", "value": 61, "isPartial": True}]}
    assert trends.series_from_item(item) == [{"date": "2025-12-28", "value": 40},
                                             {"date": "2026-01-04", "value": 55}]


def test_parse_week_labels():
    assert str(trends._parse_label("Jun 15 – 21, 2025")) == "2025-06-15"
    assert str(trends._parse_label("Dec 28, 2025 – Jan 3, 2026")) == "2025-12-28"
    assert str(trends._parse_label("2026-03-01")) == "2026-03-01"
    assert trends._parse_label("nonsense") is None


def test_payload_per_actor():
    fast = trends._payload("signalbench~google-trends-scraper", ["a"], "UK")
    assert fast["geo"] == "GB" and fast["includeRelatedQueries"] is False and fast["timeRange"] == "today 12-m"
    slow = trends._payload("apify~google-trends-scraper", ["a"], "US")
    assert slow["maxRequestRetries"] == 1 and slow["pageLoadTimeoutSecs"] == 60


async def test_fetch_falls_back_for_missing_terms(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "APIFY_TRENDS_ACTOR", "signalbench~google-trends-scraper")
    monkeypatch.setattr(config, "APIFY_TRENDS_FALLBACK", "apify~google-trends-scraper")
    pts = [{"date": f"2026-0{1 + i // 4}-0{1 + i % 4}", "value": 10 + i} for i in range(12)]
    calls = []

    async def run(actor, payload, max_wait=900, keep_partial=False):
        calls.append((actor, payload["searchTerms"], keep_partial))
        if actor.startswith("signalbench"):
            return [{"searchTerm": "a", "interestOverTime": pts}, {"searchTerm": "b", "interestOverTime": []}]
        return [{"searchTerm": "b", "interestOverTime_timelineData": [{"time": 1767225600, "value": [7]}]}]
    monkeypatch.setattr(trends, "run_actor_async", run)
    got = await trends.fetch(["a", "b"], "US")
    assert set(got) == {"a", "b"} and len(got["a"]) == 12
    assert calls == [("signalbench~google-trends-scraper", ["a", "b"], True),
                     ("apify~google-trends-scraper", ["b"], True)]


async def test_apify_keeps_partial_results_of_a_stopped_run(monkeypatch):
    import httpx
    from app import config
    from app.winners.collectors import apify

    class R:
        def __init__(self, code, data): self.status_code, self._d, self.text = code, data, ""
        def json(self): return self._d
    posts = []

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **k):
            posts.append(url)
            return R(201, {"data": {"id": "run9", "status": "RUNNING", "defaultDatasetId": "ds9"}})
        async def get(self, url, **k):
            if url.endswith("/actor-runs/run9"):
                return R(200, {"data": {"id": "run9", "status": "RUNNING", "defaultDatasetId": "ds9"}})
            return R(200, [{"searchTerm": "done-before-stop"}])

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(config, "APIFY_TOKEN", "tok")
    monkeypatch.setattr(apify, "_blocked", None)
    assert await apify.run_actor_async("x~y", {}, max_wait=60) == []
    assert await apify.run_actor_async("x~y", {}, max_wait=60, keep_partial=True) == [{"searchTerm": "done-before-stop"}]
    assert any(u.endswith("/actor-runs/run9/abort") for u in posts)


# ── saved search interest counts before the repick cooldown ─────────────────
def test_saved_for_scoring_ignores_missing_old_or_broken_data():
    def prod(at):
        return {"attributes": {"trends": {"UK": {"at": at, "status": "stable", "level": 36}}}}
    assert trends.saved_for_scoring(prod("2026-10-21"), "UK", TODAY)["level"] == 36   # past the TTL, still counts
    assert trends.saved_for_scoring(prod("2026-10-14"), "UK", TODAY)                  # 14 days: last day
    assert trends.saved_for_scoring(prod("2026-10-13"), "UK", TODAY) is None
    assert trends.saved_for_scoring(prod("not a date"), "UK", TODAY) is None
    assert trends.saved_for_scoring(prod("2026-10-27"), "FR", TODAY) is None          # other market's data
    assert trends.saved_for_scoring({"attributes": None}, "UK", TODAY) is None


async def _run_score_step(monkeypatch, saved, fresh=None):
    """score_step for one product picked 3 days ago (the UK Travel Charger case)."""
    from app.winners import photos, pipeline, store
    now = datetime.now(timezone.utc)
    day = now.date()
    attrs = {"physical": True, "wow": 6, "problem": 7, "demo3s": True, "upsell": 4, "brandable": 6,
             "ip_risk": "none", "fragile_heavy": False, "seasonal": False}
    if saved:
        age, data = saved
        attrs["trends"] = {"UK": {"at": (day - timedelta(days=age)).isoformat(), "term": "travel charger",
                                  "geo": "GB", "growth": 1.0, **data}}
    prod = {"id": "p", "title": "Travel Charger", "category": None, "price_usd": None, "cost_usd": 2.16,
            "cost_estimated": False, "image_url": "x", "product_url": None, "attributes": attrs}
    ad = AdRecord(platform="tiktok_organic", external_id="v1", market="UK", advertiser_id="c1",
                  views=3_500_000, likes=70_000, started_at=now - timedelta(days=9), last_seen_at=now)
    out: dict = {"asked": []}

    async def none(*a, **k):
        return None

    async def empty(*a, **k):
        return {}

    async def products(m):
        return {"p": (prod, [ad])}

    async def picks(m, d):
        return {"p": day - timedelta(days=3)}

    async def step(market, ranked, products, today, stats, limit=None):
        out["asked"].append(list(ranked))
        return {"p": fresh} if fresh and "p" in ranked else {}

    async def save_score(pid, market, d, res):
        out["res"] = res
        return "s"

    async def save_winners(market, d, chosen, ids):
        out["picked"] = [pid for pid, *_ in chosen]

    async def photo(*a, **k):
        return True

    async def refreshed(*a, **k):
        return 0
    for name, fn in {"market_products_with_ads": products, "last_picks": picks, "paid_ads_history": empty,
                     "claimed_ads": empty, "save_score": save_score, "save_winners": save_winners,
                     "record_ad_signal": none}.items():
        monkeypatch.setattr(store, name, fn)
    monkeypatch.setattr(photos, "ensure_photo", photo)
    monkeypatch.setattr(pipeline, "refresh_expired_covers", refreshed)
    monkeypatch.setattr(pipeline, "trends_step", step)
    monkeypatch.setattr(pipeline, "verify_step", empty)
    monkeypatch.setattr(pipeline, "angles_step", none)
    monkeypatch.setattr(pipeline, "llm_available", lambda: False)
    await pipeline.score_step("UK", day, {}, [])
    return out


async def test_cooldown_is_decided_with_saved_search_points(monkeypatch):
    without = await _run_score_step(monkeypatch, None)
    assert without["res"].total < 70 and without["picked"] == []
    assert without["res"].excluded.startswith("already picked")

    out = await _run_score_step(monkeypatch, (7, {"status": "stable", "level": 36}))
    assert out["res"].total >= 70 and out["res"].excluded is None
    assert out["res"].signals["still_winning"] is True
    assert out["picked"] == ["p"]
    assert out["asked"][0] == ["p"]          # so its week-old data gets refreshed


async def test_too_old_search_data_does_not_rescue_a_product(monkeypatch):
    out = await _run_score_step(monkeypatch, (15, {"status": "stable", "level": 36}))
    assert out["picked"] == [] and out["res"].signals["search_status"] is None


async def test_refreshed_search_data_replaces_the_saved_one(monkeypatch):
    fresh = {"status": "falling", "growth": 0.5, "level": 5, "term": "travel charger", "geo": "GB"}
    out = await _run_score_step(monkeypatch, (7, {"status": "stable", "level": 36}), fresh)
    assert out["res"].signals["search_status"] == "falling"
    assert out["res"].total < 70 and out["picked"] == []
