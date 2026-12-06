import { BadgeCheck, Lock, RotateCcw, ShieldCheck } from "lucide-react";
import PaymentMarks from "@/components/billing/PaymentMarks";
import PoweredByStripe from "@/components/billing/PoweredByStripe";
import { LANDING_COPY, type Lang } from "@/content/landing-copy";
import { cn } from "@/lib/utils";

const POINT_ICONS = [Lock, RotateCcw, BadgeCheck];

/** Checkout trust seal. `compact` = one quiet row under a CTA; default = the full panel
 *  under pricing. Payment tiles show official marks once their files are added (PaymentMarks). */
export default function TrustBadges({ lang = "en", compact = false, className }: { lang?: Lang; compact?: boolean; className?: string }) {
  const t = LANDING_COPY[lang].trust;
  if (compact) {
    return (
      <div className={cn("flex flex-wrap items-center justify-center gap-x-4 gap-y-2", className)}>
        <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-emerald-300">
          <ShieldCheck size={14} aria-hidden /> {t.label}
        </span>
        <PaymentMarks size="sm" />
        <PoweredByStripe size="sm" />
        <span className="inline-flex items-center gap-1 text-[11px] text-zinc-400">
          <RotateCcw size={12} className="text-emerald-400" aria-hidden /> {t.points[1]}
        </span>
      </div>
    );
  }
  return (
    <div className={cn("relative overflow-hidden rounded-2xl border border-emerald-500/20 bg-gradient-to-br from-emerald-500/[0.07] via-zinc-900/80 to-zinc-900/80", className)}>
      <div className="p-5 sm:p-6 grid gap-5 lg:grid-cols-[auto_1fr_auto] lg:items-center">
        {/* Seal */}
        <div className="flex items-center gap-3.5">
          <div className="relative w-14 h-14 shrink-0">
            <div className="absolute inset-0 rounded-full bg-emerald-500/15 ring-1 ring-emerald-400/40" />
            <div className="absolute inset-1.5 rounded-full bg-gradient-to-br from-emerald-400 to-emerald-600 flex items-center justify-center shadow-lg shadow-emerald-900/40">
              <ShieldCheck size={24} className="text-white" aria-hidden />
            </div>
          </div>
          <div className="leading-tight">
            <div className="text-white font-bold">{t.label}</div>
            <div className="text-emerald-300/90 text-xs mt-0.5">{t.ssl}</div>
            <div className="text-zinc-500 text-xs mt-0.5">{t.processors}</div>
          </div>
        </div>

        {/* Accepted methods */}
        <div className="lg:justify-self-center">
          <div className="text-zinc-500 text-[11px] font-semibold uppercase tracking-wider mb-2">{t.accepted}</div>
          <div className="flex flex-wrap items-center gap-3">
            <PaymentMarks />
            <PoweredByStripe />
          </div>
        </div>

        {/* Guarantees */}
        <ul className="space-y-1.5">
          {t.points.map((s, i) => {
            const Icon = POINT_ICONS[i] ?? BadgeCheck;
            return (
              <li key={s} className="flex items-center gap-2 text-sm text-zinc-200">
                <span className="w-6 h-6 rounded-md bg-emerald-500/10 flex items-center justify-center shrink-0">
                  <Icon size={13} className="text-emerald-400" aria-hidden />
                </span>
                {s}
              </li>
            );
          })}
        </ul>
      </div>
      <p className="border-t border-zinc-800/80 px-5 sm:px-6 py-2.5 text-[11px] text-zinc-500">{t.note}</p>
    </div>
  );
}
