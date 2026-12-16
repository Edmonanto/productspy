"""/billing — checkout, portal, cancel, and provider webhooks.

Subscription state is written **only** from a verified webhook. The browser's
return from a checkout URL is never treated as proof of payment — anyone can
navigate to the success URL.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from .. import config, funnel, owner_notify, partners, payments, repository, trial
from ..auth import CurrentUser, current_user
from ..billing import paypal_provider, stripe_provider
from ..schemas import BillingStatus, Trial

log = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])


@router.get("/status", response_model=BillingStatus)
async def get_status(user: CurrentUser = Depends(current_user)) -> BillingStatus:
    subscription, provider = await repository.subscription(user.id)
    row = await repository.subscription_row(user.id)
    return BillingStatus(
        plan=subscription.plan,
        status=subscription.status,
        provider=provider,
        current_period_end=subscription.current_period_end,
        can_manage=provider in ("stripe", "paypal"),
        trial=Trial(**trial.trial_info(row)),
    )


@router.post("/trial")
async def start_free_trial(user: CurrentUser = Depends(current_user)) -> dict[str, object]:
    """Start the no-card trial for an account created before trials existed."""
    await repository.ensure_subscription(user.id, user.email)
    if not await repository.start_trial(user.id, user.email):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="This account has already used its free trial or is on a paid plan.",
        )
    row = await repository.subscription_row(user.id)
    return {"message": "Your free trial has started.", "trial": trial.trial_info(row)}


@router.post("/checkout")
async def create_checkout(
    plan: str = Query(...),
    provider: str = Query("stripe", pattern="^(stripe|paypal)$"),
    user: CurrentUser = Depends(current_user),
) -> dict[str, str]:
    if plan not in config.PAID_PLANS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"'{plan}' is not a paid plan. Choose one of: "
            + ", ".join(config.PAID_PLANS),
        )

    row = await repository.subscription_row(user.id)
    if row and row["plan"] == plan and row["status"] == "active":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"You are already on the {plan} plan.",
        )

    if provider == "stripe":
        # Paying during the free trial: billing starts when the trial ends,
        # so nobody loses the days they have left.
        trial_ends_at = None
        if row and trial.trial_active(row.get("status"), row.get("provider"), row.get("trial_ends_at")):
            trial_ends_at = row.get("trial_ends_at")
        extra: dict = {"trial_ends_at": trial_ends_at} if trial_ends_at else {}
        discount = await partners.checkout_discount(user.id)
        if discount:
            extra["discount_pct"] = discount
        url = await stripe_provider.create_checkout(
            user.id, user.email, plan,
            customer_id=row["provider_customer_id"] if row else None,
            **extra,
        )
    else:
        discount = await partners.checkout_discount(user.id)
        url = await paypal_provider.create_checkout(user.id, user.email, plan,
                                                    partner_discount=bool(discount) and int(discount) == 25)

    await funnel.record("checkout_started", user_id=user.id, source=plan)
    return {"checkout_url": url, "provider": provider}


@router.post("/portal")
async def billing_portal(user: CurrentUser = Depends(current_user)) -> dict[str, str]:
    row = await repository.subscription_row(user.id)
    if not row or row["provider"] not in ("stripe", "paypal"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="You don't have a paid subscription to manage.",
        )

    if row["provider"] == "paypal":
        # PayPal has no hosted portal we can create a session for.
        return {"portal_url": paypal_provider.portal_url()}

    if not row["provider_customer_id"]:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="No Stripe customer on file."
        )
    return {"portal_url": await stripe_provider.create_portal(row["provider_customer_id"])}


@router.post("/cancel")
async def cancel_subscription(
    user: CurrentUser = Depends(current_user),
) -> dict[str, str]:
    row = await repository.subscription_row(user.id)
    if not row or not row["provider_subscription_id"]:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="You don't have an active subscription."
        )

    if row["provider"] == "stripe":
        await stripe_provider.cancel(row["provider_subscription_id"])
    elif row["provider"] == "paypal":
        await paypal_provider.cancel(row["provider_subscription_id"])
    else:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Unknown billing provider."
        )

    # The provider's webhook is the source of truth for the final state; this
    # just reflects the request immediately in the UI.
    await repository.upsert_subscription(
        user_id=user.id,
        plan=row["plan"],
        status=row["status"],
        provider=row["provider"],
        cancel_at_period_end=True,
    )
    return {"message": "Subscription will end at the close of the current period."}


# ── Webhooks (unauthenticated — the signature is the authentication) ────────
def _period_end(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):  # Stripe sends unix seconds
        return datetime.fromtimestamp(value, tz=timezone.utc)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


async def _row_or_none(user_id: str):
    """The subscription before this event (for the owner email); never fails the webhook."""
    try:
        return await repository.subscription_row(user_id)
    except Exception:  # noqa: BLE001
        return None


async def _apply(provider: str, parsed: dict[str, Any]) -> None:
    """Resolve the user and write the new subscription state."""
    user_id = parsed.get("user_id")
    if not user_id:
        # Events triggered from the provider's own dashboard carry no
        # metadata, so fall back to the ids we stored at checkout.
        user_id = await repository.find_user_by_provider_id(
            parsed.get("customer_id"), parsed.get("subscription_id")
        )
    if not user_id:
        log.warning("%s event could not be matched to a user: %s", provider, parsed)
        return

    if provider == "paypal" and not parsed.get("plan") and parsed["status"] != "canceled":
        # A plan id we don't have configured (checkout fell back to the active
        # plan): its name says the tier. Never put a paying customer on Free.
        parsed["plan"] = await paypal_provider.tier_for_plan(parsed.get("plan_id") or "")
        if not parsed["plan"]:
            log.error("paypal event for unknown plan %s (user %s) — subscription not changed",
                      parsed.get("plan_id"), user_id)
            return
    before = await _row_or_none(user_id)
    await repository.upsert_subscription(
        user_id=user_id,
        plan=parsed.get("plan") or config.DEFAULT_PLAN,
        status=parsed["status"],
        provider=provider,
        customer_id=parsed.get("customer_id"),
        subscription_id=parsed.get("subscription_id"),
        current_period_end=_period_end(parsed.get("current_period_end")),
        cancel_at_period_end=parsed.get("cancel_at_period_end", False),
    )
    # Converted: a paid plan with a card on file. Paying during the free trial
    # shows as "trialing" on Stripe (billing starts when the trial ends).
    if parsed.get("plan") in config.PAID_PLANS and parsed["status"] in ("active", "trialing"):
        await funnel.record("paid", user_id=user_id, source=parsed.get("plan"))
        # Email the owner on a real change only — not on every renewal webhook.
        was_paid = bool(before) and owner_notify.is_paid(before["plan"], before["status"]) \
            and before["provider"] == provider
        if not was_paid or before["plan"] != parsed.get("plan"):
            await owner_notify.notify_subscription(  # never raises
                (before["email"] if before else None) or parsed.get("email"),
                parsed["plan"], provider, parsed["status"],
                previous_plan=before["plan"] if before else None)


@router.post("/webhook/stripe", include_in_schema=False)
async def stripe_webhook(request: Request) -> dict[str, str]:
    payload = await request.body()
    signature = request.headers.get("stripe-signature", "")
    event = stripe_provider.verify_webhook(payload, signature)

    if await asyncio.to_thread(stripe_provider.other_app, event):
        return {"status": "ignored"}  # another product on the same Stripe account

    event_id, event_type = event.get("id", ""), event.get("type", "")
    if not await repository.claim_billing_event("stripe", event_id, event_type):
        return {"status": "duplicate"}  # already applied

    try:
        parsed = stripe_provider.parse_event(event)
        if parsed:
            await _apply("stripe", parsed)
        await partners.handle_stripe_event(event)       # partner commissions / refunds
        await payments.handle("stripe", event)          # admin stats (never raises)
    except Exception as exc:
        # Record the failure, then 500 so Stripe retries.
        await repository.complete_billing_event("stripe", event_id, str(exc))
        log.exception("stripe webhook %s failed", event_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Webhook processing failed"
        )

    await repository.complete_billing_event("stripe", event_id)
    return {"status": "ok"}


@router.post("/webhook/paypal", include_in_schema=False)
async def paypal_webhook(request: Request) -> dict[str, str]:
    body = await request.json()
    if not await paypal_provider.verify_webhook(dict(request.headers), body):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Invalid signature")

    event_id, event_type = body.get("id", ""), body.get("event_type", "")
    if not await repository.claim_billing_event("paypal", event_id, event_type):
        return {"status": "duplicate"}

    try:
        parsed = paypal_provider.parse_event(body)
        if parsed:
            await _apply("paypal", parsed)
        await partners.handle_paypal_event(body)        # partner commissions / refunds
        await payments.handle("paypal", body)           # admin stats (never raises)
    except Exception as exc:
        await repository.complete_billing_event("paypal", event_id, str(exc))
        log.exception("paypal webhook %s failed", event_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Webhook processing failed"
        )

    await repository.complete_billing_event("paypal", event_id)
    return {"status": "ok"}
