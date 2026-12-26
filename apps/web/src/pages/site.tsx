import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Camera, ClipboardList, HardHat, PackageCheck, RefreshCw, TrendingUp, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { RecordForm } from "@/components/form";
import { Button, Dialog, Empty, Loading, Notice, Panel, Status, TitleBlock, Scroll } from "@/components/ui";
import { get, type Page as List, type Rec } from "@/lib/api";
import { date, dateTime, fileSize, number, percent, today } from "@/lib/format";
import { words } from "@/lib/i18n";
import { applyMine, discard, discardFile, retryFile, type QueuedOp, synchronise, useQueue } from "@/lib/offline";
import { useWorkspace } from "@/lib/session";
import { Page } from "./shell";

const QUICK = [["daily_reports", "Daily report", ClipboardList], ["progress_reports", "Report progress", TrendingUp], ["goods_receipts", "Receive goods", PackageCheck], ["site_observations", "Note something", Camera], ["incidents", "Report an incident", AlertTriangle], ["defects", "Record a defect", HardHat]] as const;

/** The start page on site: big targets, today's work, and everything on it usable without a connection. */
export function Site() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const queue = useQueue();
  const [adding, setAdding] = useState<string | null>(null);
  const day = today();
  const list = (resource: string, params: string) => ({ queryKey: ["offline-list", w.orgId, w.projectId, resource, "site", params], queryFn: () => get<List>(`${w.path}/${resource}?${params}`) });
  const active = useQuery(list("activities", `early_start__lte=${day}&actual_finish=null&sort=early_finish&page_size=30`));
  const reports = useQuery(list("daily_reports", "sort=-report_date&page_size=5"));
  // Loaded so that the forms have their lists when the connection drops.
  useQuery({ queryKey: ["options", w.orgId, w.projectId, "activities", "", {}], queryFn: async () => (await get<List>(`${w.path}/activities?page_size=200`)).items.map((a) => ({ value: a.id, label: `${a.code} · ${a.name}` })) });
  const reported = reports.data?.items.some((r) => r.report_date === day);
  const res = adding ? w.meta.resources[adding]! : null;
  return (
    <Page className="max-w-5xl">
      <TitleBlock title={t("Site today")} cells={[[t("Date"), date(day, "long")]]} />
      {!queue.online && <Notice tone="warn" className="mb-4">{t("You are offline. New reports, photos and progress are kept on this device and sent later.")}</Notice>}
      {reports.data && !reported && <Notice className="mb-4">{t("There is no daily report for today yet.")}</Notice>}
      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3">{QUICK.filter(([r]) => w.meta.resources[r] && w.can(w.meta.resources[r]!.write)).map(([r, label, Icon]) => <button key={r} type="button" onClick={() => setAdding(r)} className="sheet flex min-h-20 flex-col items-start justify-between gap-2 p-3.5 text-start hover:border-blue-2 active:bg-tint"><Icon className="size-6 text-blue" aria-hidden /><span className="font-medium">{t(label)}</span></button>)}</div>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Panel title={t("Work due or in progress")}>{!active.data ? active.error ? <p className="p-4 text-soft">{t("This list was not opened on this device before going offline.")}</p> : <Loading rows={4} /> : !active.data.items.length ? <p className="p-4 text-soft">{t("No activity is planned for today.")}</p> : <ul className="divide-y">{active.data.items.map((a: Rec) => <li key={a.id}><Link to={`${w.url}/r/activities/${a.id}`} className="flex min-h-12 items-center gap-3 px-4 py-2 hover:bg-hover"><span className="min-w-0 flex-1"><bdi className="block truncate font-medium">{a.name}</bdi><span className="text-[13px] text-soft">{t("until {{date}}", { date: date(a.early_finish) })}{a.early_finish < day && <span className="ms-2 text-bad">{t("Overdue")}</span>}</span></span><span className="num">{percent(a.percent_complete)}</span></Link></li>)}</ul>}</Panel>
        <Panel title={t("Recent daily reports")} action={<Link className="text-blue-2 hover:underline" to={`${w.url}/r/daily_reports`}>{t("All")}</Link>}>{!reports.data ? reports.error ? <p className="p-4 text-soft">{t("This list was not opened on this device before going offline.")}</p> : <Loading rows={4} /> : !reports.data.items.length ? <p className="p-4 text-soft">{t("No daily reports yet.")}</p> : <ul className="divide-y">{reports.data.items.map((r) => <li key={r.id}><Link to={`${w.url}/r/daily_reports/${r.id}`} className="flex min-h-12 items-center gap-3 px-4 py-2 hover:bg-hover"><span className="w-28 shrink-0">{date(r.report_date)}</span><bdi className="min-w-0 flex-1 truncate text-soft">{r.summary}</bdi><Status value={r.status} /></Link></li>)}</ul>}</Panel>
      </div>
      <Dialog wide open={!!res} onClose={() => setAdding(null)} title={res ? t("New: {{name}}", { name: t(res.label) }) : ""}>{res && <RecordForm key={res.name} resource={res} onCancel={() => setAdding(null)} onDone={() => setAdding(null)} />}</Dialog>
    </Page>
  );
}

export function Sync() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQueue();
  const problems = q.ops.filter((o) => o.state !== "pending"), pending = q.ops.filter((o) => o.state === "pending");
  return (
    <Page className="max-w-4xl">
      <TitleBlock title={t("Sync centre")} cells={[[t("Connection"), q.online ? t("Online") : t("Offline")], [t("Last sync"), q.lastSync ? dateTime(q.lastSync) : "–"]]} actions={<Button kind="primary" busy={q.syncing} onClick={() => void synchronise()}><RefreshCw />{t("Sync now")}</Button>} />
      {problems.length > 0 && <Panel title={t("Needs your decision")} className="mb-4"><ul className="divide-y">{problems.map((o) => <Decision key={o.operation_id} op={o} />)}</ul></Panel>}
      {!(problems.length && !pending.length && !q.files.length) && <Panel title={t("Waiting to be sent")}>
        {!q.ready ? <Loading rows={2} /> : !pending.length && !q.files.length ? <Empty title={t("Everything is on the server")}>{t("Changes made without a connection appear here until the server confirms them.")}</Empty> : <ul className="divide-y">
          {pending.map((o) => <li key={o.operation_id} className="px-4 py-3"><p className="font-medium"><bdi>{o.label}</bdi></p><p className="text-[13px] text-soft">{t(w.meta.resources[o.resource]?.label ?? words(o.resource))}, {t({ create: "New record", update: "Change", transition: "Status change" }[o.action])}, {dateTime(o.queued_at)}{o.org_id !== w.orgId || o.project_id !== w.projectId ? `, ${t("Another project")}` : ""}</p></li>)}
          {q.files.map((f) => <li key={f.id} className="flex items-center justify-between gap-3 px-4 py-3"><span><bdi className="font-medium">{f.name}</bdi><span className="block text-[13px] text-soft">{fileSize(f.blob.size)}, {dateTime(f.queued_at)}</span>{f.error && <span className="block text-bad">{t(f.error)}</span>}</span>{f.state === "rejected" && <span className="flex gap-2"><Button size="sm" onClick={() => void retryFile(f)}>{t("Try again")}</Button><Button size="sm" kind="danger" onClick={() => void discardFile(f.id)}><Trash2 />{t("Remove")}</Button></span>}</li>)}
        </ul>}
      </Panel>}
      <p className="mt-3 text-[13px] text-soft">{t("Unsent work is stored in this browser only and is not encrypted. Do not clear browser data before it is sent, and sign out on shared devices.")}</p>
    </Page>
  );
}
function Decision({ op }: { op: QueuedOp }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const fields = w.meta.resources[op.resource]?.fields ?? [];
  const show = (v: any) => (v === null || v === undefined || v === "" ? "–" : typeof v === "object" ? t("{{n}} rows", { n: number(Array.isArray(v) ? v.length : Object.keys(v).length) }) : /^\d{4}-\d\d-\d\d$/.test(String(v)) ? date(v) : String(v));
  const conflict = op.state === "conflict";
  return (
    <li className="px-4 py-4">
      <p className="font-medium"><bdi>{op.label}</bdi></p>
      <p className={conflict ? "text-warn" : "text-bad"}>{conflict ? t("Someone changed this record while you were offline.") : t("The server did not accept this change: {{reason}}", { reason: t(op.error ?? "") })}</p>
      {conflict && op.server && Object.keys(op.payload).length > 0 && <Scroll className="mt-3"><table className="w-full"><thead><tr className="border-b border-ink"><th className="cap py-1.5 text-start">{t("Field")}</th><th className="cap px-3 text-start">{t("On the server")}</th><th className="cap text-start">{t("Your change")}</th></tr></thead><tbody>{Object.entries(op.payload).filter(([k]) => k !== "id").map(([k, v]) => <tr key={k} className="border-b"><td className="py-2">{t(words(fields.find((f) => f.name === k)?.name ?? k))}</td><td className="px-3"><bdi>{show(op.server![k])}</bdi></td><td className="font-medium"><bdi>{show(v)}</bdi></td></tr>)}</tbody></table></Scroll>}
      <div className="mt-3 flex flex-wrap gap-2">
        {conflict ? <><Button size="sm" onClick={() => void discard(op)}>{t("Keep the server version")}</Button><Button size="sm" kind="primary" onClick={() => void applyMine(op)}>{t("Apply my change")}</Button></>
          : <><Button size="sm" onClick={() => void applyMine(op)}>{t("Try again")}</Button><Button size="sm" kind="danger" onClick={() => void discard(op)}>{t("Discard my change")}</Button></>}
      </div>
    </li>
  );
}
