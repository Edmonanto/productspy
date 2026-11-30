import { cn } from "@/lib/utils";

/**
 * Accepted payment methods as card-shaped tiles.
 *
 * Official brand artwork: download each brand's merchant "acceptance mark" from its own
 * brand centre, save it in /public/payments/<id>.svg, then add the id to LOGO_FILES.
 * Until a file is listed, the tile shows the brand name as text (no logo artwork drawn here).
 */
export const LOGO_FILES: string[] = []; // e.g. ["visa", "mastercard", "amex", "paypal", "stripe"]

export const METHODS = [
  { id: "visa", name: "Visa" },
  { id: "mastercard", name: "Mastercard" },
  { id: "amex", name: "Amex" },
  { id: "paypal", name: "PayPal" },
] as const;

export default function PaymentMarks({ size = "md", className, dim }: { size?: "sm" | "md"; className?: string; dim?: (id: string) => boolean }) {
  const box = size === "sm" ? "h-6 w-10 text-[8px]" : "h-8 w-[52px] text-[10px]";
  return (
    <ul className={cn("flex flex-wrap items-center gap-1.5", className)} aria-label="Accepted payment methods">
      {METHODS.map((m) => (
        <li key={m.id} title={m.name}
            className={cn("rounded-[5px] bg-white flex items-center justify-center px-1 shadow-sm ring-1 ring-black/5 transition-opacity",
                          box, dim?.(m.id) && "opacity-40")}>
          {LOGO_FILES.includes(m.id) ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={`/payments/${m.id}.svg`} alt={m.name} className="max-h-[70%] max-w-full object-contain" />
          ) : (
            <span className="font-extrabold tracking-tight text-zinc-800 leading-none truncate">{m.name}</span>
          )}
        </li>
      ))}
    </ul>
  );
}
