/**
 * Anonymous landing-page events for the signup funnel (backend app/funnel.py).
 * No cookie, no id: just the event, the page language and which button.
 * Sent with sendBeacon as text/plain so it survives navigating away (the
 * click that triggers it usually leaves the page) and needs no CORS preflight.
 */
import { adClickId, fbTrack, newEventId, readConsent } from "@/lib/metaPixel";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export type LandingEvent = "landing_view" | "signup_click";

export function track(event: LandingEvent, data: { lang: string; source?: string }) {
  // Sign-up clicks also reach Meta from our server (backend app/meta_capi.py),
  // with the same event_id as the browser Pixel's Lead so it counts once.
  const extra: Record<string, string | undefined> = {};
  if (event === "signup_click") {
    const eventId = newEventId();
    fbTrack("Lead", { content_name: data.source ?? "signup" }, eventId);
    extra.event_id = eventId;
    extra.consent = readConsent() ?? undefined;
    extra.fbc = adClickId();
    extra.url = window.location.href.split("#")[0];
  }
  try {
    const body = JSON.stringify({ event, ...data, ...extra });
    const blob = new Blob([body], { type: "text/plain" });
    if (navigator.sendBeacon?.(`${API}/events`, blob)) return;
    void fetch(`${API}/events`, { method: "POST", body, headers: { "Content-Type": "text/plain" }, keepalive: true });
  } catch {
    /* analytics must never break the page */
  }
}
