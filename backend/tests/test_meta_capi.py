"""Meta Conversions API: Lead on sign-up clicks, CompleteRegistration on new accounts."""
import pytest
from fastapi.testclient import TestClient

from app import config, db, funnel, meta_capi, owner_notify, repository
from app.auth import CurrentUser, current_user
from app.main import app
from app.routers import events
from app.schemas import Subscription

USER = CurrentUser(id="22222222-2222-2222-2222-222222222222", email=" New@Example.com",
                   name="New", avatar_url=None, locale="en")
FBC = "fb.1.1765100000000.IwAR0abcDEF123_xyz"


async def _none(*_a, **_k):
    return None


@pytest.fixture
def sent(monkeypatch):
    calls: list[dict] = []

    async def send(event):
        calls.append(event)
        return True

    monkeypatch.setattr(meta_capi, "send", send)
    monkeypatch.setattr(config, "META_CAPI_TOKEN", "tok")
    monkeypatch.setattr(funnel, "record", _none)
    events._hits.clear()
    return calls


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda: _none())
    monkeypatch.setattr(db, "disconnect", lambda: _none())
    app.dependency_overrides[current_user] = lambda: USER
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _click(client, **extra):
    body = {"event": "signup_click", "lang": "en", "source": "hero", "event_id": "ev-1",
            "url": "https://productspy.pro/?utm_source=facebook", **extra}
    import json
    return client.post("/api/v1/events", content=json.dumps(body),
                       headers={"Content-Type": "text/plain", "User-Agent": "UA/1",
                                "X-Forwarded-For": "203.0.113.9, 10.0.0.1"})


def test_signup_click_sends_a_lead_with_the_browser_event_id(client, sent):
    assert _click(client, fbc=FBC).status_code == 204
    [e] = sent
    assert e["event_name"] == "Lead" and e["event_id"] == "ev-1"
    assert e["action_source"] == "website"
    assert e["event_source_url"].startswith("https://productspy.pro/")
    assert e["user_data"] == {"client_ip_address": "203.0.113.9", "client_user_agent": "UA/1", "fbc": FBC}
    assert e["custom_data"] == {"content_name": "hero"}


def test_declined_visitors_and_landing_views_send_nothing(client, sent):
    _click(client, consent="denied")
    client.post("/api/v1/events", content='{"event":"landing_view","lang":"en"}',
                headers={"Content-Type": "text/plain"})
    assert sent == []


def test_bad_click_ids_are_dropped(client, sent):
    _click(client, fbc="javascript:alert(1)")
    assert "fbc" not in sent[0]["user_data"]


def test_off_without_a_token(client, sent, monkeypatch):
    monkeypatch.setattr(config, "META_CAPI_TOKEN", "")
    _click(client)
    assert sent == []


def _me(client, monkeypatch, *, new=True, headers=None):
    async def ensure(*_a):
        return new
    async def sub(_uid):
        return Subscription(plan="pro", status="trialing", current_period_end=None), "none"
    monkeypatch.setattr(repository, "ensure_subscription", ensure)
    monkeypatch.setattr(repository, "subscription", sub)
    monkeypatch.setattr(repository, "subscription_row", _none)
    monkeypatch.setattr(owner_notify, "notify_signup", _none)
    return client.get("/api/v1/users/me", headers={"User-Agent": "UA/2", **(headers or {})})


def test_new_account_sends_complete_registration_with_hashed_email(client, sent, monkeypatch):
    _me(client, monkeypatch, headers={"X-PS-Fbc": FBC})
    [e] = [x for x in sent if x["event_name"] == "CompleteRegistration"]
    assert e["event_id"] == f"reg_{USER.id}"
    ud = e["user_data"]
    assert ud["em"] == [meta_capi._sha256("new@example.com")]
    assert "New@Example.com" not in str(e) and "new@example.com" not in str(e)
    assert ud["fbc"] == FBC and ud["client_user_agent"] == "UA/2"


def test_existing_account_or_declined_sends_nothing(client, sent, monkeypatch):
    _me(client, monkeypatch, new=False)
    _me(client, monkeypatch, headers={"X-PS-Consent": "denied"})
    assert sent == []


@pytest.mark.asyncio
async def test_send_posts_to_the_pixel(monkeypatch):
    seen = {}

    class Resp:
        status_code = 200
        text = "{}"

    class Client:
        def __init__(self, **_k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_a): return None
        async def post(self, url, params, json):
            seen.update(url=url, params=params, json=json)
            return Resp()

    monkeypatch.setattr(meta_capi.httpx, "AsyncClient", Client)
    monkeypatch.setattr(config, "META_CAPI_TOKEN", "tok")
    monkeypatch.setattr(config, "META_CAPI_TEST_CODE", "TEST1")
    ev = meta_capi.build_event("Lead", event_id="e", ip="1.2.3.4", user_agent="ua")
    assert await meta_capi.send(ev) is True
    assert seen["url"].endswith(f"/{config.META_PIXEL_ID}/events")
    assert seen["params"] == {"access_token": "tok"}
    assert seen["json"] == {"data": [ev], "test_event_code": "TEST1"}
