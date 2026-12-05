"use client";

import { useMemo, useState } from "react";
import useSWR from "swr";
import {
  Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { RefreshCw } from "lucide-react";
import Topbar from "@/components/layout/Topbar";
import { STATS_OWNER } from "@/components/layout/Sidebar";
import { useAuth } from "@/context/AuthContext";
import { adminApi, type AdminSegment, type AdminStats } from "@/lib/api";
import { cn } from "@/lib/utils";

const RANGES = [7, 30, 90];
const TZ = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" : "UTC";

const SEGMENTS: { key: AdminSegment; label: string; hint: string; color: string }[] = [
  { key: "paying", label: "Paying", hint: "Paid plan, card or PayPal, active", color: "bg-emerald-500" },
  { key: "card_trial", label: "Trial with card", hint: "Will be charged when the trial ends", color: "bg-sky-500" },
  { key: "past_due", label: "Payment failed", hint: "Past due", color: "bg-red-500" },
  { key: "free_trial", label: "Free trial", hint: "7-day trial, no card", color: "bg-violet-500" },
  { key: "complimentary", label: "Complimentary", hint: "Paid plan given for free", color: "bg-amber-500" },
  { key: "free", label: "Free", hint: "Free plan", color: "bg-zinc-600" },
];
const SEG = Object.fromEntries(SEGMENTS.map((s) => [s.key, s])) as Record<AdminSegment, (typeof SEGMENTS)[number]>;

const usd = (n: number | null | undefined, digits = 2) =>
  n == null ? "—" : `$${n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
const int = (n: number) => n.toLocaleString("en-US");
const shortDay = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";

const TIP = { background: "#18181b", border: "1px solid #3f3f46", borderRadius: 8, fontSize: 12 };
const AXIS = { stroke: "#71717a", fontSize: 11, tickLine: false, axisLine: false } as const;

function Tile({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: "good" | "warn" }) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
      <div className="text-xs text-zinc-400">{label}</div>
      <div className={cn("mt-1 text-2xl font-semibold tabular-nums text-white",
        tone === "good" && "text-emerald-400", tone === "warn" && "text-amber-400")}>{value}</div>
      {sub && <div className="mt-1 text-[11px] text-zinc-500">{sub}</div>}
    </div>
  );
}

function Card({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-white">{title}</h3>
        {note && <span className="text-[11px] text-zinc-500">{note}</span>}
      </div>
      {children}
    </div>
  );
}

function SegmentBar({ k }: { k: AdminStats["kpis"] }) {
  const total = Math.max(1, k.total_users);
  return (
    <Card title="Who your users are" note={`${int(k.total_users)} accounts`}>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-zinc-800">
        {SEGMENTS.map((s) => k.segments[s.key] > 0 && (
          <div key={s.key} className={s.color} style={{ width: `${(k.segments[s.key] / total) * 100}%` }}
               title={`${s.label}: ${k.segments[s.key]}`} />
        ))}
      </div>
      <div className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1.5 sm:grid-cols-3">
        {SEGMENTS.map((s) => (
          <div key={s.key} className="flex items-center justify-between gap-2 text-sm" title={s.hint}>
            <span className="flex items-center gap-2 text-zinc-400"><span className={cn("h-2 w-2 rounded-full", s.color)} />{s.label}</span>
            <span className="tabular-nums text-white">{k.segments[s.key]}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function AdminStatsPage() {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (user?.email?.toLowerCase() !== STATS_OWNER) {
    return (
      <>
        <Topbar title="Not found" />
        <div className="p-6 text-sm text-zinc-400">This page doesn&apos;t exist.</div>
      </>
    );
  }
  return <Stats />;
}

function Stats() {
  const [days, setDays] = useState(30);
  const [filter, setFilter] = useState<AdminSegment | "all">("all");
  const [importing, setImporting] = useState<string | null>(null);
  const { data, error, isLoading, mutate, isValidating } = useSWR(["admin-stats", days, TZ], () => adminApi.stats(days, TZ),
    { refreshInterval: 5 * 60_000 });

  const chart = useMemo(() => (data?.series ?? []).map((d) => ({ ...d, label: shortDay(d.day) })), [data]);
  const users = useMemo(() => (data?.users ?? []).filter((u) => filter === "all" || u.segment === filter), [data, filter]);

  async function importStripe() {
    setImporting("Importing…");
    try {
      const r = await adminApi.backfillPayments();
      setImporting(`${r.recorded} Stripe payment(s) imported`);
      mutate();
    } catch (e) {
      setImporting((e as Error).message);
    }
  }

  const k = data?.kpis;
  const apifyAvg = k?.apify_period != null && data ? k.apify_period / data.days : null;

  return (
    <>
      <Topbar title="Admin stats" />
      <div className="max-w-6xl space-y-5 p-4 md:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-zinc-400">
            Days are in your time zone ({TZ}); Apify reports its spend per UTC day. Refreshes every 5 minutes.
          </p>
          <div className="flex items-center gap-2">
            <button onClick={() => mutate()} title="Refresh"
                    className="rounded-lg border border-zinc-800 bg-zinc-900 p-2 text-zinc-400 hover:text-white">
              <RefreshCw size={14} className={cn(isValidating && "animate-spin")} />
            </button>
            <div className="flex gap-1 rounded-lg border border-zinc-800 bg-zinc-900 p-1">
              {RANGES.map((d) => (
                <button key={d} onClick={() => setDays(d)}
                        className={cn("rounded-md px-3 py-1.5 text-xs font-semibold", d === days ? "bg-violet-600 text-white" : "text-zinc-400 hover:text-white")}>
                  {d} days
                </button>
              ))}
            </div>
          </div>
        </div>

        {error ? (
          <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-300">{(error as Error).message}</div>
        ) : isLoading || !data || !k ? (
          <div className="grid gap-3 sm:grid-cols-3">{[...Array(6)].map((_, i) => <div key={i} className="h-24 animate-pulse rounded-xl border border-zinc-800 bg-zinc-900" />)}</div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <Tile label="Total users" value={int(k.total_users)} sub={`+${k.new_today} today · ${k.active_7d} signed in this week`} />
              <Tile label={`New users · last ${data.days} days`} value={int(k.new_period)} sub={`${k.new_7d} in the last 7 days`} />
              <Tile label="Paying customers" value={int(k.segments.paying)} tone={k.segments.paying ? "good" : undefined}
                    sub={`${k.segments.card_trial} on a card trial${k.cancelling ? ` · ${k.cancelling} cancelling` : ""}${k.segments.past_due ? ` · ${k.segments.past_due} payment failed` : ""}`} />
              <Tile label="MRR (list price)" value={usd(k.mrr)} tone={k.mrr ? "good" : undefined} sub="Active Stripe / PayPal plans" />
              <Tile label={`Revenue · last ${data.days} days`} value={usd(k.revenue_period)}
                    sub={`Today ${usd(k.revenue_today)} · all time ${usd(k.revenue_all_time)}`} />
              <Tile label={`Apify spend · last ${data.days} days`} value={usd(k.apify_period)}
                    tone={apifyAvg != null && apifyAvg * 30 > k.apify_budget ? "warn" : undefined}
                    sub={apifyAvg != null ? `~${usd(apifyAvg)}/day · budget ${usd(k.apify_budget, 0)}/month` : "Apify usage unavailable"} />
            </div>

            <Card title="New users per day" note="Bars: signups · line: total accounts">
              <div className="h-60">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={chart} margin={{ top: 5, right: 5, bottom: 0, left: -15 }}>
                    <CartesianGrid stroke="#27272a" vertical={false} />
                    <XAxis dataKey="label" {...AXIS} minTickGap={18} />
                    <YAxis yAxisId="new" allowDecimals={false} {...AXIS} />
                    <YAxis yAxisId="total" orientation="right" allowDecimals={false} {...AXIS} />
                    <Tooltip contentStyle={TIP} cursor={{ fill: "#27272a" }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Bar yAxisId="new" dataKey="new_users" name="New users" fill="#8b5cf6" radius={[3, 3, 0, 0]} />
                    <Bar yAxisId="new" dataKey="new_paid" name="New paid" fill="#10b981" radius={[3, 3, 0, 0]} />
                    <Line yAxisId="total" dataKey="total_users" name="Total users" stroke="#a1a1aa" strokeWidth={2} dot={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <div className="grid gap-5 lg:grid-cols-2">
              <Card title="Money per day (USD)" note="Revenue in vs Apify spend">
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chart} margin={{ top: 5, right: 5, bottom: 0, left: -15 }}>
                      <CartesianGrid stroke="#27272a" vertical={false} />
                      <XAxis dataKey="label" {...AXIS} minTickGap={18} />
                      <YAxis {...AXIS} />
                      <Tooltip contentStyle={TIP} cursor={{ fill: "#27272a" }} formatter={(v: number) => usd(v)} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <Bar dataKey="revenue" name="Revenue" fill="#10b981" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="apify_usd" name="Apify spend" fill="#f59e0b" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
              <Card title="AI usage per day" note="Calls to the AI model (naming, checks, reports)">
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chart} margin={{ top: 5, right: 5, bottom: 0, left: -15 }}>
                      <CartesianGrid stroke="#27272a" vertical={false} />
                      <XAxis dataKey="label" {...AXIS} minTickGap={18} />
                      <YAxis allowDecimals={false} {...AXIS} />
                      <Tooltip contentStyle={TIP} cursor={{ fill: "#27272a" }}
                               formatter={(v: number, _n, p) => [`${int(v)} calls · ${int(p.payload.ai_tokens)} tokens`, "AI"]} />
                      <Bar dataKey="ai_calls" name="AI calls" fill="#6366f1" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
            </div>

            <SegmentBar k={k} />

            <Card title="Payments" note={`${k.payments_all_time} payment(s)${k.refunds_all_time ? ` · ${k.refunds_all_time} refund(s)` : ""} recorded`}>
              {data.payments.length === 0 ? (
                <div className="text-sm text-zinc-400">
                  No payments recorded yet. New Stripe and PayPal payments are saved automatically from now on.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[520px] text-sm">
                    <thead className="text-xs text-zinc-500"><tr>
                      <th className="p-2 text-left font-medium">Date</th><th className="p-2 text-left font-medium">Customer</th>
                      <th className="p-2 text-left font-medium">Plan</th><th className="p-2 text-left font-medium">Via</th>
                      <th className="p-2 text-right font-medium">Amount</th>
                    </tr></thead>
                    <tbody>
                      {data.payments.map((p, i) => (
                        <tr key={i} className="border-t border-zinc-800">
                          <td className="p-2 text-zinc-400">{when(p.paid_at)}</td>
                          <td className="p-2 text-white">{p.email ?? "—"}</td>
                          <td className="p-2 capitalize text-zinc-300">{p.plan ?? "—"}</td>
                          <td className="p-2 capitalize text-zinc-400">{p.provider}{p.kind === "refund" ? " · refund" : ""}</td>
                          <td className={cn("p-2 text-right tabular-nums", p.amount < 0 ? "text-red-400" : "text-emerald-400")}>
                            {p.currency.toUpperCase() === "USD" ? usd(p.amount) : `${p.amount.toFixed(2)} ${p.currency.toUpperCase()}`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-zinc-500">
                <button onClick={importStripe} disabled={importing === "Importing…"}
                        className="rounded-md border border-zinc-700 px-2.5 py-1 text-zinc-300 hover:text-white disabled:opacity-50">
                  Import past Stripe payments
                </button>
                {importing && <span>{importing}</span>}
                {k.non_usd_payments > 0 && <span>{k.non_usd_payments} non-USD payment(s) are listed but not in the USD totals.</span>}
              </div>
            </Card>

            <Card title="Users" note={`Newest first · ${users.length} shown`}>
              <div className="mb-3 flex flex-wrap gap-1">
                {(["all", ...SEGMENTS.map((s) => s.key)] as const).map((s) => (
                  <button key={s} onClick={() => setFilter(s)}
                          className={cn("rounded-md px-2.5 py-1 text-xs", filter === s ? "bg-zinc-700 text-white" : "text-zinc-400 hover:text-white")}>
                    {s === "all" ? `All (${k.total_users})` : `${SEG[s].label} (${k.segments[s]})`}
                  </button>
                ))}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-sm">
                  <thead className="text-xs text-zinc-500"><tr>
                    <th className="p-2 text-left font-medium">Email</th><th className="p-2 text-left font-medium">Signed up</th>
                    <th className="p-2 text-left font-medium">Last sign-in</th><th className="p-2 text-left font-medium">Plan</th>
                    <th className="p-2 text-left font-medium">Lang</th>
                  </tr></thead>
                  <tbody>
                    {users.map((u, i) => (
                      <tr key={i} className="border-t border-zinc-800">
                        <td className="p-2 text-white">{u.email ?? "—"}</td>
                        <td className="p-2 text-zinc-400">{when(u.created_at)}</td>
                        <td className="p-2 text-zinc-400">{when(u.last_sign_in_at)}</td>
                        <td className="p-2">
                          <span className="inline-flex items-center gap-1.5 text-zinc-300">
                            <span className={cn("h-2 w-2 rounded-full", SEG[u.segment].color)} />
                            <span className="capitalize">{u.plan}</span>
                            <span className="text-[11px] text-zinc-500">{SEG[u.segment].label}{u.cancel_at_period_end ? " · cancelling" : ""}</span>
                          </span>
                        </td>
                        <td className="p-2 text-zinc-400">{u.lang === "fr" ? "🇫🇷" : u.lang === "en" ? "🇬🇧" : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </>
        )}
      </div>
    </>
  );
}
