import { useQuery } from "@tanstack/react-query";
import { Download, FileInput, Link2, Plus, Save, TriangleAlert } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router";
import { RecordForm, useRefresh } from "@/components/form";
import { exportItems, Refusal, saveFile, saveTemplate } from "@/components/importing";
import { DateInput } from "@/components/inputs";
import { RecordView } from "@/components/record";
import { Button, cn, Dialog, Drawer, Empty, errorText, Failed, Field, Loading, Menu, Notice, Select, TitleBlock, toast } from "@/components/ui";
import { get, type Page as List, post, put, type Rec } from "@/lib/api";
import { addDays, date, dayMonth, daysBetween, number, percent, region, signed } from "@/lib/format";
import { useWorkspace } from "@/lib/session";
import { Page } from "./shell";

const ROW = 34, SCALE = { day: 26, week: 9, month: 3 };
type Zoom = keyof typeof SCALE;

/** First day of each month in the organization's own calendar, or of each week. */
function ticks(from: string, days: number, zoom: Zoom, locale: string) {
  const out: { at: number; label: string }[] = [];
  const part = new Intl.DateTimeFormat(`en-u-ca-${region.calendar}-nu-latn`, { day: "numeric", timeZone: "UTC" });
  const month = new Intl.DateTimeFormat(`${locale}-u-ca-${region.calendar}`, { month: "short", year: "numeric", timeZone: "UTC" });
  for (let i = 0; i < days; i++) {
    const d = addDays(from, i), at = new Date(`${d}T00:00:00Z`);
    if (zoom === "month" ? part.formatToParts(at).find((p) => p.type === "day")!.value === "1" : at.getUTCDay() === 1) out.push({ at: i, label: zoom === "month" ? month.format(at) : dayMonth(d) });
  }
  return out;
}

export default function Schedule() {
  const { t, i18n } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const { recordId } = useParams();
  const refresh = useRefresh();
  const q = useQuery<Rec>({ queryKey: ["schedule", w.projectId], queryFn: () => get(`${w.path}/schedule`) });
  const [zoom, setZoom] = useState<Zoom>("week");
  const [only, setOnly] = useState("all");
  const [dialog, setDialog] = useState<"activity" | "link" | "baseline" | "date" | null>(null);
  const [day, setDay] = useState("");
  const [problem, setProblem] = useState<unknown>(null);
  const [refused, setRefused] = useState<unknown>(null);
  const [trial, setTrial] = useState<Rec | null>(null), [sending, setSending] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ top: 0, height: 700 });
  const d = q.data;
  const rows: Rec[] = useMemo(() => (d?.activities ?? []).filter((a: Rec) => only === "all" || (only === "critical" ? a.is_critical : only === "late" ? (a.finish_variance_days ?? 0) > 0 : !a.is_done))
    .sort((a: Rec, b: Rec) => a.start.localeCompare(b.start) || a.finish.localeCompare(b.finish) || a.code.localeCompare(b.code)), [d, only]);
  const px = SCALE[zoom];
  const frame = useMemo(() => {
    if (!d?.activities.length) return null;
    const all = d.activities.flatMap((a: Rec) => [a.start, a.finish, a.baseline_start, a.baseline_finish]).concat(d.summary.data_date, d.summary.target_finish).filter(Boolean).sort();
    const from = addDays(all[0], -7), days = daysBetween(from, all.at(-1)) + 30;
    return { from, days, marks: ticks(from, days, zoom, i18n.language) };
  }, [d, zoom, i18n.language]);
  const place = useMemo(() => new Map(rows.map((r, i) => [r.id, i])), [rows]);
  const loaded = !!frame, dataDate = d?.summary.data_date;
  useLayoutEffect(() => {
    const el = scroll.current;
    if (!el || !frame) return;
    setView((v) => ({ ...v, height: el.clientHeight }));
    if (dataDate) el.scrollLeft = (i18n.dir() === "rtl" ? -1 : 1) * Math.max(0, daysBetween(frame.from, dataDate) * px - 220);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, zoom]);
  if (q.error && !d) return <Page><Failed error={q.error} retry={() => void q.refetch()} /></Page>;
  if (!d) return <Page><Loading rows={12} /></Page>;
  const s = d.summary, can = w.can("planning.write");
  const x = (iso: string) => daysBetween(frame!.from, iso) * px;
  const first = Math.max(0, Math.floor(view.top / ROW) - 8), last = Math.min(rows.length, Math.ceil((view.top + view.height) / ROW) + 8);
  const width = frame ? frame.days * px : 0;
  const saveDate = async () => {
    try { await put(`${w.path}/schedule/data-date`, { data_date: day || null }); await refresh(); setDialog(null); toast(t("Schedule recalculated")); } catch (e) { setProblem(e); }
  };
  // The first pass changes nothing: it shows what would be created and where the file cannot be followed exactly.
  const importFile = async (f: File, preview = true) => {
    const form = new FormData(); form.set("file", f); form.set("preview", String(preview));
    setSending(true);
    try {
      const r = await post(`${w.path}/schedule/import`, form);
      setRefused(null); setTrial(preview ? { file: f, ...r } : null);
      if (!preview) { await refresh(); toast(t("{{n}} activities imported", { n: number(r.imported) })); }
    } catch (e) { setTrial(null); setRefused(e); }
    setSending(false);
  };
  return (
    <Page>
      <TitleBlock title={t("Schedule")} cells={[[t("Data date"), <button key="d" type="button" disabled={!can} className="border-b-3 border-mark enabled:hover:text-blue-2" onClick={() => { setDay(s.data_date ?? ""); setProblem(null); setDialog("date"); }}>{s.data_date ? date(s.data_date) : t("Not set")}</button>],
        [t("Forecast finish"), date(s.forecast_finish)], [t("Target"), <span key="t">{date(s.target_finish)}{!!s.days_after_target && <span className={cn("num ms-1.5", s.days_after_target > 0 ? "text-bad" : "text-good")}>{signed(s.days_after_target)}</span>}</span>], [t("Critical"), `${number(s.critical_count)} / ${number(s.activity_count)}`]]}
        actions={<>{can && <><Button kind="primary" onClick={() => setDialog("activity")}><Plus />{t("Activity")}</Button><Button onClick={() => setDialog("link")}><Link2 />{t("Dependency")}</Button>{w.can("planning.approve") && <Button onClick={() => setDialog("baseline")}><Save />{t("Baseline")}</Button>}</>}<Menu trigger={<Button>{t("More")}</Button>} items={[
          ...(can ? [{ label: t("Import a schedule"), icon: <FileInput />, onSelect: () => file.current?.click() }, { label: t("Download the import template"), icon: <Download />, onSelect: () => saveTemplate("schedule-template.csv", "code,name,duration_days,milestone,predecessors,not_before,deadline,wbs_code") }, null] : []),
          ...exportItems(`${w.path}/schedule/export`, t, `${t("Export")}: `), { label: `${t("Export")}: Microsoft Project (XML)`, icon: <Download />, onSelect: () => void saveFile(`${w.path}/schedule/export/msproject`) },
        ]} /></>} />
      <input ref={file} type="file" hidden accept=".csv,.xlsx,.xml,.xer" aria-label={t("Import a schedule")} onChange={(x) => { const f = x.target.files?.[0]; x.target.value = ""; if (f) void importFile(f); }} />
      {refused !== null && <Refusal error={refused} />}
      {sending && !trial && <Notice className="mb-4">{t("Reading the file")}</Notice>}
      <Dialog open={!!trial} onClose={() => setTrial(null)} title={t("Import this schedule?")} footer={<><Button onClick={() => setTrial(null)}>{t("Cancel")}</Button><Button kind="primary" busy={sending} onClick={() => void importFile(trial!.file, false)}>{t("Import")}</Button></>}>
        {trial && <div className="space-y-4">
          <p><bdi className="font-medium">{trial.file.name}</bdi></p>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">{([["Activities", number(trial.imported)], ["Dependencies", number(trial.dependencies)], ["New WBS elements", number(trial.work_items)], ["Forecast finish", date(trial.finish)]] as const).map(([k, v]) => <div key={k}><dt className="cap">{t(k)}</dt><dd className="num text-lg">{v}</dd></div>)}</dl>
          {trial.warnings.length > 0 ? <Notice tone="warn"><p className="font-medium">{t("The result differs from the file in these points:")}</p><ul className="mt-1 list-disc space-y-0.5 ps-5">{trial.warnings.map((x: Rec) => <li key={x.code}>{t(x.message, { n: number(x.params.n) })}{x.examples.length > 0 && <>: <bdi>{x.examples.join(", ")}</bdi></>}</li>)}</ul></Notice> : <Notice tone="good">{t("Everything in the file can be taken over.")}</Notice>}
          <p className="text-soft">{t("Dates are calculated again with the calendar of this organization. Existing activities are not changed.")}</p>
        </div>}
      </Dialog>
      {d.warnings.length > 0 && (
        <details className="mb-3 rounded-[3px] bg-warn-bg px-3 py-2 text-warn"><summary className="cursor-pointer"><TriangleAlert className="me-1.5 inline size-4" aria-hidden />{t("Points to check in the logic: {{n}}", { n: number(d.warnings.length) })}</summary>
          <ul className="mt-2 list-disc space-y-0.5 ps-6">{d.warnings.slice(0, 30).map((x: Rec, i: number) => <li key={i}><bdi>{x.activity}</bdi>: {t(WARNINGS[x.code] ?? x.code)}</li>)}</ul></details>
      )}
      <div className="sheet">
        <div className="flex flex-wrap items-center gap-2 border-b p-3">
          <Select aria-label={t("Show")} className="w-48" value={only} onChange={(e) => setOnly(e.target.value)} options={[{ value: "all", label: t("All activities") }, { value: "open", label: t("Not finished") }, { value: "critical", label: t("Critical path") }, { value: "late", label: t("Later than baseline") }]} />
          <div role="group" aria-label={t("Zoom")} className="flex">{(["day", "week", "month"] as Zoom[]).map((z) => <Button key={z} aria-pressed={zoom === z} onClick={() => setZoom(z)} className={cn("rounded-none first:rounded-s-[3px] last:rounded-e-[3px] -ms-px", zoom === z && "z-1 border-blue bg-tint")}>{t({ day: "Days", week: "Weeks", month: "Months" }[z])}</Button>)}</div>
          <ul className="ms-auto flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-soft" aria-label={t("Legend")}>
            <li><span className="me-1.5 inline-block h-2.5 w-5 bg-blue-2" aria-hidden />{t("Activity")}</li><li><span className="me-1.5 inline-block h-2.5 w-5 border-2 border-bad bg-bad-bg" aria-hidden />{t("Critical")}</li>
            <li><span className="me-1.5 inline-block h-1 w-5 bg-rule align-middle" aria-hidden />{t("Baseline")}</li><li><span className="me-1.5 inline-block h-3 w-1 bg-mark ring-1 ring-ink align-middle" aria-hidden />{t("Data date")}</li>
          </ul>
        </div>
        {!frame ? <Empty title={t("No activities yet")} action={can && <Button kind="primary" onClick={() => setDialog("activity")}><Plus />{t("Add the first activity")}</Button>}>{t("Give each activity a duration, then link them. Dates, float and the critical path are calculated for you.")}</Empty> : (
          <div ref={scroll} className="relative max-h-[calc(100dvh-16rem)] min-h-80 overflow-auto" onScroll={(e) => { const el = e.currentTarget; if (Math.abs(el.scrollTop - view.top) > ROW * 3 || el.clientHeight !== view.height) setView({ top: el.scrollTop, height: el.clientHeight }); }}>
            <div className="relative" style={{ width: `calc(${width}px + var(--names))`, ["--names" as any]: "min(22rem, 46vw)" }} role="table" aria-label={t("Schedule")} aria-rowcount={rows.length + 1}>
              <div className="sticky top-0 z-10 flex h-9 border-b border-ink bg-sheet" role="row">
                <div className="sticky start-0 z-10 flex w-(--names) shrink-0 items-center border-e border-rule bg-sheet px-3" role="columnheader"><span className="cap flex-1">{t("Activity")}</span><span className="cap max-sm:hidden" title={t("Total float in working days")}>{t("Float")}</span></div>
                <div className="relative flex-1" role="columnheader" aria-label={t("Dates")}>{frame.marks.map((m) => <span key={m.at} className="cap absolute top-2 border-s border-rule ps-1 whitespace-nowrap" style={{ insetInlineStart: m.at * px }}>{m.label}</span>)}</div>
              </div>
              <div className="relative" style={{ height: rows.length * ROW }}>
                <div aria-hidden className="absolute inset-y-0 end-0" style={{ width }}>
                  {frame.marks.map((m) => <i key={m.at} className="absolute inset-y-0 w-px bg-line/70" style={{ insetInlineStart: m.at * px }} />)}
                  {s.target_finish && <i className="absolute inset-y-0 border-s border-dashed border-soft" style={{ insetInlineStart: x(s.target_finish) + px }} />}
                  <svg className="absolute inset-0 overflow-visible rtl:-scale-x-100" width={width} height={rows.length * ROW} fill="none">
                    {d.dependencies.map((l: Rec) => {
                      const a = place.get(l.predecessor_id), b = place.get(l.successor_id);
                      if (a === undefined || b === undefined || Math.max(a, b) < first || Math.min(a, b) > last) return null;
                      const p = rows[a]!, n = rows[b]!, x1 = x(l.kind[0] === "F" ? p.finish : p.start) + (l.kind[0] === "F" ? px : 0), x2 = x(l.kind[1] === "S" ? n.start : n.finish) + (l.kind[1] === "S" ? 0 : px);
                      const y1 = a * ROW + ROW / 2, y2 = b * ROW + ROW / 2, back = x2 < x1 + 10, turn = x1 + 6, hot = p.is_critical && n.is_critical, stroke = hot ? "#a8231c" : "#8b908f", dir = y2 > y1 ? -1 : 1;
                      return <g key={l.id} stroke={stroke}><path d={back ? `M${x1} ${y1}H${turn}V${y2 + dir * (ROW / 2)}H${x2 - 8}V${y2}H${x2 - 2}` : `M${x1} ${y1}H${turn}V${y2}H${x2 - 2}`} /><path d={`M${x2 - 6} ${y2 - 3.5}L${x2 - 1} ${y2}L${x2 - 6} ${y2 + 3.5}Z`} fill={stroke} stroke="none" /></g>;
                    })}
                  </svg>
                  {s.data_date && <i className="absolute inset-y-0 z-1 w-1 bg-mark ring-1 ring-ink/50" style={{ insetInlineStart: x(s.data_date) }} />}
                </div>
                {rows.slice(first, last).map((a, i) => {
                  const start = x(a.start), len = Math.max(px, (daysBetween(a.start, a.finish) + 1) * px), text = `${date(a.start)} ${t("to")} ${date(a.finish)}`;
                  return (
                    <div key={a.id} role="row" aria-rowindex={first + i + 2} className="absolute inset-x-0 flex border-b border-line/60" style={{ top: (first + i) * ROW, height: ROW }}>
                      <div role="cell" className="sticky start-0 z-5 w-(--names) shrink-0 border-e border-rule bg-sheet"><button type="button" onClick={() => void go(`${w.url}/schedule/${a.id}`)} className="flex h-full w-full items-center gap-2 px-3 text-start hover:bg-hover focus-visible:outline-offset-[-2px]"><bdi className="w-12 shrink-0 text-[13px] text-soft max-sm:hidden">{a.code}</bdi><bdi className={cn("min-w-0 flex-1 truncate", a.is_done && "text-soft")}>{a.name}</bdi><span className={cn("num text-[13px] max-sm:hidden", a.is_critical ? "font-medium text-bad" : "text-soft")}>{a.is_done ? "" : number(a.total_float)}</span></button></div>
                      <div role="cell" className="relative flex-1"><span className="sr-only">{text}, {percent(a.percent_complete)}{a.is_critical && `, ${t("Critical")}`}</span>
                        {a.baseline_start && <i aria-hidden className="absolute bottom-1 h-1 bg-rule" style={{ insetInlineStart: x(a.baseline_start), width: Math.max(px, (daysBetween(a.baseline_start, a.baseline_finish) + 1) * px) }} />}
                        {a.is_milestone ? <span aria-hidden title={`${a.name}: ${date(a.finish)}`} className={cn("absolute top-2.5 z-2 size-3.5 rotate-45 ltr:-translate-x-1/2 rtl:translate-x-1/2", a.is_critical ? "bg-bad" : "bg-ink")} style={{ insetInlineStart: start }} />
                          : <span aria-hidden title={`${a.code} ${a.name}\n${text}\n${percent(a.percent_complete)}`} className={cn("absolute top-2 z-2 h-3.5 overflow-hidden rounded-[1px] border-2", a.is_done ? "border-rule bg-rule" : a.is_critical ? "border-bad bg-bad-bg" : "border-blue-2 bg-tint")} style={{ insetInlineStart: start, width: len }}><i className={cn("absolute inset-y-0 start-0", a.is_done ? "bg-rule" : a.is_critical ? "bg-bad" : "bg-blue-2")} style={{ width: `${a.percent_complete}%` }} /></span>}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>
      <Dialog wide open={dialog === "activity" || dialog === "link" || dialog === "baseline"} onClose={() => setDialog(null)} title={dialog === "link" ? t("New dependency") : dialog === "baseline" ? t("Save a baseline") : t("New activity")} description={dialog === "baseline" ? t("A baseline is a fixed copy of today's dates. Later changes are measured against it.") : undefined}>
        {dialog && dialog !== "date" && <RecordForm resource={w.meta.resources[{ activity: "activities", link: "activity_dependencies", baseline: "schedule_baselines" }[dialog]]!} onCancel={() => setDialog(null)} onDone={() => setDialog(null)} />}
      </Dialog>
      <Dialog open={dialog === "date"} onClose={() => setDialog(null)} title={t("Data date")} description={t("Progress is counted up to this day. Unfinished work is planned from here on.")} footer={<><Button onClick={() => setDialog(null)}>{t("Cancel")}</Button><Button kind="primary" onClick={() => void saveDate()}>{t("Recalculate")}</Button></>}>
        <Field label={t("Data date")}>{(p) => <DateInput {...p} value={day} onChange={setDay} />}</Field>{problem !== null && <Notice tone="bad" className="mt-3">{errorText(problem, t)}</Notice>}
      </Dialog>
      <Drawer open={!!recordId} title={t("Activity")} onClose={() => void go(`${w.url}/schedule`)}>{recordId && <RecordView resource={w.meta.resources.activities!} id={recordId} onClose={() => void go(`${w.url}/schedule`)} page={<Links id={recordId} data={d} />} />}</Drawer>
    </Page>
  );
}
const WARNINGS: Record<string, string> = {
  no_successor: "Nothing follows this activity", no_predecessor: "Nothing comes before this activity", out_of_sequence: "Work started before its predecessor allowed it",
  deadline_missed: "The calculated finish is after the deadline", no_data_date: "Progress is recorded but no data date is set",
};
function Links({ id, data }: { id: string; data: Rec }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const name = (x: string) => { const a = data.activities.find((r: Rec) => r.id === x); return a ? `${a.code} · ${a.name}` : ""; };
  const row = data.activities.find((r: Rec) => r.id === id);
  const list = (own: string, other: string) => data.dependencies.filter((l: Rec) => l[own] === id).map((l: Rec) => (
    <li key={l.id}><button type="button" className="text-start text-blue-2 hover:underline" onClick={() => void go(`${w.url}/r/activity_dependencies/${l.id}`)}><bdi>{name(l[other])}</bdi></button> <span className="text-soft">{l.kind}{l.lag_days ? ` ${signed(l.lag_days)}` : ""}</span></li>
  ));
  const before = list("successor_id", "predecessor_id"), after = list("predecessor_id", "successor_id");
  return (
    <div className="grid gap-4 border-b bg-ground px-5 py-4 sm:grid-cols-2">
      <div><h3 className="cap mb-1">{t("Waits for")}</h3>{before.length ? <ul>{before}</ul> : <p className="text-soft">{t("Nothing")}</p>}</div>
      <div><h3 className="cap mb-1">{t("Followed by")}</h3>{after.length ? <ul>{after}</ul> : <p className="text-soft">{t("Nothing")}</p>}</div>
      {row?.driver_id && <p className="sm:col-span-2">{t("The start date is set by {{name}}.", { name: name(row.driver_id) })}</p>}
    </div>
  );
}

/** Work breakdown as an indented outline. */
export function Wbs() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const { recordId } = useParams();
  const [adding, setAdding] = useState<string | null>(null);
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const res = w.meta.resources.work_items!;
  const q = useQuery<Rec[]>({
    queryKey: ["list", w.orgId, w.projectId, "work_items", "tree"],
    queryFn: async () => { const out: Rec[] = []; for (let page = 1; ; page++) { const r = await get<List>(`${w.path}/work_items?sort=code&page_size=200&page=${page}`); out.push(...r.items); if (out.length >= r.total) return out; } },
  });
  const acts = useQuery<Rec>({ queryKey: ["schedule", w.projectId], queryFn: () => get(`${w.path}/schedule`) });
  const natural = (a: Rec, b: Rec) => a.code.localeCompare(b.code, undefined, { numeric: true });
  const kids = (id: string | null) => (q.data ?? []).filter((r) => (r.parent_id ?? null) === id).sort(natural);
  const under = (id: string): string[] => [id, ...kids(id).flatMap((k) => under(k.id))];
  const progress = (id: string) => {
    const ids = new Set(under(id)), a = (acts.data?.activities ?? []).filter((x: Rec) => ids.has(x.work_item_id)), total = a.reduce((n: number, x: Rec) => n + x.duration_days, 0);
    return total ? a.reduce((n: number, x: Rec) => n + x.duration_days * Number(x.percent_complete), 0) / total : null;
  };
  const render = (r: Rec, depth: number): React.ReactNode => {
    const c = kids(r.id), p = progress(r.id), shut = closed.has(r.id);
    return [
      <li key={r.id} className="flex items-center gap-3 border-b py-1.5 pe-3 hover:bg-hover" style={{ paddingInlineStart: 12 + depth * 24 }}>
        {c.length ? <button type="button" aria-expanded={!shut} aria-label={shut ? t("Expand") : t("Collapse")} className="grid size-7 place-items-center" onClick={() => { const n = new Set(closed); if (shut) n.delete(r.id); else n.add(r.id); setClosed(n); }}><span aria-hidden>{shut ? "+" : "−"}</span></button> : <span className="size-7" />}
        <bdi className="w-16 shrink-0 text-soft">{r.code}</bdi>
        <button type="button" className={cn("min-w-0 flex-1 truncate text-start hover:underline", depth === 0 && "font-medium")} onClick={() => void go(`${w.url}/wbs/${r.id}`)}><bdi>{r.name}</bdi></button>
        {p !== null && <span className="flex w-36 items-center gap-2 max-sm:w-12"><span aria-hidden className="h-1.5 flex-1 bg-line max-sm:hidden"><i className="block h-full bg-blue" style={{ width: `${p}%` }} /></span><span className="num text-[13px]">{percent(p)}</span></span>}
        {w.can("planning.write") && <Button kind="quiet" size="sm" aria-label={t("Add below {{name}}", { name: r.name })} onClick={() => setAdding(r.id)}><Plus /></Button>}
      </li>,
      !shut && c.map((k) => render(k, depth + 1)),
    ];
  };
  return (
    <Page>
      <TitleBlock title={t("Work breakdown")} cells={[[t("Elements"), number(q.data?.length ?? null)]]} actions={w.can("planning.write") && <Button kind="primary" onClick={() => setAdding("")}><Plus />{t("New: {{name}}", { name: t(res.label) })}</Button>} />
      <div className="sheet">{q.error ? <Failed error={q.error} /> : !q.data ? <Loading /> : q.data.length ? <ul>{kids(null).map((r) => render(r, 0))}</ul> : <Empty title={t("No work breakdown yet")}>{t("Break the work into elements and packages. Costs, activities and documents can all point to them.")}</Empty>}</div>
      <p className="mt-2 text-[13px] text-soft">{t("Progress is the duration-weighted average of the activities under each element.")}</p>
      <Dialog wide open={adding !== null} onClose={() => setAdding(null)} title={t("New: {{name}}", { name: t(res.label) })}>{adding !== null && <RecordForm resource={res} preset={adding ? { parent_id: adding } : {}} onCancel={() => setAdding(null)} onDone={() => setAdding(null)} />}</Dialog>
      <Drawer open={!!recordId} title={t(res.label)} onClose={() => void go(`${w.url}/wbs`)}>{recordId && <RecordView resource={res} id={recordId} onClose={() => void go(`${w.url}/wbs`)} />}</Drawer>
    </Page>
  );
}
