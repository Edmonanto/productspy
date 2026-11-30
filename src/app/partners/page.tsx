import type { Metadata } from "next";
import Link from "next/link";
import { CalendarClock, DollarSign, Gift, Link2, Wallet } from "lucide-react";
import LegalPage from "@/components/legal/LegalPage";
import { SITE } from "@/lib/site";

export const metadata: Metadata = {
  title: `Partner program — ${SITE.name}`,
  description: "Dropshipping coaches and communities earn 30% of every payment for 12 months. Your students get 25% off their first month.",
  alternates: { canonical: "/partners" },
};

// Numbers match backend/app/partners.py (ATTRIBUTION_DAYS 30, HOLD_DAYS 14) and the partner dashboard.
const COPY = {
  en: {
    title: "Partner program",
    intro: "For dropshipping coaches, communities and creators who already teach product research.",
    tiles: [
      [DollarSign, "30% for 12 months", "of every payment from each customer you bring."],
      [Gift, "25% off for students", "on their first paid month, applied automatically."],
      [Link2, "30-day link", "Students who sign up within 30 days of clicking your link are yours."],
      [Wallet, "Monthly payouts", "By PayPal, Wise or bank transfer, after a 14-day refund window."],
    ] as const,
    howTitle: "How it works",
    how: ["Apply by email with a link to your course, channel or community.", "We approve you and turn on your partner dashboard with your own link.",
      "Share the link. Clicks, signups, commissions and payouts update live in the dashboard."],
    apply: "Apply to become a partner", subject: "ProductSpy partner program",
    already: "Already approved?", dash: "Open your partner dashboard",
    fine: "A commission is cancelled if the payment it came from is refunded or charged back.",
  },
  fr: {
    title: "Programme partenaire",
    intro: "Pour les coachs, communautés et créateurs dropshipping qui enseignent déjà la recherche de produits.",
    tiles: [
      [DollarSign, "30 % pendant 12 mois", "de chaque paiement de chaque client que tu amènes."],
      [Gift, "25 % pour tes élèves", "sur leur premier mois payé, appliqués automatiquement."],
      [Link2, "Lien valable 30 jours", "Les élèves qui s'inscrivent dans les 30 jours après avoir cliqué ton lien sont à toi."],
      [Wallet, "Paiement mensuel", "Par PayPal, Wise ou virement, après une période de remboursement de 14 jours."],
    ] as const,
    howTitle: "Comment ça marche",
    how: ["Postule par e-mail avec un lien vers ta formation, ta chaîne ou ta communauté.", "On valide ta demande et on active ton tableau de bord partenaire avec ton lien.",
      "Partage ton lien. Clics, inscriptions, commissions et paiements s'affichent en direct dans le tableau de bord."],
    apply: "Devenir partenaire", subject: "Programme partenaire ProductSpy",
    already: "Déjà validé ?", dash: "Ouvrir ton tableau de bord partenaire",
    fine: "Une commission est annulée si le paiement d'origine est remboursé ou contesté.",
  },
};

export default function PartnersPage({ searchParams }: { searchParams: { lang?: string } }) {
  const t = searchParams.lang === "fr" ? COPY.fr : COPY.en;
  return (
    <LegalPage title={t.title} showUpdated={false}>
      <p className="text-zinc-400 text-base">{t.intro}</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {t.tiles.map(([Icon, head, body]) => (
          <div key={head} className="bg-zinc-900 border border-zinc-800 rounded-xl p-5 space-y-2">
            <Icon size={18} className="text-violet-400" aria-hidden />
            <div className="text-white font-semibold">{head}</div>
            <div className="text-zinc-400 text-xs">{body}</div>
          </div>
        ))}
      </div>
      <section>
        <h2>{t.howTitle}</h2>
        <ol className="list-decimal pl-5 space-y-1.5">{t.how.map((s) => <li key={s}>{s}</li>)}</ol>
      </section>
      <div className="flex flex-col sm:flex-row sm:items-center gap-3">
        <a href={`mailto:${SITE.supportEmail}?subject=${encodeURIComponent(t.subject)}`}
           className="!text-white inline-flex items-center justify-center gap-2 bg-violet-600 hover:bg-violet-500 font-semibold px-6 py-3 rounded-xl">
          {t.apply}
        </a>
        <span className="text-zinc-500 text-xs">{t.already} <Link href="/dashboard/partner">{t.dash}</Link></span>
      </div>
      <p className="text-zinc-500 text-xs flex items-start gap-1.5"><CalendarClock size={12} className="mt-0.5 shrink-0" aria-hidden /> {t.fine}</p>
    </LegalPage>
  );
}
