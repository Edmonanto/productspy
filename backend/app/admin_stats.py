"""Numbers for the admin stats page (/dashboard/admin): users, signups per
day, paying customers, MRR, money in per day and Apify spend per day.

Days are calendar days in the admin's time zone (`tz`), except Apify spend,
which Apify reports per UTC day.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from . import config, db, owner_notify

log = logging.getLogger("admin_stats")

PAID_PROVIDERS = ("stripe", "paypal")


def safe_tz(tz: str | None) -> str:
    try:
        ZoneInfo(tz or "UTC")
        return tz or "UTC"
    except Exception:  # noqa: BLE001
        return "UTC"


def num(v: Any) -> Any:
    return float(v) if isinstance(v, Decimal) else v


def day_range(days: int, tz: str) -> list[str]:
    today = datetime.now(ZoneInfo(tz)).date()
    return [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]


def mrr(rows: list[dict]) -> float:
    """Monthly recurring revenue at list price: paying (active) card/PayPal plans."""
    return round(sum(config.PLAN_PRICES_USD.get(r["plan"], 0) for r in rows
                     if r["provider"] in PAID_PROVIDERS and r["status"] == "active"
                     and r["plan"] in config.PAID_PLANS), 2)


def classify(r: dict) -> str:
    """paying | card_trial | past_due | complimentary | free_trial | free"""
    plan, status, provider = r.get("plan") or "free", r.get("status") or "", r.get("provider") or "none"
    if plan in config.PAID_PLANS and provider in PAID_PROVIDERS:
        return {"active": "paying", "trialing": "card_trial", "past_due": "past_due"}.get(status, "free")
    if plan in config.PAID_PLANS and status == "trialing":
        return "free_trial"
    if plan in config.PAID_PLANS and status == "active":
        return "complimentary"
    return "free"


async def _apify_days() -> dict[str, float]:
    try:
        usage = await asyncio.wait_for(owner_notify.apify_usage(), timeout=12)
    except Exception:  # noqa: BLE001
        usage = None
    return {d: round(u, 4) for d, u in (usage or {}).get("days", [])} if usage else {}


async def summary(days: int, tz: str | None) -> dict[str, Any]:
    tz = safe_tz(tz)
    since = date.fromisoformat(day_range(days, tz)[0])   # asyncpg wants a date for $n::date

    users = await db.fetch(
        """
        select u.id, u.email, u.created_at, u.last_sign_in_at,
               coalesce(s.plan, 'free') as plan, coalesce(s.status, 'active') as status,
               coalesce(s.provider, 'none') as provider, s.cancel_at_period_end, s.current_period_end,
               s.trial_ends_at, f.lang
          from auth.users u
          left join subscriptions s on s.user_id = u.id
          left join funnel_events f on f.user_id = u.id and f.event = 'account_created'
         where u.deleted_at is null
         order by u.created_at desc
        """)
    users = [dict(r) for r in users]
    for u in users:
        u["segment"] = classify(u)

    signups = await db.fetch(
        """
        select to_char((created_at at time zone $1)::date, 'YYYY-MM-DD') as day, count(*) as n
          from auth.users
         where deleted_at is null and (created_at at time zone $1)::date >= $2::date
         group by 1
        """, tz, since)
    revenue = await db.fetch(
        """
        select to_char((paid_at at time zone $1)::date, 'YYYY-MM-DD') as day,
               sum(amount) filter (where kind = 'payment') as gross,
               sum(amount) as net, count(*) filter (where kind = 'payment') as n
          from payments
         where lower(currency) = 'usd' and (paid_at at time zone $1)::date >= $2::date
         group by 1
        """, tz, since)
    conversions = await db.fetch(
        """
        select to_char((created_at at time zone $1)::date, 'YYYY-MM-DD') as day, count(*) as n
          from funnel_events
         where event = 'paid' and (created_at at time zone $1)::date >= $2::date
         group by 1
        """, tz, since)
    ai = await db.fetch(
        """
        select to_char(usage_day, 'YYYY-MM-DD') as day, sum(calls) as calls,
               sum(tokens_in) as tokens_in, sum(tokens_out) as tokens_out
          from api_usage where provider = 'llm' and usage_day >= $1::date - 1
         group by 1
        """, since)
    totals = await db.fetchrow(
        """
        select coalesce(sum(amount), 0) as net_all_time,
               coalesce(sum(amount) filter (where (paid_at at time zone $1)::date >= $2::date), 0) as net_period,
               count(*) filter (where kind = 'payment') as payments_all_time,
               count(*) filter (where kind = 'refund') as refunds_all_time,
               min(paid_at) as first_payment
          from payments where lower(currency) = 'usd'
        """, tz, since)
    other_currency = await db.fetchval("select count(*) from payments where lower(currency) <> 'usd'")
    apify = await _apify_days()

    by = lambda rows, k: {r["day"]: num(r[k]) for r in rows}  # noqa: E731
    s_map, conv_map = by(signups, "n"), by(conversions, "n")
    gross_map, net_map = by(revenue, "gross"), by(revenue, "net")
    ai_calls, ai_in, ai_out = by(ai, "calls"), by(ai, "tokens_in"), by(ai, "tokens_out")

    series = []
    running = sum(1 for u in users if u["created_at"].astimezone(ZoneInfo(tz)).date() < since)
    for d in day_range(days, tz):
        running += int(s_map.get(d, 0))
        series.append({
            "day": d,
            "new_users": int(s_map.get(d, 0)),
            "total_users": running,
            "new_paid": int(conv_map.get(d, 0)),
            "revenue": round(float(gross_map.get(d) or 0), 2),
            "net_revenue": round(float(net_map.get(d) or 0), 2),
            "apify_usd": apify.get(d) if apify else None,
            "ai_calls": int(ai_calls.get(d) or 0),
            "ai_tokens": int((ai_in.get(d) or 0) + (ai_out.get(d) or 0)),
        })

    now = datetime.now(timezone.utc)
    today = day_range(1, tz)[0]
    seg = {k: 0 for k in ("paying", "card_trial", "past_due", "complimentary", "free_trial", "free")}
    for u in users:
        seg[u["segment"]] += 1
    apify_period = round(sum(x["apify_usd"] or 0 for x in series), 2) if apify else None
    return {
        "days": days,
        "tz": tz,
        "kpis": {
            "total_users": len(users),
            "new_today": series[-1]["new_users"],
            "new_7d": sum(x["new_users"] for x in series[-7:]),
            "new_period": sum(x["new_users"] for x in series),
            "active_7d": sum(1 for u in users if u["last_sign_in_at"] and now - u["last_sign_in_at"] <= timedelta(days=7)),
            "segments": seg,
            "cancelling": sum(1 for u in users if u["segment"] == "paying" and u["cancel_at_period_end"]),
            "mrr": mrr(users),
            "revenue_today": series[-1]["revenue"],
            "revenue_period": round(float(totals["net_period"]), 2),
            "revenue_all_time": round(float(totals["net_all_time"]), 2),
            "payments_all_time": int(totals["payments_all_time"]),
            "refunds_all_time": int(totals["refunds_all_time"]),
            "first_payment": totals["first_payment"].isoformat() if totals["first_payment"] else None,
            "non_usd_payments": int(other_currency or 0),
            "apify_period": apify_period,
            "apify_budget": config.APIFY_MONTHLY_BUDGET_USD,
            "today": today,
        },
        "series": series,
        "users": [
            {"email": u["email"], "created_at": u["created_at"].isoformat(),
             "last_sign_in_at": u["last_sign_in_at"].isoformat() if u["last_sign_in_at"] else None,
             "plan": u["plan"], "status": u["status"], "provider": u["provider"], "segment": u["segment"],
             "cancel_at_period_end": bool(u["cancel_at_period_end"]), "lang": u["lang"]}
            for u in users[:200]
        ],
        "payments": [
            dict(r) | {"amount": float(r["amount"]), "paid_at": r["paid_at"].isoformat()}
            for r in await db.fetch(
                "select provider, kind, email, plan, amount, currency, paid_at from payments "
                "order by paid_at desc limit 50")
        ],
    }
