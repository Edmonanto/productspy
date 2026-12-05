"""/admin — owner-only stats (STATS_EMAILS, default edmonantomonga@gmail.com).

GET  /admin/stats?days=30&tz=Asia/Shanghai   users, signups/day, revenue/day, Apify $/day
POST /admin/payments/backfill                import past Stripe payments into `payments`
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from .. import admin_stats, config, payments
from ..auth import CurrentUser, current_user

router = APIRouter(prefix="/admin", tags=["admin"])


def _admin(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if (user.email or "").lower() not in config.STATS_EMAILS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Owner only")
    return user


@router.get("/stats")
async def stats(days: int = Query(30, ge=7, le=365), tz: str = Query("UTC", max_length=64),
                _: CurrentUser = Depends(_admin)) -> dict[str, Any]:
    return await admin_stats.summary(days, tz)


@router.post("/payments/backfill")
async def backfill(_: CurrentUser = Depends(_admin)) -> dict[str, int]:
    return {"recorded": await payments.backfill_stripe()}
