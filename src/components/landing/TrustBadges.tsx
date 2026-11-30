import { CreditCard, Lock, RotateCcw, ShieldCheck, Wallet } from "lucide-react";
import { LANDING_COPY, type Lang } from "@/content/landing-copy";
import { cn } from "@/lib/utils";

const ICONS = [ShieldCheck, Wallet, Lock, RotateCcw];

/** Trust badges for the landing page (text + icons only — no third-party logo artwork).
 *  `compact` = one quiet row for under a CTA; default = the full panel under pricing. */
export default function TrustBadges({ lang = "en", compact = false, className }: { lang?: Lang; compact?: boolean; className?: string }) {
  const t = LANDING_COPY[lang].trust;
  if (compact) {
    return (
      <ul className={cn("flex flex-wrap justify-center gap-x-4 gap-y-1.5 text-[11px] text-zinc-400", className)} aria-label={t.label}>
        {t.items.map((s, i) => {
          const Icon = ICONS[i] ?? ShieldCheck;
          return <li key={s} className="inline-flex items-center gap-1"><Icon size={12} className="text-emerald-400" aria-hidden /> {s}</li>;
        })}
      </ul>
    );
  }
  return (
    <div className={cn("rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4 sm:p-5", className)}>
      <div className="flex flex-col lg:flex-row lg:items-center gap-4">
        <div className="flex items-center gap-3 shrink-0">
          <span className="w-10 h-10 rounded-xl bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center">
            <Lock size={17} className="text-emerald-400" aria-hidden />
          </span>
          <div className="leading-tight">
            <div className="text-white text-sm font-semibold">{t.label}</div>
            <div className="text-zinc-500 text-xs">{t.methods}</div>
          </div>
        </div>
        <ul className="grid grid-cols-2 sm:grid-cols-4 gap-2 flex-1">
          {t.items.map((s, i) => {
            const Icon = ICONS[i] ?? ShieldCheck;
            return (
              <li key={s} className="flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-xs text-zinc-300">
                <Icon size={14} className="text-emerald-400 shrink-0" aria-hidden /> {s}
              </li>
            );
          })}
        </ul>
      </div>
      <p className="mt-3 text-[11px] text-zinc-500 flex items-start gap-1.5">
        <CreditCard size={12} className="shrink-0 mt-px" aria-hidden /> {t.note}
      </p>
    </div>
  );
}
