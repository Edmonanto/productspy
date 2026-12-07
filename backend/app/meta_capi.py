"""Meta Conversions API: tell the ad Pixel about signups from the server.

The browser Pixel only loads after the visitor accepts the cookie banner, and
most visitors never answer it, so Meta saw almost none of the ad's results.
These server events fill the gap:

    signup_click   -> Lead                 (POST /events)
    account_created -> CompleteRegistration (GET /users/me, first call)

Each carries the same event_id as the browser event, so Meta counts it once
when both arrive. Nothing is sent when the visitor clicked "Decline", when
META_CAPI_TOKEN is unset, or under tests. Sending never fails a request.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any

import httpx
from fastapi import Request

from . import config

log = logging.getLogger(__name__)

EVENTS = ("Lead", "CompleteRegistration")
_FBC = re.compile(r"^fb\.1\.\d{10,13}\.[A-Za-z0-9_\-]{10,500}$")


def enabled() -> bool:
    return bool(config.META_CAPI_TOKEN and config.META_PIXEL_ID)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode()).hexdigest()


def client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[0].strip() or (request.client.host if request.client else "")
    return ip or None


def clean_fbc(value: Any) -> str | None:
    """The fb.1.<time>.<fbclid> click id; anything else is dropped."""
    return value if isinstance(value, str) and _FBC.match(value) else None


def build_event(event_name: str, *, event_id: str, ip: str | None, user_agent: str | None,
                url: str | None = None, email: str | None = None, user_id: str | None = None,
                fbc: str | None = None, custom: dict[str, Any] | None = None) -> dict[str, Any]:
    user_data: dict[str, Any] = {}
    if ip:
        user_data["client_ip_address"] = ip
    if user_agent:
        user_data["client_user_agent"] = user_agent[:500]
    if email:
        user_data["em"] = [_sha256(email)]
    if user_id:
        user_data["external_id"] = [_sha256(user_id)]
    if fbc:
        user_data["fbc"] = fbc
    event: dict[str, Any] = {
        "event_name": event_name,
        "event_time": int(time.time()),
        "event_id": event_id[:100],
        "action_source": "website",
        "user_data": user_data,
    }
    if url and url.startswith("https://"):
        event["event_source_url"] = url[:1000]
    if custom:
        event["custom_data"] = custom
    return event


async def send(event: dict[str, Any]) -> bool:
    """Post one event; True when Meta accepted it. Meant for BackgroundTasks."""
    if not enabled() or event.get("event_name") not in EVENTS:
        return False
    body: dict[str, Any] = {"data": [event]}
    if config.META_CAPI_TEST_CODE:
        body["test_event_code"] = config.META_CAPI_TEST_CODE
    url = f"https://graph.facebook.com/{config.META_GRAPH_VERSION}/{config.META_PIXEL_ID}/events"
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.post(url, params={"access_token": config.META_CAPI_TOKEN}, json=body)
        if r.status_code != 200:
            log.warning("Meta CAPI %s rejected (%s): %s", event["event_name"], r.status_code, r.text[:300])
            return False
        return True
    except Exception:  # noqa: BLE001 — ad measurement must never break signups
        log.exception("Meta CAPI %s not sent", event.get("event_name"))
        return False
