"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/context/AuthContext";
import { PIXEL_ID, fbTrack, readConsent, rememberAdClick, writeConsent, type Consent } from "@/lib/metaPixel";

const COPY = {
  en: {
    text: "We'd like to use a Facebook (Meta) cookie to measure which of our ads bring visitors. It's optional.",
    accept: "Accept", decline: "Decline", more: "Privacy policy",
  },
  fr: {
    text: "Nous aimerions utiliser un cookie Facebook (Meta) pour mesurer quelles publicités nous amènent des visiteurs. C'est facultatif.",
    accept: "Accepter", decline: "Refuser", more: "Confidentialité",
  },
};
const NEW_ACCOUNT_MS = 24 * 3600 * 1000;

/** Mounted in the root layout: consent banner + PageView on each route + CompleteRegistration
 *  once for a new account (covers email and Google signups). Renders nothing without a Pixel ID. */
export default function MetaPixel() {
  const pathname = usePathname();
  const { user } = useAuth();
  const [consent, setConsent] = useState<Consent>("denied");

  useEffect(() => {
    const sync = () => { setConsent(readConsent()); rememberAdClick(); };
    sync();
    window.addEventListener("ps-consent", sync);
    return () => window.removeEventListener("ps-consent", sync);
  }, []);

  useEffect(() => {
    if (consent === "granted") fbTrack("PageView");
  }, [pathname, consent]);

  useEffect(() => {
    if (consent !== "granted" || !user?.created_at) return;
    if (Date.now() - new Date(user.created_at).getTime() > NEW_ACCOUNT_MS) return;
    const key = `ps.reg.${user.id}`;
    try {
      if (localStorage.getItem(key)) return;
      localStorage.setItem(key, "1");
    } catch { return; }
    fbTrack("CompleteRegistration", { content_name: "free_trial" }, `reg_${user.id}`);
  }, [user, consent]);

  if (!PIXEL_ID || consent !== null) return null;
  const t = pathname.startsWith("/fr") ? COPY.fr : COPY.en;
  return (
    <div role="dialog" aria-label="Cookies"
         className="fixed bottom-4 left-4 right-4 sm:right-auto sm:max-w-sm z-[60] rounded-xl border border-zinc-700 bg-zinc-900/95 backdrop-blur p-4 shadow-xl shadow-black/40">
      <p className="text-sm text-zinc-300">
        {t.text} <Link href="/privacy" className="text-violet-400 hover:text-violet-300 underline">{t.more}</Link>
      </p>
      <div className="mt-3 flex gap-2">
        <button onClick={() => writeConsent("granted")}
                className="flex-1 rounded-lg bg-violet-600 hover:bg-violet-500 px-3 py-2 text-sm font-semibold text-white">{t.accept}</button>
        <button onClick={() => writeConsent("denied")}
                className="flex-1 rounded-lg border border-zinc-700 hover:bg-zinc-800 px-3 py-2 text-sm font-semibold text-zinc-200">{t.decline}</button>
      </div>
    </div>
  );
}
