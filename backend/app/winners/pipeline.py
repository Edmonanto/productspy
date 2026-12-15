"""One market, one day:

    collect -> store ads -> name + dedupe products -> price & cost
            -> aggregate signals -> score -> pick 5-10 winners

Each step catches its own failures: a blocked collector or a failed price
lookup makes the run "partial", never empty-handed.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from app import config

from . import photos, store
from .collectors import Collector, active_collectors
from .enrich import fetch_selling_price, fetch_supplier_cost
from .angles import angles_step
from .trends import saved_for_scoring, trends_step
from .extract import cluster_keys, guess_products_detailed
from .filters import is_catalog_template, non_product_advertiser, non_product_reason, too_vague
from .markets import get_market
from .scoring import MAX_PICKS, aggregate, pick_winners, score
from .llm import llm_available
from .verify import CANDIDATES, VERSION as VERIFY_VERSION, ad_key, verify_product

VIDEOS_PER_PRODUCT = 3            # TikTok covers refreshed per candidate without a confirmed photo
PHOTO_CANDIDATES = MAX_PICKS + 5   # photos checked per run, best-ranked first

log = logging.getLogger("winners")


def _attrs(value) -> dict:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return {}
    return value or {}


async def collect_step(market_code: str, collectors: list[Collector], stats: dict, errors: list) -> None:
    market = get_market(market_code)
    for c in collectors:
        try:
            records = await c.collect(market)
            for rec in records:
                await store.upsert_ad(rec)
            stats[f"collected_{c.name}"] = len(records)
            log.info("[%s] %s: %d records", market_code, c.name, len(records))
        except Exception as exc:  # one blocked source must not kill the run
            log.exception("[%s] collector %s failed", market_code, c.name)
            errors.append({"step": c.name, "error": str(exc)[:500]})


def _rejected_from(ad: AdRecord) -> set[str]:
    raw = ad.raw or {}
    out = {str(x) for x in (raw.get("rejected_from_all") or []) if x}
    if raw.get("rejected_from"):
        out.add(str(raw["rejected_from"]))
    return out


async def extract_step(market_code: str, stats: dict) -> None:
    rows = await store.unlinked_ads(market_code)
    if not rows:
        stats["linked_ads"] = 0
        return
    # App / media brands (Canva, short-drama apps...) never sell a product: skip the AI.
    blocked = [str(r["id"]) for r in rows
               if non_product_advertiser(r.get("advertiser_name")) or is_catalog_template(r.get("ad_text"))]
    if blocked:
        await store.mark_not_product(blocked)
        rows = [r for r in rows if str(r["id"]) not in set(blocked)]
    stats["blocked_advertisers"] = len(blocked)
    if not rows:
        stats["linked_ads"] = 0
        return
    ads = [store.row_to_ad(r) for r in rows]
    detailed = await guess_products_detailed(ads)
    # The AI's product name must not be an app, service or digital item.
    detailed = [((None, True) if g is not None and non_product_reason(g.name, g.category) else (g, ai))
                for g, ai in detailed]
    guesses = cluster_keys([g for g, _ in detailed], await store.existing_keys())
    touched, not_products, unknown = set(), [], 0
    for row, ad, guess, (_, by_ai) in zip(rows, ads, guesses, detailed):
        if guess is None:
            if by_ai:            # the AI said it isn't a product: never look again
                not_products.append(str(row["id"]))
            else:                # heuristics couldn't tell: retry next run
                unknown += 1
            continue
        product_id = await store.upsert_product(guess, ad)
        if product_id in _rejected_from(ad):   # the check already said: not this product
            not_products.append(str(row["id"]))
            continue
        await store.link_ad(str(row["id"]), product_id)
        touched.add(product_id)
    await store.mark_not_product(not_products)
    stats["linked_ads"] = len(rows) - len(not_products) - unknown
    stats["unidentified_ads"] = unknown
    stats["products_touched"] = len(touched)


def extract_health(stats: dict, errors: list, ai: bool) -> None:
    """New ads that couldn't be turned into products are retried every night,
    silently — so say it when that is every one of them. Without this, a
    worker missing its AI key reports "ok" for days while products starve of
    Facebook data and every score flattens out."""
    stats["ai_extract"] = "on" if ai else "off"
    unknown, linked = int(stats.get("unidentified_ads") or 0), int(stats.get("linked_ads") or 0)
    if not unknown:
        return
    if not ai:
        errors.append({"step": "extract", "error":
            f"No AI key on the nightly worker, so {unknown} new ads could not be turned into products. "
            "Set ANTHROPIC_API_KEY or OPENAI_API_KEY for the productspy-winners cron service "
            "(env group 'ProductSpy Env')."})
    elif linked == 0:
        errors.append({"step": "extract", "error":
            f"The AI named none of the {unknown} new ads (calls failed or were skipped by the daily cap) "
            "— see api_usage and the worker logs."})


async def enrich_step(market_code: str, stats: dict) -> None:
    market = get_market(market_code)
    done = 0
    for p in await store.products_needing_price(market_code):
        info = await fetch_selling_price(p["url"], market.currency)
        supplier = await fetch_supplier_cost(p["title"])
        cost, estimated = (supplier["cost_usd"], False) if supplier else (None, False)
        if cost is None:
            est = _attrs(p["attributes"]).get("est_cost_usd")
            if est:
                cost, estimated = float(est), True
        await store.save_prices(
            str(p["id"]), info.get("price_usd") if info else None, cost, estimated,
            info.get("image") if info else None,
        )
        if supplier:
            await store.add_supplier(str(p["id"]), supplier["platform"],
                                     supplier["supplier_url"], supplier["cost_usd"])
        done += 1
    stats["priced"] = done


def _opt_bool(v):
    return None if v is None else bool(v)


def _signals(prod, ads, day: date, now: datetime, last, history: list | None = None,
             search: dict | None = None) -> "object":
    attrs = _attrs(prod["attributes"])
    ai_seen = "physical" in attrs          # attributes written by the AI pass
    return aggregate(
        ads, now=now,
        sell_price_usd=float(prod["price_usd"]) if prod["price_usd"] is not None else None,
        cost_usd=float(prod["cost_usd"]) if prod["cost_usd"] is not None else None,
        cost_estimated=bool(prod["cost_estimated"]),
        wow=attrs.get("wow"), problem=attrs.get("problem"), demo3s=_opt_bool(attrs.get("demo3s")),
        upsell=attrs.get("upsell"), brandable=attrs.get("brandable"),
        ip_risk=attrs.get("ip_risk") or ("none" if ai_seen else None),
        restricted=bool(attrs.get("restricted")),
        fragile_heavy=_opt_bool(attrs.get("fragile_heavy")) if ai_seen else None,
        seasonal=_opt_bool(attrs.get("seasonal")) if ai_seen else None,
        physical=attrs.get("physical", True) is not False
                 and not non_product_reason(prod["title"], prod.get("category")),
        last_picked_days_ago=(day - last).days if last else None,
        paid_ads_history=list(history or []),
        search_status=(search or {}).get("status"), search_growth=(search or {}).get("growth"),
        search_level=(search or {}).get("level"), search_term=(search or {}).get("term"),
        search_geo=(search or {}).get("geo"),
    )


async def verify_step(market_code: str, products: dict, results: dict, stats: dict,
                      day: date, now: datetime, picked: dict,
                      history: dict | None = None, searches: dict | None = None,
                      names: dict | None = None, claimed: dict | None = None) -> set[str]:
    """Make sure the ads behind the leading products really advertise them.

    Returns the ids of products whose ads have all been checked (this run or
    an earlier one). Products that aren't physical products are excluded.
    history / searches are the paid-ads time series and Google Trends data the
    product was scored with; a rescore after rejecting ads keeps them.
    claimed maps an ad key to the product it was already matched to (store.claimed_ads):
    one ad sells one product, so an ad matched elsewhere is taken off this product.
    Verdicts from older rules (attributes.verify_version < VERSION) are not trusted:
    those ads are checked again.
    """
    history = history or {}
    searches = searches or {}
    names = names if names is not None else {}
    ranked = sorted((pid for pid, (r, _) in results.items() if not r.excluded),
                    key=lambda pid: results[pid][0].total, reverse=True)[:CANDIDATES]
    claimed = dict(claimed or {})
    rejected = renamed = dropped = elsewhere = rehomed = 0
    verified: set[str] = set()
    for pid in ranked:
        prod, ads = products[pid]
        attrs = _attrs(prod["attributes"])
        taken = [a for a in ads if claimed.get(ad_key(a), pid) != pid]
        if taken:
            # the ad sells the product it was matched to: move it there, so that
            # product keeps the ad in its score instead of the ad being lost
            by_owner: dict[str, list] = {}
            for a in taken:
                by_owner.setdefault(claimed[ad_key(a)], []).append(a)
            for owner, moved in by_owner.items():
                await store.move_ads(market_code, owner, moved)
            elsewhere += len(taken)
            ads = [a for a in ads if a not in taken]
            products[pid] = (prod, ads)
            if not ads:
                res = score(_signals(prod, [], day, now, picked.get(pid)))
                res.excluded = "its ads show other products"
                results[pid] = (res, [])
                continue
            results[pid] = (score(_signals(prod, ads, day, now, picked.get(pid),
                                           history.get(pid), searches.get(pid))), ads)
        current = attrs.get("verify_version") == VERIFY_VERSION
        verdict = await verify_product(prod["title"], ads,
                                       set(attrs.get("verified_ads") or []) if current else set())
        if verdict.not_product:
            await store.reject_ads(market_code, pid, ads)
            await store.mark_not_physical(pid)
            res = score(_signals(prod, [], day, now, picked.get(pid)))
            res.excluded = "not a physical product"
            results[pid] = (res, [])
            dropped += 1
            continue
        if verdict.verified:
            verified.add(pid)
            for a in verdict.keep:
                claimed.setdefault(ad_key(a), pid)
        if not verdict.checked:
            continue
        if verdict.reject:
            keep_for_later = [a for a in verdict.reject if a in verdict.rehome]
            drop = [a for a in verdict.reject if a not in verdict.rehome]
            if keep_for_later:
                await store.rehome_ads(market_code, pid, keep_for_later)
                rehomed += len(keep_for_later)
            if drop:
                await store.reject_ads(market_code, pid, drop)
            rejected += len(verdict.reject)
        await store.mark_verified(
            pid, [ad_key(a) for a in verdict.keep],
            verdict.best.thumbnail_url if verdict.best and verdict.best.thumbnail_url else None,
            verdict.name if verdict.name and verdict.name != prod["title"] else None,
        )
        if verdict.name and verdict.name != prod["title"]:
            names[pid] = verdict.name
            renamed += 1
        if not verdict.keep:
            res = score(_signals(prod, [], day, now, picked.get(pid)))
            res.excluded = "its ads don't show this product"
            results[pid] = (res, [])
            verified.discard(pid)
        elif verdict.reject:
            sig = _signals(prod, verdict.keep, day, now, picked.get(pid),
                           history.get(pid), searches.get(pid))
            results[pid] = (score(sig), verdict.keep)
    stats["ads_rejected"] = rejected
    stats["ads_on_other_product"] = elsewhere     # moved to the product they were matched to
    stats["ads_rehomed"] = rehomed                # will join the product they really sell
    stats["renamed"] = renamed
    stats["not_products_dropped"] = dropped
    stats["verified"] = len(verified)
    return verified


def _get(row, key: str):
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


async def refresh_expired_covers(market_code: str, ranked: list[str], results: dict) -> int:
    """Leading candidates with no stored photo whose pictures come from TikTok
    videos: those cover links expire, so re-fetch the videos (one Apify run)
    and use the fresh covers. Without this the best-scoring products were
    dropped every night as "no photo that shows this product"."""
    from .collectors.apify import refresh_tiktok_videos
    need: list = []
    for pid in ranked[: PHOTO_CANDIDATES * 4]:
        if len(need) >= config.PHOTO_REFRESH_MAX:
            break
        have = await photos.stored(pid)
        if have and have["ai_checked"]:      # a photo the AI confirmed: nothing to refresh
            continue
        # Several videos: one cover often shows only the creator, another the product.
        videos = [a for a in results[pid][1] if a.platform == "tiktok_organic" and a.ad_url]
        need.extend(sorted(videos, key=lambda a: -(a.views or 0))[:VIDEOS_PER_PRODUCT])
    need = need[: config.PHOTO_REFRESH_MAX]
    if not need:
        return 0
    fresh = await refresh_tiktok_videos([a.ad_url for a in need], market_code)
    n = 0
    for a in need:
        rec = fresh.get(a.external_id)
        if rec and rec.thumbnail_url:
            a.thumbnail_url = rec.thumbnail_url
            await store.upsert_ad(rec)
            n += 1
    return n


async def score_step(market_code: str, day: date, stats: dict, errors: list | None = None) -> None:
    errors = errors if errors is not None else []
    now = datetime.now(timezone.utc)
    products = await store.market_products_with_ads(market_code)
    picked = await store.last_picks(market_code, day)
    # Catalog-template ads never back a single product (see filters.is_catalog_template).
    template_ads = {pid: [a for a in ads if is_catalog_template(a.ad_text)] for pid, (_, ads) in products.items()}
    for pid, bad in template_ads.items():
        if bad:
            await store.reject_ads(market_code, pid, bad)
            prod, ads = products[pid]
            products[pid] = (prod, [a for a in ads if not is_catalog_template(a.ad_text)])
    products = {pid: v for pid, v in products.items() if v[1]}
    stats["template_ads_removed"] = sum(len(v) for v in template_ads.values())
    history = await store.paid_ads_history(market_code, list(products), day)
    # Saved Google search interest counts from the first pass: the repick cooldown
    # (scoring.STILL_WINNING_SCORE) is decided on this score, and a product it
    # excludes never reaches trends_step below. Scored without its search points,
    # a 73 looked like a 69 and left the list.
    searches: dict = {}
    for pid, (prod, _) in products.items():
        saved = saved_for_scoring(prod, market_code, day)
        if saved:
            searches[pid] = saved
    stats["trends_saved_used"] = len(searches)
    results: dict = {}
    for pid, (prod, ads) in products.items():
        results[pid] = (score(_signals(prod, ads, day, now, picked.get(pid), history.get(pid),
                                       searches.get(pid))), ads)

    # Fetch or refresh it for the strongest candidates, then rescore them with it.
    try:
        ranked = sorted((pid for pid, (r, _) in results.items() if not r.excluded),
                        key=lambda pid: results[pid][0].total, reverse=True)
        fresh = await trends_step(market_code, ranked, products, day, stats)
        searches.update(fresh)
        for pid, data in fresh.items():
            prod, ads = products[pid]
            results[pid] = (score(_signals(prod, ads, day, now, picked.get(pid), history.get(pid), data)), ads)
    except Exception as exc:
        log.warning("[%s] google trends skipped: %s", market_code, exc)
        errors.append({"step": "google_trends", "error": str(exc)[:500]})

    verified: set[str] | None = None
    names: dict[str, str] = {}      # product id -> specific name the check gave it
    try:
        leaders = sorted((pid for pid, (r, _) in results.items() if not r.excluded),
                         key=lambda pid: results[pid][0].total, reverse=True)[:CANDIDATES]
        claimed = await store.claimed_ads(sorted({ad_key(a) for pid in leaders for a in products[pid][1]}))
        verified = await verify_step(market_code, products, results, stats, day, now, picked,
                                     history, searches, names, claimed)
    except Exception as exc:   # a failed check must not cost the day's picks
        log.exception("[%s] verification failed", market_code)
        errors.append({"step": "verify", "error": str(exc)[:300]})
    if llm_available() and not verified and any(not r.excluded for r, _ in results.values()):
        # Silent before: every check failed, so picks were shown with ads that
        # were never matched to the product.
        errors.append({"step": "verify", "error":
            "No product's ads could be checked against the product today — picks are unverified. "
            "See the 'verify' line in api_usage and the worker logs."})

    def title(pid: str) -> str:
        return names.get(pid) or products[pid][0]["title"]

    # A category name ("Necklace", "Kitchen Gadget") groups different items: its
    # numbers don't describe one product, so it is never picked.
    vague = 0
    for pid, (res, _) in results.items():
        if not res.excluded and too_vague(title(pid)):
            res.excluded = "name too vague: its ads show different items"
            vague += 1
    stats["too_vague"] = vague

    # With an AI key, only products whose ads were all checked can be picked —
    # so every pick is backed by ads that really sell it. (If the AI was down
    # and nothing could be checked, fall back to the unchecked ranking rather
    # than show an empty day.)
    if llm_available() and verified:
        for pid, (res, ads) in results.items():
            if pid not in verified and not res.excluded:
                res.excluded = "ads not checked yet"

    # Every pick needs a photo that really shows the product, stored by us so it
    # never expires (photos.py). Checked for the leading candidates only; a
    # product with no photo of itself is not picked.
    ranked = sorted((pid for pid, (r, _) in results.items() if not r.excluded),
                    key=lambda pid: results[pid][0].total, reverse=True)
    try:
        stats["photos_refreshed"] = await refresh_expired_covers(market_code, ranked, results)
    except Exception:
        log.exception("[%s] tiktok cover refresh failed", market_code)
    photo_ok: set[str] = set()
    no_image = 0
    for pid in ranked:
        if len(photo_ok) >= PHOTO_CANDIDATES:
            break
        res, ads = results[pid]
        prod = products[pid][0]
        try:
            ok = await photos.ensure_photo(pid, title(pid), prod["image_url"], ads, _get(prod, "product_url"))
        except Exception:   # our side failed (DB, Pillow...): don't empty the day over it
            log.exception("[%s] photo check failed for %s", market_code, pid)
            ok = bool(prod["image_url"])
        if ok:
            photo_ok.add(pid)
        else:
            res.excluded = "no photo that shows this product"
            no_image += 1
    stats["no_image"] = no_image
    stats["photos_ok"] = len(photo_ok)

    scored, score_ids = [], {}
    for pid, (res, ads) in results.items():
        score_ids[pid] = await store.save_score(pid, market_code, day, res)
        scored.append((pid, res))
        sig = res.signals or {}
        # Product pages elsewhere in the app read ad_signals.
        if sig.get("meta_ads"):
            await store.record_ad_signal(pid, "facebook", sig.get("advertisers") or sig["meta_ads"])
        if sig.get("tiktok_ads"):
            await store.record_ad_signal(pid, "tiktok", sig["tiktok_ads"])

    chosen = pick_winners([(pid, r) for pid, r in scored if pid in photo_ok])
    await store.save_winners(market_code, day, chosen, score_ids)
    try:  # Google Trends for every pick, not only the top candidates (7-day cache)
        pick_ids = [pid for pid, *_ in chosen if pid in products]
        extra: dict = {}
        await trends_step(market_code, pick_ids, products, day, extra, limit=len(pick_ids))
        stats["trends_fetched_picks"] = extra.get("trends_fetched", 0)
    except Exception as exc:
        log.warning("[%s] google trends for picks skipped: %s", market_code, exc)
    try:  # suggested marketing angles for the day's picks (never fails the run)
        await angles_step(market_code, [pid for pid, *_ in chosen], products, day, stats)
    except Exception:
        log.exception("[%s] angles failed", market_code)
    stats["scored"] = len(scored)
    stats["winners"] = sum(1 for *_, tier in chosen if tier == "winner")
    stats["rising"] = sum(1 for *_, tier in chosen if tier == "rising")
    stats["watch"] = sum(1 for *_, tier in chosen if tier == "watch")
    stats["top_score"] = max((r.total for _, r in scored if not r.excluded), default=0)


async def run_market(market_code: str, day: date | None = None,
                     collectors: list[Collector] | None = None, collect: str = "auto") -> dict:
    """collect: "auto" = scrape unless this market was scraped in the last
    APIFY_MIN_HOURS_BETWEEN hours (paid sources cost money per item); "always";
    "never" = re-process the ads already stored (no scraping, no cost)."""
    market_code = get_market(market_code).code
    day = day or datetime.now(timezone.utc).date()
    stats: dict = {}
    errors: list = []
    run_id = await store.start_run(market_code)
    status = "ok"
    try:
        chosen_collectors = collectors if collectors is not None else active_collectors()
        if collect == "never":
            chosen_collectors = []
            stats["collect_skipped"] = "re-processing stored ads (no scraping)"
        elif collect == "auto" and any(getattr(c, "paid", False) for c in chosen_collectors):
            since = await store.hours_since_collected(market_code)
            if since is not None and since < config.APIFY_MIN_HOURS_BETWEEN:
                chosen_collectors = [c for c in chosen_collectors if not getattr(c, "paid", False)]
                stats["collect_skipped"] = f"paid sources already scraped {since:.0f}h ago"
        await collect_step(market_code, chosen_collectors, stats, errors)
        collected = sum(v for k, v in stats.items() if k.startswith("collected_"))
        if chosen_collectors and collected == 0 and not errors:
            # Every source came back empty without raising — almost always the
            # sites being unreachable (no VPN from mainland China, a blocked
            # IP) rather than a genuinely quiet day. Say so instead of "ok".
            errors.append({
                "step": "collect",
                "error": "No ads collected from any source. Facebook/TikTok were probably "
                         "unreachable or blocked (VPN off, or this server's IP blocked) — "
                         "set PROXY_URL or USE_APIFY=true.",
            })
        await extract_step(market_code, stats)
        extract_health(stats, errors, llm_available())
        try:
            await photos.capture_step(market_code, stats)
        except Exception as exc:
            log.exception("[%s] photo capture failed", market_code)
            errors.append({"step": "photos", "error": str(exc)[:300]})
        try:
            await enrich_step(market_code, stats)
        except Exception as exc:
            log.exception("[%s] enrichment failed", market_code)
            errors.append({"step": "enrich", "error": str(exc)[:500]})
        await score_step(market_code, day, stats, errors)
        if errors:
            status = "partial"
    except Exception as exc:
        log.exception("[%s] run failed", market_code)
        errors.append({"step": "pipeline", "error": str(exc)[:500]})
        status = "failed"
    await store.finish_run(run_id, status, stats, errors)
    return {"market": market_code, "status": status, "stats": stats, "errors": errors}
