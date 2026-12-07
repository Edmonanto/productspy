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

/** Send a standard event; does nothing without consent or a Pixel ID.
 *  eventId matches the server's Conversions API event so Meta counts it once. */
export function fbTrack(event: string, params?: Record<string, unknown>, eventId?: string) {
  try {
    if (!PIXEL_ID || readConsent() !== "granted") return;
    loadPixel();
    if (eventId) window.fbq?.("track", event, params ?? {}, { eventID: eventId });
    else window.fbq?.("track", event, params);
  } catch { /* tracking must never break the page */ }
}

/* The ad click id (?fbclid=… on links from Facebook/Instagram ads), kept in this
 * site's own storage for 7 days so the server can tell Meta which ad a signup
 * came from. Not kept when the visitor declined the banner. */
const FBC_KEY = "ps.fbc";
const FBC_DAYS = 7;

export function rememberAdClick() {
  try {
    if (readConsent() === "denied") { localStorage.removeItem(FBC_KEY); return; }
    const id = new URLSearchParams(window.location.search).get("fbclid");
    if (id && /^[A-Za-z0-9_-]{10,500}$/.test(id)) localStorage.setItem(FBC_KEY, `fb.1.${Date.now()}.${id}`);
  } catch {}
}

export function adClickId(): string | undefined {
  try {
    if (readConsent() === "denied") return undefined;
    const v = localStorage.getItem(FBC_KEY);
    const t = Number(v?.split(".")[2]);
    if (!v || !t || Date.now() - t > FBC_DAYS * 864e5) return undefined;
    return v;
  } catch { return undefined; }
}

/** Headers for the API call that first sees a new account (GET /users/me). */
export function metaHeaders(): Record<string, string> {
  const h: Record<string, string> = {};
  if (readConsent() === "denied") h["X-PS-Consent"] = "denied";
  const fbc = adClickId();
  if (fbc) h["X-PS-Fbc"] = fbc;
  return h;
}

export function newEventId(): string {
  try { return crypto.randomUUID(); } catch { return `${Date.now()}-${Math.random().toString(36).slice(2)}`; }
}
