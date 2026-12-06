import { cn } from "@/lib/utils";

/** Stripe's official "Powered by Stripe" badge (blurple version).
 *  Artwork from stripe.com/newsroom/brand-assets, used unmodified; Stripe asks that it links to stripe.com. */
export default function PoweredByStripe({ size = "md", className }: { size?: "sm" | "md"; className?: string }) {
  const h = size === "sm" ? "h-6" : "h-8";
  return (
    <a href="https://stripe.com" target="_blank" rel="noopener noreferrer"
       className={cn("inline-block shrink-0 opacity-90 hover:opacity-100 transition-opacity", className)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/payments/powered-by-stripe-blurple.png" alt="Powered by Stripe" width={300} height={68}
           className={cn("w-auto", h)} />
    </a>
  );
}
