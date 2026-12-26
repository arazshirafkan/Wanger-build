import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Check, SlidersHorizontal, TriangleAlert, X } from "lucide-react";
import { lazy, type ReactNode, Suspense, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Insight } from "@/components/insight";
import { Button, cn, Dialog, Empty, Failed, IconButton, Loading, Panel, Skeleton, Status, TitleBlock } from "@/components/ui";
import { get, patch, type Rec } from "@/lib/api";
import { date, dayMonth, money, number, percent, signed } from "@/lib/format";
import { words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { client, useMe, useWorkspace } from "@/lib/session";
import { Page } from "./shell";

const Bars = lazy(() => import("@/components/charts"));
export const HEALTH = { green: ["On track", "bg-good-bg text-good", Check], amber: ["Watch", "bg-warn-bg text-warn", TriangleAlert], red: ["Act now", "bg-bad-bg text-bad", X], none: ["No data", "bg-ground text-soft", null] } as const;
export function Health({ value, label }: { value: string | null; label?: string }) {
  const { t } = useTranslation();
  const [text, tone, Icon] = HEALTH[(value ?? "none") as keyof typeof HEALTH] ?? HEALTH.none;
  return <span className={cn("inline-flex items-center gap-1.5 rounded-[2px] px-1.5 py-0.5 text-[13px] whitespace-nowrap", tone)}>{Icon && <Icon className="size-3.5" aria-hidden />}{label && <span>{label}:</span>}{t(text)}</span>;
}
/** Target, baseline and forecast on one time line: the question everyone opens this page to answer. */
function FinishLine({ s }: { s: Rec }) {
  const { t } = useTranslation();
  if (!s.forecast_finish) return <Empty title={t("No schedule yet")} action={<Link className="text-blue-2 underline" to="schedule">{t("Open the schedule")}</Link>}>{t("Add activities and link them to see a forecast finish.")}</Empty>;
  const points = [["Start", s.project_start, "bg-ink"], ["Data date", s.data_date, "bg-mark ring-1 ring-ink"], ["Target", s.target_finish, "bg-soft"], ["Forecast finish", s.forecast_finish, (s.days_after_target ?? 0) > 0 ? "bg-bad" : "bg-good"]].filter(([, d]) => d) as [string, string, string][];
  const times = points.map(([, d]) => Date.parse(d)), min = Math.min(...times), span = Math.max(...times) - min || 1;
  const at = (d: string) => ((Date.parse(d) - min) / span) * 100;
  const late = s.days_after_target ?? 0;
  return (
    <div className="px-5 pt-4 pb-5">
      <p className="text-2xl leading-8 font-semibold">{date(s.forecast_finish, "long")}</p>
      <p className={cn("mt-0.5", late > 0 ? "text-bad" : "text-soft")}>{s.target_finish ? late > 0 ? t("Forecast finish, {{n}} working days after the target", { n: number(late) }) : late < 0 ? t("Forecast finish, {{n}} working days before the target", { n: number(-late) }) : t("Forecast finish, on the target date") : t("Forecast finish. No target date is set.")}</p>
      <div className="relative mt-9 mb-9 h-1.5 bg-line max-sm:hidden" aria-hidden>
        {s.data_date && <div className="absolute inset-y-0 start-0 bg-blue" style={{ width: `${at(s.data_date)}%` }} />}
        {points.map(([name, d, tone], i) => <div key={name} className="absolute top-1/2" style={{ insetInlineStart: `${at(d)}%` }}>
          <span className={cn("absolute size-3 -translate-y-1/2 rotate-45 ltr:-translate-x-1/2 rtl:translate-x-1/2", tone)} />
          <span className={cn("absolute whitespace-nowrap text-[12px]", i % 2 ? "bottom-3" : "top-3", at(d) > 85 ? "end-0" : at(d) < 10 ? "start-0" : "ltr:-translate-x-1/2 rtl:translate-x-1/2")}>{t(name)} <span className="text-soft">{dayMonth(d)}</span></span>
        </div>)}
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-2 max-sm:mt-4">
        <div><dt className="cap">{t("Complete")}</dt><dd className="num font-medium">{percent(s.percent_complete)}</dd></div>
        <div><dt className="cap">{t("Critical activities")}</dt><dd className="font-medium">{t("{{n}} of {{total}}", { n: number(s.critical_count), total: number(s.activity_count) })}</dd></div>
        {s.baseline_finish && <div><dt className="cap">{t("Against baseline")}</dt><dd className="num font-medium">{t("{{n}} days", { n: signed(s.days_after_baseline) })}</dd></div>}
      </dl>
    </div>
  );
}
function CostStrip({ c }: { c: Rec }) {
  const { t } = useTranslation();
  if (!c.budget) return <Empty title={t("No approved budget")} action={<Link className="text-blue-2 underline" to="r/budgets">{t("Open budgets")}</Link>}>{t("Approve a budget to compare commitments and actual cost with it.")}</Empty>;
  const x = c.totals, top = Math.max(Number(x.revised), Number(x.forecast), Number(x.committed)) || 1, over = Number(x.variance) < 0;
  return (
    <div className="px-5 py-4">
      <p className="num text-2xl leading-8 font-semibold">{money(x.forecast, c.currency)}</p>
      <p className={over ? "text-bad" : "text-soft"}>{over ? t("Forecast cost, {{amount}} over the budget", { amount: money(String(x.variance).replace("-", "")) }) : Number(x.variance) ? t("Forecast cost, {{amount}} below the budget", { amount: money(x.variance) }) : t("Forecast cost, equal to the budget")}</p>
      <dl className="mt-4 space-y-2">{[["Revised budget", x.revised, "bg-ink"], ["Committed", x.committed, "bg-blue-2"], ["Actual", x.actual, "bg-blue"], ["Paid", x.paid, "bg-rule"]].map(([k, v, tone]) => (
        <div key={k} className="grid grid-cols-[7.5rem_1fr_7.5rem] items-center gap-3"><dt className="text-[13px]">{t(k!)}</dt><dd aria-hidden className="h-2.5 bg-ground"><div className={cn("h-full", tone)} style={{ width: `${Math.min(100, (Number(v) / top) * 100)}%` }} /></dd><dd className="num text-end">{money(v)}</dd></div>
      ))}</dl>
      <Link to="cost" className="mt-3 inline-block text-blue-2 hover:underline">{t("Open the cost report")}</Link>
    </div>
  );
}
const PANELS = ["schedule", "cost", "insights", "approvals", "open", "milestones", "site"] as const;
const NAMES: Record<string, string> = { schedule: "Finish date", cost: "Cost", insights: "What needs attention", approvals: "Waiting for your approval", open: "Open records", milestones: "Milestones", site: "Latest site reports" };

export function useOverview() {
  const w = useWorkspace();
  return useQuery<Rec>({ queryKey: ["overview", w.projectId], queryFn: () => get(`${w.path}/overview`) });
}
export default function Overview() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const { data: me } = useMe();
  const q = useOverview();
  const [editing, setEditing] = useState(false);
  const layout: { order: string[]; hidden: string[] } = me?.user.preferences?.overview ?? { order: [...PANELS], hidden: [] };
  const order = [...layout.order.filter((p) => (PANELS as readonly string[]).includes(p)), ...PANELS.filter((p) => !layout.order.includes(p))];
  const saveLayout = async (next: typeof layout) => {
    const user = { ...me!.user, preferences: { ...me!.user.preferences, overview: next } };
    client.setQueryData(["me"], { ...me!, user });
    await patch("/auth/me", { preferences: user.preferences });
  };
  if (q.error && !q.data) return <Page><Failed error={q.error} retry={() => void q.refetch()} /></Page>;
  const d = q.data, p = w.project!;
  const link = (r: Rec) => (r.type === "document_revisions" && r.parent_id ? recordUrl(w.orgUrl, w.projectId, "documents", r.parent_id) : recordUrl(w.orgUrl, w.projectId, r.type, r.id));
  const content: Record<string, () => ReactNode> = {
    schedule: () => d!.schedule && <FinishLine s={d!.schedule} />,
    cost: () => d!.cost && <CostStrip c={d!.cost} />,
    insights: () => d!.insights.length ? <ul className="divide-y">{d!.insights.slice(0, 4).map((i: Rec) => <Insight key={i.key} data={i} compact />)}</ul> : <Empty title={t("Nothing needs attention")}>{t("The rules check schedule, cost, supply, quality and safety records each time this page opens.")}</Empty>,
    approvals: () => d!.approvals.length ? <ul className="divide-y">{d!.approvals.map((a: Rec) => <li key={a.id}><Link to={link(a)} className="flex items-center justify-between gap-3 px-4 py-2.5 hover:bg-hover"><span className="min-w-0"><span className="cap block">{t(w.meta.resources[a.type]?.label ?? words(a.type))}</span><bdi className="block truncate">{a.label}</bdi></span><Status value={a.status} /></Link></li>)}</ul> : <p className="px-4 py-6 text-soft">{t("Nothing is waiting for you.")}</p>,
    open: () => <ul className="grid grid-cols-2 sm:grid-cols-3">{[...(d!.tasks ? [["tasks", d!.tasks.open, d!.tasks.overdue]] : []), ...Object.entries(d!.open ?? {}).map(([k, v]) => [k, v, 0])].map(([k, v, late]: any) => (
      <li key={k} className="-mb-px border-e border-b"><Link to={`r/${k}`} className="block px-4 py-3 hover:bg-hover"><span className="cap block">{t(words(k))}</span><span className="num text-xl font-semibold">{number(v)}</span>{late > 0 && <span className="ms-2 text-[13px] text-bad">{t("{{n}} overdue", { n: number(late) })}</span>}</Link></li>
    ))}</ul>,
    milestones: () => d!.milestones?.length ? <ul className="divide-y">{d!.milestones.map((m: Rec) => <li key={m.id}><Link to={`r/activities/${m.id}`} className="flex items-center gap-3 px-4 py-2.5 hover:bg-hover"><span aria-hidden className={cn("size-2.5 rotate-45", m.is_critical ? "bg-bad" : "bg-ink")} /><bdi className="min-w-0 flex-1 truncate">{m.name}</bdi><span>{date(m.finish)}</span>{!!m.finish_variance_days && <span className={cn("num w-16 text-end", m.finish_variance_days > 0 ? "text-bad" : "text-good")}>{t("{{n}} days", { n: signed(m.finish_variance_days) })}</span>}</Link></li>)}</ul> : <p className="px-4 py-6 text-soft">{t("No milestones in the schedule.")}</p>,
    site: () => d!.site?.length ? <ul className="divide-y">{d!.site.map((r: Rec) => <li key={r.id}><Link to={`r/daily_reports/${r.id}`} className="flex flex-wrap items-center gap-x-4 px-4 py-2.5 hover:bg-hover"><span className="w-28">{date(r.date)}</span><span className="num flex-1">{t("{{n}} labour hours", { n: number(r.labour_hours) })}</span>{r.weather && <span className="text-soft">{t(words(r.weather))}</span>}<Status value={r.status} /></Link></li>)}</ul> : <p className="px-4 py-6 text-soft">{t("No daily reports yet.")}</p>,
  };
  const has = (k: string) => k === "insights" || k === "approvals" || !d || (k === "open" ? d.tasks || Object.keys(d.open ?? {}).length : d[k] != null);
  return (
    <Page>
      <TitleBlock title={<bdi>{p.name}</bdi>} cells={[[t("Project"), <bdi key="c">{p.code}</bdi>], [t("Status"), <Status key="s" value={p.status} />], [t("Data date"), <span key="d" className="border-b-3 border-mark">{date(p.data_date)}</span>]]}
        actions={<Button onClick={() => setEditing(true)}><SlidersHorizontal />{t("Arrange")}</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">{d ? Object.entries(d.health).map(([k, v]) => <Health key={k} value={v as string} label={t(words(k))} />) : <Skeleton className="h-6 w-80" />}</div>
      <div className="gap-4 lg:columns-2">
        {order.filter((k) => !layout.hidden.includes(k) && has(k)).map((k) => (
          <Panel key={k} className="mb-4 break-inside-avoid" title={t(NAMES[k]!)} action={k === "insights" ? <Link className="text-blue-2 hover:underline" to="insights">{t("All insights")}{d ? ` (${number(d.insight_count)})` : ""}</Link> : undefined}>{d ? content[k]!() : <Loading rows={4} />}</Panel>
        ))}
      </div>
      <Dialog open={editing} onClose={() => setEditing(false)} title={t("Arrange this page")} description={t("The arrangement is saved to your account and used for every project.")}>
        <ul className="divide-y">{order.map((k, i) => {
          const move = (n: number) => { const o = [...order]; [o[i], o[i + n]] = [o[i + n]!, o[i]!]; void saveLayout({ ...layout, order: o }); };
          return <li key={k} className="flex items-center gap-2 py-1.5"><label className="flex flex-1 items-center gap-3"><input type="checkbox" className="size-5 accent-blue" checked={!layout.hidden.includes(k)} onChange={(e) => void saveLayout({ order, hidden: e.target.checked ? layout.hidden.filter((h) => h !== k) : [...layout.hidden, k] })} />{t(NAMES[k]!)}</label>
            <IconButton label={t("Move up")} disabled={!i} onClick={() => move(-1)}><ArrowUp /></IconButton><IconButton label={t("Move down")} disabled={i === order.length - 1} onClick={() => move(1)}><ArrowDown /></IconButton></li>;
        })}</ul>
      </Dialog>
    </Page>
  );
}

export function Analytics() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const over = useOverview();
  const cost = useQuery<Rec>({ queryKey: ["cost-report", w.projectId], queryFn: () => get(`${w.path}/cost-report`), enabled: w.can("cost.read") });
  const plan = useQuery<Rec>({ queryKey: ["schedule", w.projectId], queryFn: () => get(`${w.path}/schedule`), enabled: w.can("planning.read") });
  const asMoney = (v: any, axis?: boolean) => (axis ? money(v, null, true) : money(v, w.project!.currency));
  const asDays = (v: any) => (v === null ? "–" : number(v));
  const rows: Rec[] = (cost.data?.rows ?? []).filter((r: Rec) => Number(r.revised) || Number(r.committed) || Number(r.actual));
  const moved: Rec[] = (plan.data?.activities ?? []).filter((a: Rec) => a.finish_variance_days).slice(0, 25);
  const reports: Rec[] = [...(over.data?.site ?? [])].reverse();
  return (
    <Page>
      <TitleBlock title={t("Analytics")} />
      <Suspense fallback={<Loading />}>
        <div className="grid items-start gap-4 xl:grid-cols-2">
          {rows.length > 0 && <Bars horizontal title={t("Budget, commitment and actual cost by package")} labels={rows.map((r) => r.name ?? t("Not allocated"))} format={asMoney} series={[{ name: t("Revised budget"), values: rows.map((r) => r.revised) }, { name: t("Committed"), values: rows.map((r) => r.committed) }, { name: t("Actual"), values: rows.map((r) => r.actual) }]} note={t("Commitment and actual cost are different stages of the same money. They are compared here, never added together.")} />}
          {moved.length > 0 && <Bars horizontal title={t("Movement against the baseline, in working days")} labels={moved.map((a) => `${a.code} ${a.name}`)} format={asDays} series={[{ name: t("Working days"), values: moved.map((a) => a.finish_variance_days) }]} note={t("Positive values finish later than the baseline.")} />}
          {reports.length > 0 && <Bars title={t("Labour hours in the latest site reports")} labels={reports.map((r) => dayMonth(r.date))} format={asDays} series={[{ name: t("Labour hours"), values: reports.map((r) => r.labour_hours) }]} />}
        </div>
      </Suspense>
      {(over.isLoading || cost.isLoading || plan.isLoading) ? <Loading /> : !rows.length && !moved.length && !reports.length && <div className="sheet"><Empty title={t("Nothing to chart yet")}>{t("Charts appear when the project has a budget, a baseline or site reports.")}</Empty></div>}
    </Page>
  );
}
