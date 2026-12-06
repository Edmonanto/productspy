import { Lock, ShieldCheck } from "lucide-react";
import PaymentMarks from "@/components/billing/PaymentMarks";
import PoweredByStripe from "@/components/billing/PoweredByStripe";
import { cn } from "@/lib/utils";

/** Trust panel under the payment-provider toggle: what's accepted, who processes it, and that
 *  card numbers never touch our servers (Stripe Checkout and PayPal are hosted by them). */
export default function SecureCheckout({ provider, className }: { provider: "stripe" | "paypal"; className?: string }) {
  return (
    <div className={cn("rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3 flex flex-col sm:flex-row sm:items-center gap-3", className)}>
      <div className="flex items-center gap-2 shrink-0">
        <span className="w-8 h-8 rounded-lg bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center">
          <Lock size={14} className="text-emerald-400" aria-hidden />
        </span>
        <div className="leading-tight">
          <div className="text-white text-sm font-semibold">Secure checkout</div>
          <div className="text-zinc-500 text-[11px]">256-bit SSL encryption</div>
        </div>
      </div>
      <PaymentMarks size="sm" className="sm:ml-2" dim={(id) => (provider === "paypal") !== (id === "paypal")} />
      {provider === "stripe" && <PoweredByStripe size="sm" />}
      <p className="text-zinc-500 text-[11px] sm:ml-auto sm:max-w-xs flex items-start gap-1.5">
        <ShieldCheck size={12} className="text-emerald-400 shrink-0 mt-px" aria-hidden />
        <span>
          Processed by {provider === "paypal" ? "PayPal" : "Stripe"} on their own secure page.
          We never see or store your card details.
        </span>
      </p>
    </div>
  );
}
