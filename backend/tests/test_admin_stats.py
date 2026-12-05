"""Admin stats: segments, MRR, payment parsing from webhooks, admin-only route."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import admin_stats, config, db, payments
from app.auth import CurrentUser, current_user
from app.main import app

ADMIN = CurrentUser(id="11111111-1111-1111-1111-111111111111", email="boss@x.com",
                    name="Boss", avatar_url=None, locale="en")


async def _none(*_a, **_k):
    return None


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda: _none())
    monkeypatch.setattr(db, "disconnect", lambda: _none())
    app.dependency_overrides[current_user] = lambda: ADMIN
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def row(plan, status, provider):
    return {"plan": plan, "status": status, "provider": provider}


def test_segments():
    assert admin_stats.classify(row("starter", "active", "stripe")) == "paying"
    assert admin_stats.classify(row("pro", "trialing", "paypal")) == "card_trial"
    assert admin_stats.classify(row("pro", "past_due", "stripe")) == "past_due"
    assert admin_stats.classify(row("pro", "active", "none")) == "complimentary"
    assert admin_stats.classify(row("pro", "trialing", "none")) == "free_trial"
    assert admin_stats.classify(row("free", "active", "none")) == "free"
    assert admin_stats.classify(row("starter", "canceled", "stripe")) == "free"


def test_mrr_counts_only_paying_customers():
    rows = [row("starter", "active", "stripe"), row("pro", "active", "paypal"),
            row("pro", "active", "none"), row("agency", "trialing", "stripe"), row("free", "active", "none")]
    assert admin_stats.mrr(rows) == round(config.PLAN_PRICES_USD["starter"] + config.PLAN_PRICES_USD["pro"], 2)


def test_bad_time_zone_falls_back_to_utc():
    assert admin_stats.safe_tz("Asia/Shanghai") == "Asia/Shanghai"
    assert admin_stats.safe_tz("Mars/Base") == "UTC"
    assert len(admin_stats.day_range(30, "UTC")) == 30


def test_stripe_invoice_and_refund_parsing():
    p = payments.stripe_payment({"type": "invoice.paid", "data": {"object": {
        "id": "in_1", "total_excluding_tax": 1999, "currency": "usd", "customer": "cus_1",
        "status_transitions": {"paid_at": 1764510000}}}})
    assert p["payment_id"] == "in_1" and p["amount"] == Decimal("19.99") and p["kind"] == "payment"
    assert p["paid_at"].year == 2025
    r = payments.stripe_payment({"type": "charge.refunded", "data": {"object": {
        "id": "ch_1", "amount_refunded": 500, "currency": "usd"}}})
    assert r["kind"] == "refund" and r["amount"] == Decimal("-5")
    assert payments.stripe_payment({"type": "customer.subscription.updated", "data": {"object": {}}}) is None


def test_paypal_sale_and_refund_parsing():
    p = payments.paypal_payment({"event_type": "PAYMENT.SALE.COMPLETED", "resource": {
        "id": "S1", "amount": {"total": "69.99", "currency": "USD"}, "billing_agreement_id": "I-1"}})
    assert p["amount"] == "69.99" and p["subscription"] == "I-1"
    r = payments.paypal_payment({"event_type": "PAYMENT.SALE.REFUNDED", "resource": {
        "id": "R1", "amount": {"total": "69.99", "currency": "USD"}}})
    assert r["amount"] == Decimal("-69.99")


async def test_zero_trial_invoice_is_not_recorded(monkeypatch):
    calls = []
    monkeypatch.setattr(db, "is_connected", lambda: True)

    async def fetchval(*a):
        calls.append(a)
        return 1
    monkeypatch.setattr(db, "fetchval", fetchval)
    assert await payments.record("stripe", "in_0", 0) is False
    assert calls == []


async def test_handle_never_raises(monkeypatch):
    monkeypatch.setattr(payments, "stripe_payment", lambda e: 1 / 0)
    assert await payments.handle("stripe", {}) is False


def test_stats_admin_only(client, monkeypatch):
    monkeypatch.setattr(config, "STATS_EMAILS", {"someone@else.com"})
    monkeypatch.setattr(config, "ADMIN_EMAILS", {"boss@x.com"})  # other admins are refused too
    assert client.get(config.API_PREFIX + "/admin/stats").status_code == 403


def test_stats_for_admin(client, monkeypatch):
    monkeypatch.setattr(config, "STATS_EMAILS", {"boss@x.com"})

    async def summary(days, tz):
        return {"days": days, "tz": tz}
    monkeypatch.setattr(admin_stats, "summary", summary)
    r = client.get(config.API_PREFIX + "/admin/stats?days=7&tz=Asia/Shanghai")
    assert r.status_code == 200 and r.json() == {"days": 7, "tz": "Asia/Shanghai"}


def test_stats_default_owner():
    assert config.STATS_EMAILS == {"edmonantomonga@gmail.com"}
