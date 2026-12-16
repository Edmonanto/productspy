"""Money received, per payment — for the admin stats page.

Written from the verified billing webhooks (Stripe invoice.paid /
charge.refunded, PayPal PAYMENT.SALE.COMPLETED / REFUNDED / REVERSED).
Idempotent: one row per (provider, payment id, kind). Refunds are stored as
negative rows so a daily sum is net revenue. Recording never raises — a
stats table must not make a payment webhook fail.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from . import db

log = logging.getLogger("payments")


def money(x: Any) -> Decimal:
    return Decimal(str(x or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ts(value: Any) -> Optional[datetime]:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


async def _user_info(user_id: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not user_id:
        return None, None
    row = await db.fetchrow("select email, plan from subscriptions where user_id = $1", user_id)
    return (row["email"], row["plan"]) if row else (None, None)


async def record(provider: str, payment_id: Optional[str], amount: Any, *, kind: str = "payment",
                 currency: Optional[str] = None, user_id: Optional[str] = None,
                 email: Optional[str] = None, paid_at: Optional[datetime] = None) -> bool:
    """Store one payment (or refund, amount < 0). Returns True when a row was written."""
    if not payment_id or not db.is_connected():
        return False
    amt = money(amount)
    if amt == 0:
        return False
    try:
        sub_email, plan = await _user_info(user_id)
        done = await db.fetchval(
            """
            insert into payments (provider, payment_id, kind, user_id, email, plan, amount, currency, paid_at)
            values ($1, $2, $3, $4, $5, $6, $7, $8, coalesce($9, now()))
            on conflict (provider, payment_id, kind) do update set amount = excluded.amount
            returning id
            """,
            provider, payment_id, kind, user_id, email or sub_email, plan, amt,
            (currency or "usd").lower(), paid_at,
        )
        return bool(done)
    except Exception:  # noqa: BLE001
        log.exception("payment %s/%s not recorded", provider, payment_id)
        return False


def stripe_payment(event: dict) -> Optional[dict]:
    """Fields to record for a Stripe event, or None when it isn't money."""
    etype = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    if etype in ("invoice.paid", "invoice.payment_succeeded"):
        amount = obj.get("total_excluding_tax")
        if amount is None:
            amount = (obj.get("amount_paid") or 0) - (obj.get("tax") or 0)
        sub_meta = ((obj.get("subscription_details") or {}).get("metadata") or {})
        return {"payment_id": obj.get("id"), "kind": "payment", "amount": Decimal(amount or 0) / 100,
                "currency": obj.get("currency"), "email": obj.get("customer_email"),
                "user_id": sub_meta.get("user_id"),
                "customer": obj.get("customer"), "subscription": obj.get("subscription"),
                "paid_at": _ts((obj.get("status_transitions") or {}).get("paid_at") or obj.get("created"))}
    if etype == "charge.refunded":
        # amount_refunded is cumulative, so the row is upserted with the latest total.
        return {"payment_id": obj.get("id"), "kind": "refund",
                "amount": -Decimal(obj.get("amount_refunded") or 0) / 100,
                "currency": obj.get("currency"), "email": (obj.get("billing_details") or {}).get("email"),
                "user_id": None, "customer": obj.get("customer"), "subscription": None,
                "paid_at": _ts(obj.get("created"))}
    return None


def paypal_payment(event: dict) -> Optional[dict]:
    etype = event.get("event_type", "")
    res = event.get("resource") or {}
    amt = res.get("amount") or {}
    total = amt.get("total") or amt.get("value")
    if etype == "PAYMENT.SALE.COMPLETED":
        return {"payment_id": res.get("id"), "kind": "payment", "amount": total,
                "currency": amt.get("currency") or amt.get("currency_code"),
                "user_id": res.get("custom") or None, "email": None,
                "customer": None, "subscription": res.get("billing_agreement_id"),
                "paid_at": _ts(res.get("create_time"))}
    if etype in ("PAYMENT.SALE.REFUNDED", "PAYMENT.SALE.REVERSED"):
        return {"payment_id": res.get("id"), "kind": "refund", "amount": -abs(money(total)),
                "currency": amt.get("currency") or amt.get("currency_code"),
                "user_id": None, "email": None, "customer": None, "subscription": None,
                "paid_at": _ts(res.get("create_time"))}
    return None


async def handle(provider: str, event: dict) -> bool:
    """Record the money in a verified webhook event. Never raises."""
    try:
        p = stripe_payment(event) if provider == "stripe" else paypal_payment(event)
        if not p:
            return False
        user_id = p["user_id"]
        if not user_id and (p["customer"] or p["subscription"]):
            from . import repository
            user_id = await repository.find_user_by_provider_id(p["customer"], p["subscription"])
        return await record(provider, p["payment_id"], p["amount"], kind=p["kind"], currency=p["currency"],
                            user_id=user_id, email=p["email"], paid_at=p["paid_at"])
    except Exception:  # noqa: BLE001
        log.exception("payment from %s webhook not recorded", provider)
        return False


async def backfill_stripe(limit: int = 300) -> int:
    """Import paid Stripe invoices and refunds made before this table existed."""
    from .billing import stripe_provider
    stripe = stripe_provider._client()

    def ours(etype: str, obj) -> bool:  # other products share this Stripe account
        return not stripe_provider.other_app({"type": etype, "data": {"object": obj}})

    def pull() -> tuple[list, list]:
        inv = [i for i in stripe.Invoice.list(status="paid", limit=100).auto_paging_iter() if ours("invoice.paid", i)][:limit]
        ch = [c for c in stripe.Charge.list(limit=100).auto_paging_iter()
              if c.get("amount_refunded") and ours("charge.refunded", c)][:limit]
        return inv, ch

    invoices, charges = await asyncio.to_thread(pull)
    n = 0
    for inv in invoices:
        n += await handle("stripe", {"type": "invoice.paid", "data": {"object": dict(inv)}})
    for ch in charges:
        n += await handle("stripe", {"type": "charge.refunded", "data": {"object": dict(ch)}})
    return n
