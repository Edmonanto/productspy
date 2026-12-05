-- Money actually received (app/payments.py), one row per Stripe invoice or
-- PayPal sale, written by the billing webhooks. Refunds are separate rows
-- with a negative amount, so sum(amount) per day = net revenue that day.
-- Powers the admin stats page (/dashboard/admin).
create table if not exists payments (
  id          bigserial primary key,
  provider    text not null,              -- stripe | paypal
  payment_id  text not null,              -- invoice id / sale id (refund: refund id)
  kind        text not null default 'payment',  -- payment | refund
  user_id     uuid,
  email       text,
  plan        text,
  amount      numeric(12,2) not null,     -- excl. tax, in `currency`; refunds negative
  currency    text not null default 'usd',
  paid_at     timestamptz not null default now(),
  created_at  timestamptz not null default now(),
  unique (provider, payment_id, kind)
);
create index if not exists payments_paid_at on payments (paid_at);
alter table payments enable row level security;
