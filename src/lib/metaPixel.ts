/**
 * Meta (Facebook) Pixel, loaded only after the visitor accepts marketing cookies.
 * Off entirely until NEXT_PUBLIC_META_PIXEL_ID is set (Vercel env), so nothing changes before then.
 */
export const PIXEL_ID = process.env.NEXT_PUBLIC_META_PIXEL_ID || "";

const CONSENT_KEY = "ps.consent"; // "granted" | "denied"
export type Consent = "granted" | "denied" | null;

type Fbq = ((...args: unknown[]) => void) & { callMethod?: (...a: unknown[]) => void; queue?: unknown[]; loaded?: boolean; version?: string; push?: unknown };
declare global { interface Window { fbq?: Fbq; _fbq?: Fbq } }

export function readConsent(): Consent {
  try {
    const v = localStorage.getItem(CONSENT_KEY);
    return v === "granted" || v === "denied" ? v : null;
  } catch { return null; }
}

export function writeConsent(v: "granted" | "denied") {
  try { localStorage.setItem(CONSENT_KEY, v); } catch {}
  window.dispatchEvent(new Event("ps-consent"));
}

/** Meta's standard base code, written out so it only runs after consent. */
export function loadPixel() {
  if (!PIXEL_ID || typeof window === "undefined" || window.fbq) return;
  const n: Fbq = function (...args: unknown[]) {
    if (n.callMethod) n.callMethod(...args); else n.queue!.push(args);
  } as Fbq;
  n.push = n; n.loaded = true; n.version = "2.0"; n.queue = [];
  window.fbq = n; window._fbq = n;
  const s = document.createElement("script");
  s.async = true;
  s.src = "https://connect.facebook.net/en_US/fbevents.js";
  document.head.appendChild(s);
  window.fbq("init", PIXEL_ID);
}

/** Send a standard event; does nothing without consent or a Pixel ID. */
export function fbTrack(event: string, params?: Record<string, unknown>) {
  try {
    if (!PIXEL_ID || readConsent() !== "granted") return;
    loadPixel();
    window.fbq?.("track", event, params);
  } catch { /* tracking must never break the page */ }
}
