import { useQuery } from "@tanstack/react-query";
import { CheckCheck, Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";
import { useSentence } from "@/components/insight";
import { HistoryList } from "@/components/record";
import { Button, cn, Empty, errorText, Failed, Loading, Panel, Select, Status, TitleBlock, toast } from "@/components/ui";
import { get, query, type Rec } from "@/lib/api";
import { date, dateTime, money, number, percent, signed, today } from "@/lib/format";
import { words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { useWorkspace } from "@/lib/session";
import { Health } from "./overview";
import { markRead, Page } from "./shell";

const RANK: Record<string, number> = { red: 3, amber: 2, green: 1 };
export function Portfolio() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const say = useSentence();
  const [status, setStatus] = useState(""), [page, setPage] = useState(1), [sort, setSort] = useState("attention");
  const q = useQuery<Rec>({ queryKey: ["portfolio", w.orgId, status, page], queryFn: () => get(`${w.orgPath}/portfolio${query({ status, page, page_size: 50 })}`), placeholderData: (o) => o });
  const weight = (p: Rec) => Object.values(p.health).reduce((n: number, h) => n + (RANK[h as string] ?? 0) ** 3, 0) + p.critical;
  const items: Rec[] = [...(q.data?.items ?? [])].sort((a, b) => sort === "attention" ? weight(b) - weight(a) : sort === "finish" ? String(a.forecast_finish ?? "9").localeCompare(String(b.forecast_finish ?? "9")) : a.name.localeCompare(b.name));
  const currencies = [...new Set(items.filter((p) => p.cost).map((p) => p.currency as string))];
  const add = w.can("project.create") && <Button kind="primary" onClick={() => void go(`${w.orgUrl}/r/projects?new=1`)}><Plus />{t("New project")}</Button>;
  return (
    <Page>
      <TitleBlock title={t("Portfolio")} cells={[[t("Projects"), number(q.data?.total ?? null)], [t("Late against target"), number(items.filter((p) => p.days_after_target > 0).length)]]} actions={add} />
      {currencies.length > 0 && <dl className="mb-4 grid border border-rule bg-sheet sm:grid-cols-2 xl:grid-cols-4">{currencies.map((c) => {
        const own = items.filter((p) => p.currency === c && p.cost), sum = (k: string) => own.reduce((n, p) => n + Number(p.cost[k]), 0);
        return <div key={c} className="border-e border-b border-line px-4 py-3 last:border-e-0 sm:col-span-2"><dt className="cap">{t("{{currency}}, {{n}} projects on this page", { currency: c, n: number(own.length) })}</dt><dd className="mt-1 flex flex-wrap gap-x-6 gap-y-1">{["revised", "committed", "actual", "forecast"].map((k) => <span key={k}><span className="text-soft">{t(words(k))}</span> <bdi className="num font-medium">{money(sum(k), null, true)}</bdi></span>)}</dd></div>;
      })}</dl>}
      <div className="sheet">
        <div className="flex flex-wrap gap-2 border-b p-3"><Select aria-label={t("Status")} className="w-44" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} empty={t("Any status")} options={["planning", "active", "on_hold", "completed", "archived"].map((s) => ({ value: s, label: t(words(s)) }))} /><Select aria-label={t("Sort by")} className="w-52" value={sort} onChange={(e) => setSort(e.target.value)} options={[{ value: "attention", label: t("Most attention needed") }, { value: "finish", label: t("Earliest finish") }, { value: "name", label: t("Name") }]} /></div>
        {q.error && !q.data ? <Failed error={q.error} retry={() => void q.refetch()} /> : !q.data ? <Loading /> : !items.length ? <Empty title={status ? t("Nothing matches these filters") : t("No projects yet")} action={!status && add}>{!status && t("A project holds the schedule, budget, orders, site records and documents of one job.")}</Empty> : (
          <ul className="divide-y">{items.map((p) => (
            <li key={p.id} className="grid gap-x-6 gap-y-3 px-4 py-4 hover:bg-hover lg:grid-cols-[1.3fr_1fr_1fr]">
              <div className="min-w-0"><p className="cap"><bdi>{p.code}</bdi>{p.location && <>, <bdi>{p.location}</bdi></>}</p><h2 className="text-lg leading-6"><Link className="hover:underline" to={`${w.orgUrl}/p/${p.id}`}><bdi>{p.name}</bdi></Link></h2><p className="mt-1.5 flex items-center gap-2"><Status value={p.status} />{["high", "critical"].includes(p.priority) && <span className="text-[13px] text-warn">{t("Priority: {{value}}", { value: t(words(p.priority)) })}</span>}</p>{p.top_insight && <p className="mt-2 text-[13px]"><Link className="text-ink hover:underline" to={`${w.orgUrl}/p/${p.id}/insights`}>{say(p.top_insight.title, p.top_insight.params)}</Link></p>}</div>
              <div className="space-y-2"><div className="flex flex-wrap gap-1.5">{Object.entries(p.health).filter(([, v]) => v).map(([k, v]) => <Health key={k} value={v as string} label={t(words(k))} />)}</div>
                {p.percent_complete != null && <div className="flex items-center gap-3"><div aria-hidden className="h-2 flex-1 bg-line"><div className="h-full bg-blue" style={{ width: `${p.percent_complete}%` }} /></div><span className="num text-[13px]">{t("{{n}} complete", { n: percent(p.percent_complete) })}</span></div>}</div>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">{p.forecast_finish && <div><dt className="cap">{t("Forecast finish")}</dt><dd>{date(p.forecast_finish)}{!!p.days_after_target && <span className={cn("num ms-1.5", p.days_after_target > 0 ? "text-bad" : "text-good")}>{t("{{n}} days", { n: signed(p.days_after_target) })}</span>}</dd></div>}
                {p.cost && <><div><dt className="cap">{t("Forecast cost")}</dt><dd className="num">{money(p.cost.forecast, p.currency)}</dd></div><div><dt className="cap">{t("Variance")}</dt><dd className={cn("num", Number(p.cost.variance) < 0 && "text-bad")}>{money(p.cost.variance)}</dd></div></>}</dl>
            </li>
          ))}</ul>
        )}
        {(q.data?.total ?? 0) > 50 && <div className="flex justify-end gap-2 border-t p-3"><Button size="sm" disabled={page < 2} onClick={() => setPage(page - 1)}>{t("Previous")}</Button><Button size="sm" disabled={page * 50 >= q.data!.total} onClick={() => setPage(page + 1)}>{t("Next")}</Button></div>}
      </div>
    </Page>
  );
}

export function MyWork() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec[]>({ queryKey: ["my-work", w.orgId], queryFn: () => get(`${w.orgPath}/my-work`) });
  const day = today(), groups: [string, Rec[]][] = [["Overdue", (q.data ?? []).filter((r) => r.due && r.due < day)], ["Due today", (q.data ?? []).filter((r) => r.due === day)], ["Coming up", (q.data ?? []).filter((r) => r.due > day)], ["No date", (q.data ?? []).filter((r) => !r.due)]];
  return (
    <Page className="max-w-4xl"><TitleBlock title={t("My work")} cells={[[t("Open"), number(q.data?.length ?? null)]]} />
      {q.error ? <Failed error={q.error} retry={() => void q.refetch()} /> : !q.data ? <Loading /> : !q.data.length ? <div className="sheet"><Empty title={t("Nothing is assigned to you")}>{t("Tasks, RFIs, submittals, inspections, defects and actions assigned to you appear here.")}</Empty></div>
        : groups.filter(([, l]) => l.length).map(([name, l]) => <Panel key={name} title={<span className={name === "Overdue" ? "text-bad" : ""}>{t(name)} ({number(l.length)})</span>} className="mb-4"><ul className="divide-y">{l.map((r) => <li key={r.id}><Link to={recordUrl(w.orgUrl, r.project_id, r.type, r.id)} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-hover"><span className="min-w-0 flex-1 basis-60"><span className="cap block">{t(w.meta.resources[r.type]?.label ?? words(r.type))}, <bdi>{r.project}</bdi></span><bdi className="font-medium">{r.label}</bdi></span><span>{r.due ? date(r.due) : ""}</span><Status value={r.status} /></Link></li>)}</ul></Panel>)}
    </Page>
  );
}

const SAY: Record<string, string> = { approval_requested: "{{actor}} asks you to approve", assigned: "{{actor}} assigned this to you", rfi_answered: "{{actor}} answered your RFI", added_to_project: "{{actor}} added you to a project" };
export function Notifications() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const q = useQuery<Rec>({ queryKey: ["notifications", w.orgId], queryFn: () => get(`${w.orgPath}/notifications`) });
  const text = (n: Rec) => (n.kind.startsWith("decision.") ? t("{{actor}} changed the status to {{status}}", { actor: n.data.actor, status: t(words(n.kind.slice(9))) }) : t(SAY[n.kind] ?? words(n.kind), { actor: n.data.actor }));
  const open = (n: Rec) => { void markRead(w.orgPath, n.id); void go(n.entity_type === "document_revisions" && n.data.document_id ? recordUrl(w.orgUrl, n.project_id, "documents", n.data.document_id) : recordUrl(w.orgUrl, n.project_id, n.entity_type, n.entity_id, w.meta.resources[n.entity_type]?.scope)); };
  return (
    <Page className="max-w-4xl"><TitleBlock title={t("Notifications")} cells={[[t("Unread"), number(q.data?.unread ?? null)]]} actions={!!q.data?.unread && <Button onClick={() => void markRead(w.orgPath).catch((e) => toast(errorText(e, t), "bad"))}><CheckCheck />{t("Mark all as read")}</Button>} />
      <div className="sheet">{q.error ? <Failed error={q.error} /> : !q.data ? <Loading /> : !q.data.items.length ? <Empty title={t("No notifications")}>{t("You are told when something is assigned to you, needs your approval, or is decided.")}</Empty>
        : <ul className="divide-y">{q.data.items.map((n: Rec) => <li key={n.id}><button type="button" onClick={() => open(n)} className={cn("flex w-full items-start gap-3 border-s-4 px-4 py-3 text-start hover:bg-hover", n.read_at ? "border-transparent" : "border-mark")}><span className="min-w-0 flex-1"><span className={cn("block", !n.read_at && "font-medium")}>{text(n)}{!n.read_at && <span className="sr-only"> ({t("Unread")})</span>}</span><bdi className="text-soft">{n.data.document && `${n.data.document} `}{n.data.label}</bdi></span><span className="cap">{dateTime(n.created_at)}</span></button></li>)}</ul>}</div>
    </Page>
  );
}

export function SupplierPerformance() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec[]>({ queryKey: ["performance", w.orgId], queryFn: () => get(`${w.orgPath}/supplier-performance`) });
  return (
    <Page><TitleBlock title={t("Supplier performance")} />
      <p className="mb-3 text-soft">{t("Calculated from posted goods receipts in the projects you can open. On-time figures need a delivery linked to the receipt.")}</p>
      <div className="sheet overflow-x-auto">{q.error ? <Failed error={q.error} /> : !q.data ? <Loading /> : !q.data.length ? <Empty title={t("No receipts yet")}>{t("Figures appear once goods receipts are posted.")}</Empty> : <table className="w-full"><thead><tr className="border-b border-ink"><th scope="col" className="cap px-4 py-2.5 text-start">{t("Company")}</th>{["Receipts", "On time", "Average days late", "Accepted"].map((h) => <th key={h} scope="col" className="cap px-4 text-end">{t(h)}</th>)}</tr></thead>
        <tbody>{q.data.map((s) => <tr key={s.supplier_id} className="border-b"><td className="px-4 py-2.5"><Link className="text-blue-2 hover:underline" to={`${w.orgUrl}/r/suppliers/${s.supplier_id}`}><bdi>{s.name}</bdi></Link></td><td className="num px-4 text-end">{number(s.receipts)}</td><td className="num px-4 text-end">{percent(s.on_time_percent)}</td><td className="num px-4 text-end">{number(s.average_days_late, 1)}</td><td className="num px-4 text-end">{percent(s.accepted_percent, 1)}</td></tr>)}</tbody></table>}</div>
    </Page>
  );
}

export function Audit({ project }: { project?: boolean }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [page, setPage] = useState(1);
  const q = useQuery<Rec>({ queryKey: ["audit", w.orgId, w.projectId, page], queryFn: () => get(`${project ? `${w.path}/history` : `${w.orgPath}/audit`}?page=${page}`), placeholderData: (o) => o });
  return (
    <Page className="max-w-5xl"><TitleBlock title={project ? t("Activity history") : t("Audit centre")} />
      <p className="mb-3 text-soft">{t("Entries are written by the system with every change and cannot be edited or removed from the application.")}</p>
      <div className="sheet px-4">{q.error ? <Failed error={q.error} /> : !q.data ? <Loading /> : q.data.items.length ? <HistoryList items={q.data.items} /> : <Empty title={t("Nothing recorded here yet.")} />}</div>
      <div className="mt-3 flex justify-end gap-2"><Button size="sm" disabled={page < 2} onClick={() => setPage(page - 1)}>{t("Newer")}</Button><Button size="sm" disabled={!q.data?.has_more} onClick={() => setPage(page + 1)}>{t("Older")}</Button></div>
    </Page>
  );
}
