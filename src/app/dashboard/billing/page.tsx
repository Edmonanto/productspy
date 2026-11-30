"use client";

import { useState } from "react";
import useSWR, { mutate } from "swr";
import Topbar from "@/components/layout/Topbar";
import { usersApi, billingApi, winnersApi, partnersApi, Me } from "@/lib/api";
import {
  Check, AlertTriangle, ExternalLink, X, RefreshCw, Gift, Lock, ShieldCheck, Wallet, RotateCcw, Minus,
} from "lucide-react";
import { cn } from "@/lib/utils";
import SecureCheckout from "@/components/billing/SecureCheckout";

// Same plans and wording as the landing page (src/content/landing-copy.ts).
const PLANS = [
  { id: "free", name: "Free", price: "$0", period: "", tagline: "Free forever",
    features: ["Top 3 winners a day", "1 market", "Score + reasons", "Watchlist (10 products)"],
    cta: "Current plan", highlight: false },
  { id: "starter", name: "Starter", price: "$19.99", period: "/mo", tagline: "For one store",
    features: ["All 5–10 winners daily", "1 market", "Ads & video proof", "3–5 ad angles + customer avatar", "5 AI reports a day", "7-day archive", "Unlimited watchlist"],
    cta: "Upgrade to Starter", highlight: false },
  { id: "pro", name: "Pro", price: "$69.99", period: "/mo", tagline: "For serious sellers",
    features: ["Everything in Starter", "All 3 markets", "Suppliers + Google Trends", "20 AI reports a day", "30-day archive + CSV", "Priority support"],
    cta: "Upgrade to Pro", highlight: true },
  { id: "agency", name: "Agency", price: "$199", period: "/mo", tagline: "For teams & coaches",
    features: ["Everything in Pro", "Every new market", "100 AI reports a day", "90-day archive", "Dedicated support"],
    cta: "Upgrade to Agency", highlight: false },
];

const TRUST = [
  { icon: ShieldCheck, text: "256-bit SSL encryption" },
  { icon: Wallet, text: "Payments by Stripe & PayPal" },
  { icon: Lock, text: "Card details never stored" },
  { icon: RotateCcw, text: "Cancel in one click" },
];

const longDate = (d: string) => new Date(d).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });

type Provider = "stripe" | "paypal";

/** "25% off your first month, from <coach>" — applied automatically at card checkout. */
function PartnerDiscount() {
  const { data } = useSWR("partners-me", partnersApi.me);
  const r = data?.referred_by;
  if (!r || r.discount_used || !r.discount_pct) return null;
  return (
    <div className="mx-4 md:mx-6 mt-4 rounded-xl border border-violet-500/30 bg-violet-500/10 px-4 py-3 text-sm text-violet-100">
      🎁 <b>{r.discount_pct}% off your first paid month</b> from {r.partner} — applied automatically when you pay by card.
    </div>
  );
}

export default function BillingPage() {
  const { data: me, isLoading } = useSWR<Me>("me", usersApi.me);
  const { data: winnerMeta } = useSWR("winner-markets", winnersApi.markets);
  const ent = winnerMeta?.entitlements;
  const [selectedPlan, setSelectedPlan] = useState<string | null>(null);
  const [provider, setProvider] = useState<Provider>("stripe");
  const [loading, setLoading] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [showCancel, setShowCancel] = useState(false);
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const currentPlan = me?.subscription.plan ?? "free";
  const trial = me?.trial;
  const inTrial = !!trial?.active;
  const [startingTrial, setStartingTrial] = useState(false);

  const handleStartTrial = async () => {
    setStartingTrial(true);
    try {
      await billingApi.startTrial();
      await mutate("me");
      await mutate("winner-markets");
      setMessage({ type: "success", text: `Your ${trial?.length_days ?? 7}-day Pro trial has started.` });
    } catch (err: any) {
      setMessage({ type: "error", text: err.message ?? "Could not start the trial" });
    } finally {
      setStartingTrial(false);
    }
  };
  const subStatus = me?.subscription.status ?? "active";
  const periodEnd = me?.subscription.current_period_end;
  const billedBy = me?.subscription.provider === "stripe" || me?.subscription.provider === "paypal" ? me.subscription.provider : null;
  // A paid plan with no Stripe/PayPal behind it = access granted by hand (owner, partners, testers).
  const complimentary = currentPlan !== "free" && !inTrial && !billedBy;

  const handleCheckout = async (planId: string) => {
    if (planId === currentPlan && !inTrial) return;
    setLoading(true);
    setSelectedPlan(planId);
    try {
      const res = await billingApi.checkout(planId, provider);
      window.location.href = res.checkout_url;
    } catch (err: any) {
      setMessage({ type: "error", text: err.message ?? "Checkout failed" });
      setLoading(false);
      setSelectedPlan(null);
    }
  };

  const handlePortal = async () => {
    setLoading(true);
    try {
      const res = await billingApi.portal();
      window.location.href = res.portal_url;
    } catch (err: any) {
      setMessage({ type: "error", text: err?.message ? `Could not open billing: ${err.message}` : "Could not open billing. Please try again." });
      setLoading(false);
    }
  };

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await billingApi.cancel();
      setMessage({ type: "success", text: "Subscription cancelled. You'll retain access until your current period ends." });
      setShowCancel(false);
    } catch (err: any) {
      setMessage({ type: "error", text: err.message ?? "Cancellation failed" });
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="flex flex-col min-h-full">
      <Topbar title="Billing" />
      <PartnerDiscount />

      <div className="p-4 sm:p-6 max-w-5xl mx-auto w-full space-y-8">

        {/* Status banner */}
        {message && (
          <div className={cn(
            "flex items-center gap-3 px-4 py-3 rounded-xl border text-sm",
            message.type === "success"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-400"
              : "bg-red-500/10 border-red-500/30 text-red-400"
          )}>
            {message.type === "success" ? <Check size={14} /> : <AlertTriangle size={14} />}
            {message.text}
            <button onClick={() => setMessage(null)} aria-label="Dismiss" className="ml-auto p-2 -m-2">
              <X size={14} />
            </button>
          </div>
        )}

        {/* Free trial */}
        {inTrial && trial && (
          <div className="bg-gradient-to-r from-violet-900/40 to-indigo-900/20 border border-violet-700/40 rounded-xl p-5 flex flex-col sm:flex-row sm:items-center gap-4">
            <div className="flex-1">
              <p className="text-white font-semibold">
                Pro trial · {trial.days_left} day{trial.days_left === 1 ? "" : "s"} left
              </p>
              <p className="text-zinc-400 text-sm mt-0.5">
                Ends {trial.ends_at && new Date(trial.ends_at).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" })}.
                Pick a plan now to keep everything — paying by card, you&apos;re only charged when the trial ends.
              </p>
            </div>
            <div className="w-full sm:w-40 h-2 bg-zinc-800 rounded-full overflow-hidden">
              <div className="h-full bg-violet-400 rounded-full"
                   style={{ width: `${Math.max(4, 100 - (trial.days_left / trial.length_days) * 100)}%` }} />
            </div>
          </div>
        )}
        {trial?.eligible && (
          <div className="bg-zinc-900 border border-violet-700/40 rounded-xl p-5 flex flex-col sm:flex-row sm:items-center gap-4">
            <div className="flex-1">
              <p className="text-white font-semibold">Try Pro free for {trial.length_days} days</p>
              <p className="text-zinc-400 text-sm mt-0.5">All Daily Winners in 3 markets, ad evidence and CSV export. No card needed.</p>
            </div>
            <button onClick={handleStartTrial} disabled={startingTrial}
                    className="px-4 py-2.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-sm font-semibold disabled:opacity-50">
              {startingTrial ? "Starting…" : "Start free trial"}
            </button>
          </div>
        )}
        {trial?.expired && currentPlan === "free" && (
          <div className="bg-zinc-900 border border-zinc-800 rounded-xl px-5 py-4 text-sm text-zinc-400">
            Your free trial has ended — you&apos;re on the Free plan (top 3 winners a day). Upgrade below to unlock the full list again.
          </div>
        )}

        {/* Current plan card */}
        <section className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden">
          <div className="p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center gap-4">
            <div className="flex-1 min-w-0">
              <p className="text-zinc-500 text-xs font-medium uppercase tracking-wider">Current plan</p>
              <div className="flex flex-wrap items-center gap-2.5 mt-1.5">
                <h2 className="text-white text-2xl font-bold capitalize">{currentPlan}</h2>
                {complimentary ? (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-full bg-violet-500/15 text-violet-300 border border-violet-500/25">
                    <Gift size={12} /> Complimentary
                  </span>
                ) : (
                  <span className={cn(
                    "text-xs font-semibold px-2.5 py-1 rounded-full capitalize",
                    subStatus === "active" ? "bg-emerald-500/15 text-emerald-400"
                    : subStatus === "trialing" ? "bg-blue-500/15 text-blue-400"
                    : subStatus === "past_due" ? "bg-red-500/15 text-red-400"
                    : "bg-zinc-700 text-zinc-400"
                  )}>
                    {subStatus === "trialing" ? "Trial" : subStatus.replace("_", " ")}
                  </span>
                )}
              </div>
              <p className="text-zinc-400 text-sm mt-1.5">
                {complimentary
                  ? "Full access, no billing. Nothing to renew or cancel."
                  : billedBy && periodEnd
                  ? <>{subStatus === "active" ? "Renews" : "Access until"} {longDate(periodEnd)} · paid with {billedBy === "paypal" ? "PayPal" : "card"}</>
                  : currentPlan === "free" && !inTrial ? "Upgrade any time to unlock the full daily list." : null}
              </p>
            </div>

            {billedBy && !inTrial && (
              <div className="flex items-center gap-2 shrink-0">
                <button
                  onClick={handlePortal}
                  disabled={loading}
                  className="flex items-center gap-1.5 text-sm px-4 py-2 max-md:min-h-[44px] bg-zinc-800 hover:bg-zinc-700 text-zinc-200 rounded-lg border border-zinc-700 transition-colors disabled:opacity-50"
                >
                  <ExternalLink size={14} />
                  {billedBy === "paypal" ? "Manage in PayPal" : "Manage billing"}
                </button>
                <button
                  onClick={() => setShowCancel(true)}
                  className="flex items-center gap-1.5 text-sm px-4 py-2 max-md:min-h-[44px] text-zinc-400 hover:text-red-400 hover:bg-red-900/20 rounded-lg transition-colors"
                >
                  Cancel plan
                </button>
              </div>
            )}
          </div>

          {/* What the plan includes */}
          {ent && (
            <dl className="border-t border-zinc-800 bg-zinc-800 grid grid-cols-2 sm:grid-cols-4 gap-px">
              {([
                ["Markets", ent.markets >= 99 ? "All" : String(ent.markets)],
                ["Winners per day", ent.winners_per_day >= 10 ? "All 5–10" : `Top ${ent.winners_per_day}`],
                ["Archive", ent.history_days ? `${ent.history_days} days` : "Today only"],
                ["Ad & video proof", !!ent.ad_evidence],
                ["CSV export", !!ent.export_csv],
                ["Suppliers", !!ent.suppliers],
                ["Google Trends", !!ent.search_trends],
                ["Customer avatar", !!ent.avatar],
              ] as [string, string | boolean][]).map(([label, value]) => (
                <div key={label} className="px-5 py-3.5 bg-zinc-900">
                  <dt className="text-zinc-500 text-xs">{label}</dt>
                  <dd className="mt-1 text-sm font-semibold">
                    {typeof value === "string" ? <span className="text-white">{value}</span>
                      : value ? <span className="inline-flex items-center gap-1 text-emerald-400"><Check size={14} /> Included</span>
                      : <span className="inline-flex items-center gap-1 text-zinc-500"><Minus size={14} /> Not included</span>}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </section>

        {/* Payment provider toggle */}
        {(currentPlan === "free" || inTrial) && (
          <div className="flex items-center gap-x-3 gap-y-2 flex-wrap">
            <span className="text-zinc-500 text-sm whitespace-nowrap">Pay with:</span>
            <div className="flex rounded-lg border border-zinc-700 overflow-hidden">
              {(["stripe", "paypal"] as Provider[]).map((p) => (
                <button
                  key={p}
                  onClick={() => setProvider(p)}
                  className={cn(
                    "px-4 py-2.5 md:py-2 max-md:min-h-[44px] text-xs font-medium capitalize transition-colors whitespace-nowrap",
                    provider === p
                      ? "bg-violet-600 text-white"
                      : "bg-zinc-900 text-zinc-400 hover:text-white"
                  )}
                >
                  {p === "stripe" ? "💳 Card" : "🅿️ PayPal"}
                </button>
              ))}
            </div>
          </div>
        )}
        {(currentPlan === "free" || inTrial) && <SecureCheckout provider={provider} />}

        {/* Pricing grid */}
        <section>
          <div className="flex flex-wrap items-end justify-between gap-2 mb-4">
            <h3 className="text-white text-lg font-semibold">{complimentary || (billedBy && !inTrial) ? "All plans" : "Choose a plan"}</h3>
            <p className="text-zinc-500 text-xs">Prices in USD · billed monthly</p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {PLANS.map((plan) => {
              const isTrialPlan = inTrial && plan.id === currentPlan;
              const isCurrent = plan.id === currentPlan && !inTrial;
              const isProcessing = selectedPlan === plan.id && loading;
              // Complimentary accounts can look at the plans but have nothing to buy.
              const canBuy = !isCurrent && plan.id !== "free" && !complimentary;
              const badge = isTrialPlan ? { text: `ON TRIAL · ${trial?.days_left}d LEFT`, cls: "bg-blue-500/15 text-blue-300 border border-blue-500/30" }
                : isCurrent ? { text: "CURRENT PLAN", cls: "bg-emerald-500/15 text-emerald-400 border border-emerald-500/30" }
                : plan.highlight ? { text: "MOST POPULAR", cls: "bg-violet-600 text-white" } : null;

              return (
                <div
                  key={plan.id}
                  className={cn(
                    "relative rounded-2xl border p-5 sm:p-6 flex flex-col",
                    isCurrent ? "border-emerald-500/40 bg-emerald-500/[0.04]"
                    : plan.highlight ? "border-violet-500/50 bg-violet-600/[0.06] ring-1 ring-violet-500/20"
                    : "border-zinc-800 bg-zinc-900"
                  )}
                >
                  {badge && (
                    <span className={cn("absolute -top-2.5 left-5 text-[10px] font-bold px-2.5 py-1 rounded-full whitespace-nowrap", badge.cls)}>
                      {badge.text}
                    </span>
                  )}

                  <p className="text-white font-bold text-lg">{plan.name}</p>
                  <p className="text-zinc-500 text-xs mt-0.5">{plan.tagline}</p>
                  <div className="mt-4 mb-5 flex items-baseline gap-0.5">
                    <span className="text-3xl font-extrabold text-white tracking-tight">{plan.price}</span>
                    <span className="text-zinc-500 text-sm">{plan.period}</span>
                  </div>

                  <ul className="space-y-2.5 flex-1 mb-6 border-t border-zinc-800 pt-5">
                    {plan.features.map((f) => (
                      <li key={f} className="flex items-start gap-2 text-sm text-zinc-300">
                        <Check size={14} className="text-emerald-400 mt-0.5 shrink-0" />
                        {f}
                      </li>
                    ))}
                  </ul>

                  <button
                    onClick={() => canBuy && handleCheckout(plan.id)}
                    disabled={!canBuy || isProcessing}
                    className={cn(
                      "w-full py-2.5 max-md:min-h-[44px] rounded-lg text-sm font-semibold transition-colors flex items-center justify-center gap-2",
                      !canBuy ? "bg-zinc-800/60 text-zinc-500 cursor-default"
                      : plan.highlight ? "bg-violet-600 hover:bg-violet-500 text-white"
                      : "bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border border-zinc-700"
                    )}
                  >
                    {isProcessing ? (
                      <RefreshCw size={14} className="animate-spin" />
                    ) : isCurrent ? (
                      "Current plan"
                    ) : isTrialPlan ? (
                      "Keep Pro after trial"
                    ) : plan.id === "free" ? (
                      inTrial ? "After your trial" : "Free plan"
                    ) : complimentary ? (
                      "—"
                    ) : (
                      plan.cta
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* Trust signals */}
        <ul className="grid grid-cols-2 lg:grid-cols-4 gap-2 border-t border-zinc-800 pt-6">
          {TRUST.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-center justify-center gap-2 rounded-lg bg-zinc-900/60 border border-zinc-800 px-3 py-2.5 text-xs text-zinc-400">
              <Icon size={14} className="text-emerald-400 shrink-0" />
              {text}
            </li>
          ))}
        </ul>
        <p className="text-center text-zinc-600 text-[11px] -mt-4">
          Paid months aren&apos;t refunded — when you cancel, you keep access until the end of the month.
        </p>
      </div>

      {/* Cancel confirmation modal */}
      {showCancel && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div className="bg-zinc-900 border border-zinc-700 rounded-2xl p-6 max-w-sm w-full space-y-4">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-red-500/15 flex items-center justify-center">
                <AlertTriangle size={18} className="text-red-400" />
              </div>
              <div>
                <p className="text-white font-semibold">Cancel subscription?</p>
                <p className="text-zinc-500 text-xs">You&apos;ll keep access until period end</p>
              </div>
            </div>
            {periodEnd && (
              <div className="bg-zinc-800 rounded-lg px-4 py-3 text-sm text-zinc-400">
                Access until{" "}
                <span className="text-white font-medium">
                  {longDate(periodEnd)}
                </span>
              </div>
            )}
            <div className="flex gap-3">
              <button
                onClick={() => setShowCancel(false)}
                className="flex-1 py-2.5 rounded-lg bg-zinc-800 text-zinc-300 text-sm hover:bg-zinc-700 transition-colors"
              >
                Keep plan
              </button>
              <button
                onClick={handleCancel}
                disabled={cancelling}
                className="flex-1 py-2.5 rounded-lg bg-red-600 hover:bg-red-500 text-white text-sm font-semibold transition-colors flex items-center justify-center gap-2"
              >
                {cancelling ? <RefreshCw size={13} className="animate-spin" /> : "Yes, cancel"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
