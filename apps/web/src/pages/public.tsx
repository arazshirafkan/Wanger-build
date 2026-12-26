import { ArrowRight, Check, CodeXml, Menu as MenuIcon, X } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink } from "react-router";
import { Button, buttonClass, cn } from "@/components/ui";
import { number } from "@/lib/format";
import { useMe } from "@/lib/session";
import { LanguageMenu, Logo } from "./shell";

const REPO = "https://github.com/arazshirafkan/wanger-build";
export function PublicFrame({ children, title }: { children: ReactNode; title: string }) {
  const { t } = useTranslation();
  const { data: me } = useMe();
  const [open, setOpen] = useState(false);
  useEffect(() => { document.title = `${title} | Wanger Build`; }, [title]);
  const links = [["Features", "/features"], ["Pricing", "/pricing"], ["Help", "/help"]] as const;
  return (
    <div className="flex min-h-full flex-col bg-sheet">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:z-50 focus:bg-sheet focus:p-3">{t("Skip to content")}</a>
      <header className="border-b border-ink"><div className="mx-auto flex h-16 max-w-6xl items-center gap-2 px-4">
        <Link to="/"><Logo /></Link>
        <nav aria-label={t("Main")} className="ms-8 flex gap-6 max-md:hidden">{links.map(([l, to]) => <NavLink key={to} to={to} className={({ isActive }) => cn("border-b-3 py-1", isActive ? "border-mark" : "border-transparent hover:border-rule")}>{t(l)}</NavLink>)}</nav>
        <span className="flex-1" /><LanguageMenu signedIn={!!me} />
        {me ? <Link to="/app" className={buttonClass({ kind: "primary" })}>{t("Open the app")}</Link> : <><Link to="/login" className={cn(buttonClass({ kind: "quiet" }), "max-sm:hidden")}>{t("Sign in")}</Link><Link to="/register" className={buttonClass({ kind: "primary" })}>{t("Create an account")}</Link></>}
        <Button kind="quiet" size="icon" className="md:hidden" aria-expanded={open} aria-label={t("Menu")} onClick={() => setOpen(!open)}>{open ? <X /> : <MenuIcon />}</Button>
      </div>{open && <nav className="border-t px-4 py-2 md:hidden">{[...links, ...(me ? [] : [["Sign in", "/login"] as const])].map(([l, to]) => <Link key={to} to={to} className="block py-3" onClick={() => setOpen(false)}>{t(l)}</Link>)}</nav>}</header>
      <main id="main" className="flex-1">{children}</main>
      <footer className="border-t border-ink"><div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-6 text-soft"><span>{t("Wanger Build is open-source software under the MIT licence.")}</span><a href={REPO} className="inline-flex items-center gap-1.5 hover:text-ink"><CodeXml className="size-4" aria-hidden />{t("Source code")}</a><a href="/api/v1/docs" className="hover:text-ink">{t("API reference")}</a></div></footer>
    </div>
  );
}

/** The product's argument, made with the product's own arithmetic: late steel only matters once the float is gone. */
function DelayDemo() {
  const { t } = useTranslation();
  const calm = useReducedMotion();
  const [late, setLate] = useState(9);
  const float = 4, slip = Math.max(0, late - float), total = 50;
  const bars: [string, number, number, boolean][] = [["Foundations", 0, 16, true], ["Steel delivery", 6, 6 + late, false], ["Steel frame", 16 + slip, 12, true], ["Roof", 28 + slip, 8, true], ["Handover", 36 + slip, 4, true]];
  return (
    <figure className="border border-ink bg-sheet">
      <div className="border-b border-ink px-4 py-3"><label htmlFor="late" className="block font-medium">{t("The steel arrives {{n}} days late", { n: number(late) })}</label><input id="late" type="range" min={0} max={14} value={late} onChange={(e) => setLate(Number(e.target.value))} className="mt-2 h-8 w-full accent-blue" /></div>
      <div className="relative space-y-2.5 px-4 py-4">{bars.map(([n, s, d, hot]) => <div key={n} className="grid grid-cols-[6.5rem_1fr] items-center gap-2 text-[13px]"><span>{t(n)}</span><span className="relative h-4 bg-ground"><motion.i className={cn("absolute inset-y-0", n === "Steel delivery" ? "bg-warn/75" : hot && slip ? "bg-bad" : "bg-blue-2")} initial={false} animate={{ insetInlineStart: `${(s / total) * 100}%`, width: `${(d / total) * 100}%` }} transition={{ duration: calm ? 0 : 0.35, ease: "easeOut" }} /></span></div>)}</div>
      <figcaption aria-live="polite" className="grid grid-cols-2 border-t border-ink"><span className="border-e border-ink px-4 py-3"><span className="cap block">{t("Handover")}</span><strong className={cn("text-lg", slip ? "text-bad" : "text-good")}>{slip ? t("{{n}} days later", { n: number(slip) }) : t("Not affected")}</strong></span><span className="px-4 py-3"><span className="cap block">{t("Why")}</span>{slip ? t("{{late}} days late, {{float}} days of float", { late: number(late), float: number(float) }) : t("The float absorbs the delay")}</span></figcaption>
      <p className="border-t px-4 py-2 text-[12px] text-soft">{t("Illustration with sample figures")}</p>
    </figure>
  );
}
const CHAIN = [["Estimate", "Quantities with their working, from a formula or a measurement on a drawing."], ["Budget", "Copied from the approved estimate. Changes need a revision with a reason."], ["Order", "A commitment, not a cost. Bids are compared line by line."], ["Receipt", "What the site accepted, recorded without showing prices."], ["Invoice", "Actual cost, checked against the order and the receipt."], ["Payment", "Settles the invoice. It is never counted twice."]] as const;
export function Landing() {
  const { t } = useTranslation();
  return (
    <PublicFrame title={t("Build smarter. Control everything. Deliver better.")}>
      <section className="mx-auto grid max-w-6xl items-center gap-10 px-4 py-14 lg:grid-cols-[1.1fr_1fr] lg:py-20">
        <div><h1 className="text-4xl leading-[1.12] sm:text-5xl">{t("Build smarter. Control everything. Deliver better.")}</h1><p className="mt-5 max-w-xl text-lg leading-7 text-soft">{t("Wanger Build keeps the schedule, the money and the site records of a construction project in one connected system, so you can see what a late delivery or a failed inspection really changes.")}</p>
          <div className="mt-8 flex flex-wrap gap-3"><Link to="/register" className={cn(buttonClass({ kind: "primary" }), "min-h-11 px-5")}>{t("Create an account")}<ArrowRight className="rtl:rotate-180" /></Link><Link to="/features" className={cn(buttonClass({ kind: "plain" }), "min-h-11 px-5")}>{t("See the features")}</Link></div></div>
        <DelayDemo />
      </section>
      <section className="border-y border-ink bg-ground"><div className="mx-auto max-w-6xl px-4 py-14"><h2 className="text-2xl">{t("Follow every amount from estimate to payment")}</h2><ol className="mt-6 grid border-s border-t border-ink bg-sheet sm:grid-cols-2 lg:grid-cols-3">{CHAIN.map(([h, d], i) => <li key={h} className="border-e border-b border-ink p-5"><span className="flex items-baseline justify-between"><h3 className="text-lg">{t(h)}</h3><span className="num text-soft" aria-hidden>{number(i + 1)}</span></span><p className="mt-1.5 text-soft">{t(d)}</p></li>)}</ol></div></section>
      <section className="mx-auto grid max-w-6xl gap-x-12 gap-y-10 px-4 py-14 md:grid-cols-3">{[["It shows its reasons", "Every warning names the rule, the assumptions and the records behind it. You can check it instead of trusting it."], ["It works where the signal does not", "Daily reports, progress, receipts and inspections can be entered offline. They are sent once, in order, and conflicts are shown to you."], ["It has no home country", "Currency, units, calendar, weekend, time zone and language are settings. English and Persian are included."]].map(([h, d]) => <div key={h}><h2 className="text-xl">{t(h!)}</h2><p className="mt-2 text-soft">{t(d!)}</p></div>)}</section>
    </PublicFrame>
  );
}

const FEATURES: [string, string[]][] = [
  ["Plan and progress", ["Work breakdown, activities, milestones and four kinds of dependency with lag", "Critical path, total and free float on your own working calendar", "Baselines, data date and variance in working days", "Progress claims that only count once approved, linked to reports and inspections"]],
  ["Estimate and cost", ["Bills of quantities with formulas, measurements, waste, overheads and contingency", "Estimate revisions compared by quantity and by rate", "Budgets, budget revisions, commitments, actual cost, payments and forecast", "Exchange rates with date and source on every converted amount"]],
  ["Procurement", ["Requests, invitations to quote, quotations and side-by-side comparison", "Purchase orders, deliveries, partial receipts and returns", "Matching of order, receipt and invoice", "Supplier performance from real receipts"]],
  ["Site", ["Daily reports with people, plant, materials, weather and delays", "Offline entry with photos and a sync centre", "Equipment, assignments, certificates and timesheets", "Goods receipts without price information"]],
  ["Documents and coordination", ["Drawing register with revisions, approval and superseded marking", "RFIs, submittals and correspondence with due dates", "Search inside PDF and Word text", "Links between any two records"]],
  ["Quality, safety and contracts", ["Checklists, inspections, defects, non-conformances and corrective actions", "Hazards with scored assessments, and incidents", "Contracts, obligations, change orders and claims", "Handover items and an asset register"]],
  ["Insight", ["Rule-based warnings with evidence and assumptions", "What-if calculation for delays, deliveries and changes", "Risk register with probability, impact and exposure", "Summaries with a source for every statement"]],
  ["Administration", ["Built-in and custom roles, per organization and per project", "Audit log that the application cannot change", "API tokens, signed webhooks and an OpenAPI description", "Exports to CSV, Excel and PDF from every register"]],
];
export function Features() {
  const { t } = useTranslation();
  return (
    <PublicFrame title={t("Features")}><div className="mx-auto max-w-6xl px-4 py-12"><h1 className="text-3xl">{t("Features")}</h1><p className="mt-3 max-w-2xl text-lg text-soft">{t("What works in the current version.")}</p>
      <div className="mt-8 grid border-s border-t border-ink md:grid-cols-2">{FEATURES.map(([h, list]) => <section key={h} className="border-e border-b border-ink p-5"><h2 className="text-lg">{t(h)}</h2><ul className="mt-3 space-y-2">{list.map((x) => <li key={x} className="flex gap-2.5"><Check className="mt-1 size-4 shrink-0 text-good" aria-hidden />{t(x)}</li>)}</ul></section>)}</div>
      <section className="mt-10 max-w-3xl"><h2 className="text-xl">{t("What it does not do")}</h2><p className="mt-2 text-soft">{t("Wanger Build is not a drawing or modelling program and does no structural calculation. It stores drawings and IFC models from your design tools and connects them to the work. It does not display 3D models yet, and it does not certify compliance with any standard.")}</p></section></div></PublicFrame>
  );
}
export function Pricing() {
  const { t } = useTranslation();
  return (
    <PublicFrame title={t("Pricing")}><div className="mx-auto max-w-4xl px-4 py-12"><h1 className="text-3xl">{t("Pricing")}</h1><p className="mt-3 max-w-2xl text-lg text-soft">{t("The software is free to run on your own server, with every feature. A paid hosted service is not on sale yet.")}</p>
      <section className="mt-8 border border-ink"><div className="border-b border-ink px-5 py-4"><h2 className="text-xl">{t("Self-hosted")}</h2><p className="text-soft">{t("MIT licence, no licence fee")}</p></div><ul className="space-y-2 px-5 py-4">{["All modules, without limits on projects or people", "Runs with Docker Compose on one server, or on your own PostgreSQL and S3-compatible storage", "Your data stays where you put it", "You are responsible for hosting, backups and updates"].map((x) => <li key={x} className="flex gap-2.5"><Check className="mt-1 size-4 shrink-0 text-good" aria-hidden />{t(x)}</li>)}</ul><div className="border-t border-ink px-5 py-4"><a className={buttonClass({ kind: "primary" })} href={REPO}><CodeXml />{t("Get the source code")}</a></div></section>
      <section className="mt-8"><h2 className="text-xl">{t("For operators of a hosted service")}</h2><p className="mt-2 text-soft">{t("The application can limit the number of projects and members per organization. Payment processing is not included.")}</p></section></div></PublicFrame>
  );
}

const HELP: [string, [string, string][]][] = [
  ["Getting started", [["Set up a project", "Create a project, open the schedule and add activities with durations. Link them with dependencies, then save a baseline. The critical path and the finish date are calculated after every change."], ["Invite your team", "Open Members and roles, invite someone by e-mail and choose a role. Then add the person to the project under Project details and team. People see only the projects they belong to, unless their role covers all projects."], ["Find things quickly", "Press Ctrl+K (Cmd+K on a Mac) to search the records of the open project, jump to a page or start a new record."]]],
  ["Schedule", [["What the data date is", "The day up to which progress has been counted. Work that is not finished is planned from that day on. Move it forward each time you update the project."], ["What float means", "The number of working days an activity can slip before it moves the project finish. Activities without float are critical."], ["Importing a schedule", "Use the More menu on the schedule page. The file needs a code and a name for each activity. Write predecessors as A10; A20 SS+3, with a space before FS, SS, FF or SF. Export uses the same columns."], ["Why progress does not change at once", "Site teams claim progress. The activity moves when someone with approval rights accepts the claim."]]],
  ["Cost", [["Committed, received, actual and paid", "An issued order is committed. Accepted goods are received. An approved invoice is actual cost. A payment settles it. They describe the same money at different stages and are never added together."], ["How the forecast is made", "If you enter an estimate to complete, it is added to the actual cost. Otherwise the forecast is the budget, or the commitments when they already exceed the budget."], ["Working in several currencies", "Record exchange rates with a date and a source. Every converted amount keeps the rate it used. Without a rate the record cannot be approved."]]],
  ["On site", [["Working without a connection", "Open the project once while online. After that, daily reports, progress, tasks, receipts, observations, inspections, defects and incidents can be entered offline. The yellow button at the top shows how much is waiting."], ["When a conflict appears", "Someone else changed the same record while you were offline. The sync centre shows both versions and you decide which one counts."]]],
  ["Documents", [["Revisions", "Upload each new file as a revision. It becomes current when it is approved, and the previous one is marked as superseded."], ["Searching inside files", "Text is read from PDF, Word and text files when they are uploaded. Scanned pages without a text layer cannot be searched."]]],
];
export function HelpContent() {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const hit = (s: string) => t(s).toLowerCase().includes(term.trim().toLowerCase());
  const found = HELP.map(([g, items]) => [g, items.filter(([q, a]) => hit(q) || hit(a))] as const).filter(([, i]) => i.length);
  return (
    <div className="mx-auto max-w-3xl px-4 py-8"><h1 className="text-3xl">{t("Help centre")}</h1><input type="search" aria-label={t("Search help")} placeholder={t("Search help")} className="field mt-5" value={term} onChange={(e) => setTerm(e.target.value)} />
      {found.map(([g, items]) => <section key={g} className="mt-8"><h2 className="border-b border-ink pb-1.5 text-xl">{t(g)}</h2>{items.map(([q, a]) => <details key={q} open={!!term.trim() || undefined} className="border-b py-3"><summary className="cursor-pointer font-medium">{t(q)}</summary><p className="mt-2 max-w-2xl text-soft">{t(a)}</p></details>)}</section>)}
      {!found.length && <p className="mt-8 text-soft">{t("Nothing matches")}</p>}
      <section className="mt-8"><h2 className="border-b border-ink pb-1.5 text-xl">{t("Keyboard")}</h2><dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">{[["Ctrl K", "Search or jump to"], ["Tab", "Next control"], ["Esc", "Close a panel or dialog"], ["↑ ↓", "Move in a list of choices"]].map(([k, d]) => <div key={k} className="contents"><dt><kbd dir="ltr" className="border border-rule bg-ground px-1.5 py-0.5">{k}</kbd></dt><dd>{t(d!)}</dd></div>)}</dl></section></div>
  );
}
export const HelpPublic = () => { const { t } = useTranslation(); return <PublicFrame title={t("Help centre")}><HelpContent /></PublicFrame>; };
export function NotFound() {
  const { t } = useTranslation();
  return <PublicFrame title={t("Page not found")}><div className="mx-auto max-w-3xl px-4 py-16"><h1 className="text-3xl">{t("Page not found")}</h1><p className="mt-3 text-soft">{t("The address may be mistyped, or the page has moved.")}</p><Link to="/app" className={cn(buttonClass({ kind: "primary" }), "mt-6")}>{t("Go to the app")}</Link></div></PublicFrame>;
}
