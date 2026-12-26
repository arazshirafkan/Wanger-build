import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, FileInput, GitCompare, Plus, Sheet, Wallet } from "lucide-react";
import { lazy, Suspense, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";
import { exportItems, Refusal, saveTemplate } from "@/components/importing";
import { RecordForm, useRefresh } from "@/components/form";
import { Actions, RecordView, useRecord } from "@/components/record";
import { Button, cn, Dialog, Drawer, Empty, errorText, Failed, Field, Loading, Menu, Notice, Panel, Select, Status, TitleBlock, toast, Scroll } from "@/components/ui";
import { get, type Page as List, post, query, type Rec } from "@/lib/api";
import { date, dateTime, money, number, percent, quantity } from "@/lib/format";
import { words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { useWorkspace } from "@/lib/session";
import { Page } from "./shell";

const Bars = lazy(() => import("@/components/charts"));
const COLS = ["original", "approved_changes", "revised", "committed", "received", "actual", "paid", "forecast", "variance"] as const;
/** Which ledger entries stand behind each figure. */
const LEDGER: Record<string, string> = { committed: "commitment", received: "receipt", actual: "actual", paid: "payment" };

export function CostReport() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const [drill, setDrill] = useState<{ line: string | null; name: string; kind: string } | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const q = useQuery<Rec>({ queryKey: ["cost-report", w.projectId], queryFn: () => get(`${w.path}/cost-report`) });
  if (q.error && !q.data) return <Page><Failed error={q.error} retry={() => void q.refetch()} /></Page>;
  if (!q.data) return <Page><Loading rows={10} /></Page>;
  const { rows, totals, budget, currency, method, as_of } = q.data;
  const cell = (r: Rec, c: string, total = false) => {
    const v = <span className={cn("num whitespace-nowrap", c === "variance" && Number(r[c]) < 0 && "font-medium text-bad")}>{money(r[c])}</span>;
    return LEDGER[c] && Number(r[c]) ? <button type="button" className="underline decoration-rule decoration-dotted underline-offset-4 hover:text-blue-2" aria-label={t("Entries behind {{name}}, {{column}}", { name: total ? t("Total") : r.name ?? t("Not allocated"), column: t(words(c)) })} onClick={() => setDrill({ line: total ? null : r.id ?? "none", name: total ? t("Total") : r.name ?? t("Not allocated"), kind: LEDGER[c]! })}>{v}</button> : v;
  };
  return (
    <Page>
      <TitleBlock title={t("Cost report")} cells={[[t("Currency"), currency], [t("Budget"), budget ? <Link key="b" className="text-blue-2 hover:underline" to={`${w.url}/r/budgets/${budget.id}`}>{t(words(budget.status))}</Link> : t("None")], [t("As of"), dateTime(as_of)]]}
        actions={<Menu trigger={<Button><Download />{t("Export")}</Button>} items={exportItems(`${w.path}/cost-report/export`, t)} />} />
      {!budget && <Notice tone="warn" className="mb-4">{t("There is no approved budget, so variances cannot be judged yet.")} <Link className="underline" to={`${w.url}/r/estimates`}>{t("Create one from an approved estimate")}</Link></Notice>}
      <Scroll className="sheet">
        {!rows.length ? <Empty title={t("No costs recorded yet")} action={<Button onClick={() => void go(`${w.url}/r/budgets`)}>{t("Open budgets")}</Button>}>{t("Budget lines, orders, receipts, invoices and payments all arrive here.")}</Empty> : (
          <table className="w-full"><thead><tr className="border-b border-ink"><th scope="col" className="cap sticky start-0 bg-sheet px-4 py-2.5 text-start">{t("Cost package")}</th>{COLS.map((c) => <th key={c} scope="col" className="cap px-3 text-end">{t(words(c))}</th>)}</tr></thead>
            <tbody>{rows.map((r: Rec) => <tr key={r.id ?? "none"} className="border-b hover:bg-hover"><th scope="row" className="sticky start-0 max-w-64 bg-sheet px-4 py-2.5 text-start font-normal">{r.id ? <button type="button" className="text-start hover:underline" onClick={() => setEditing(r.id)}><span className="me-2 text-soft"><bdi>{r.code}</bdi></span><bdi className="font-medium">{r.name}</bdi></button> : <span className="text-warn">{t("Not allocated to a budget line")}</span>}
              <span className="block text-[12px] text-soft">{t({ manual: "Forecast entered by hand", exposure: "Forecast from commitments", budget: "Forecast at budget" }[r.forecast_method as string] ?? r.forecast_method)}</span></th>{COLS.map((c) => <td key={c} className="px-3 text-end">{cell(r, c)}</td>)}</tr>)}</tbody>
            <tfoot><tr className="border-t border-ink bg-ground font-semibold"><th scope="row" className="sticky start-0 bg-ground px-4 py-3 text-start">{t("Total")}</th>{COLS.map((c) => <td key={c} className="px-3 text-end">{cell(totals, c, true)}</td>)}</tr></tfoot></table>
        )}
      </Scroll>
      {rows.length > 0 && <Panel title={t("How to read this report")} className="mt-4"><dl className="space-y-2 px-4 py-3">
        <div><dt className="font-medium">{t("Order, receipt, invoice and payment are stages, not separate costs")}</dt><dd className="text-soft">{t("An order is a commitment. A receipt shows value delivered. An approved invoice is actual cost. A payment settles it. The report never adds these together.")}</dd></div>
        {Object.entries(method as Record<string, string>).map(([k, v]) => <div key={k}><dt className="font-medium">{t({ manual: "Forecast entered by hand", exposure: "Forecast from commitments", budget: "Forecast at budget" }[k] ?? k)}</dt><dd className="text-soft">{t(v)}</dd></div>)}
      </dl></Panel>}
      <Dialog wide open={!!drill} onClose={() => setDrill(null)} title={drill ? `${t(words(drill.kind))}: ${drill.name}` : ""}>{drill && <Ledger {...drill} />}</Dialog>
      <Drawer open={!!editing} title={t("Budget line")} onClose={() => setEditing(null)}>{editing && <RecordView resource={w.meta.resources.budget_lines!} id={editing} onClose={() => setEditing(null)} />}</Drawer>
    </Page>
  );
}
function Ledger({ line, kind }: { line: string | null; kind: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [page, setPage] = useState(1);
  const q = useQuery<Rec>({ queryKey: ["ledger", w.projectId, line, kind, page], queryFn: () => get(`${w.path}/ledger${query({ budget_line_id: line, kind, page })}`) });
  if (!q.data) return q.error ? <Failed error={q.error} /> : <Loading rows={4} />;
  const project = w.project!.currency;
  return <>
    <p className="mb-3 text-soft">{t("Ledger entries cannot be edited. A correction appears as a second entry that reverses the first.")}</p>
    <Scroll><table className="w-full text-[13px]"><thead><tr className="border-b border-ink"><th className="cap py-1.5 text-start">{t("Date")}</th><th className="cap px-2 text-start">{t("Source")}</th><th className="cap px-2 text-end">{t("Amount")}</th><th className="cap px-2 text-end">{t("Rate")}</th><th className="cap text-end">{t("In {{currency}}", { currency: project })}</th></tr></thead>
      <tbody>{q.data.items.map((e: Rec) => <tr key={e.id} className="border-b align-top"><td className="py-2 whitespace-nowrap">{date(e.occurred_on)}</td><td className="px-2"><Link className="text-blue-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, e.source_type, e.source_id)}><bdi>{e.description}</bdi></Link>{e.reverses_id && <span className="ms-2 text-warn">{t("Reversal")}</span>}</td><td className="num px-2 text-end whitespace-nowrap">{money(e.amount, e.currency)}</td><td className="num px-2 text-end">{e.currency === project ? "–" : <span title={e.rate_source}>{number(e.exchange_rate, 6)}</span>}</td><td className="num text-end font-medium">{money(e.project_amount)}</td></tr>)}</tbody></table></Scroll>
    {q.data.total > 50 && <div className="mt-3 flex justify-end gap-2"><Button size="sm" disabled={page < 2} onClick={() => setPage(page - 1)}>{t("Previous")}</Button><Button size="sm" disabled={page * 50 >= q.data.total} onClick={() => setPage(page + 1)}>{t("Next")}</Button></div>}
  </>;
}

const FLOW = ["received", "due_in", "planned_in", "paid", "due_out", "planned_out"] as const;
/** Money in and out by month. Everything ahead of today is calculated from records, and the page says how. */
export function CashFlow() {
  const { t, i18n } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec>({ queryKey: ["cash-flow", w.projectId], queryFn: () => get(`${w.path}/cash-flow`) });
  if (q.error && !q.data) return <Page><Failed error={q.error} retry={() => void q.refetch()} /></Page>;
  if (!q.data) return <Page><Loading rows={10} /></Page>;
  const { months, totals, currency, position, lowest, retention_held: held, assumptions, currencies_without_rate: missing } = q.data;
  const label = (m: string) => new Intl.DateTimeFormat(`${i18n.language}-u-ca-gregory`, { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}T00:00:00Z`));
  const sum = (r: Rec, ...keys: string[]) => keys.reduce((n, k) => n + Number(r[k]), 0);
  const amount = (v: string, strong = false) => <span className={cn("num whitespace-nowrap", strong && Number(v) < 0 && "font-medium text-bad")}>{Number(v) ? money(v) : "–"}</span>;
  return (
    <Page>
      <TitleBlock title={t("Cash flow")} cells={[[t("Currency"), currency], [t("Received less paid"), <bdi key="p" className="num">{money(position)}</bdi>], [t("Lowest point"), lowest ? <span key="l"><bdi className={cn("num", Number(lowest.amount) < 0 && "text-bad")}>{money(lowest.amount)}</bdi> ({label(lowest.month)})</span> : t("None")]]}
        actions={<Menu trigger={<Button><Download />{t("Export")}</Button>} items={exportItems(`${w.path}/cash-flow/export`, t)} />} />
      {missing.length > 0 && <Notice tone="warn" className="mb-4">{t("Amounts in {{currencies}} are missing, because no exchange rate is recorded.", { currencies: missing.join(", ") })} {w.can("org.settings") && <Link className="underline" to={`${w.orgUrl}/r/exchange_rates`}>{t("Add a rate")}</Link>}</Notice>}
      {!months.length ? <div className="sheet"><Empty title={t("No money has moved yet")}>{t("Payments, approved invoices, issued orders and the approved budget appear here by month.")}</Empty></div> : <div className="space-y-4">
        <Suspense fallback={<Loading rows={6} />}><Bars title={t("Money in and out by month")} labels={months.map((r: Rec) => label(r.month))} format={(v, axis) => money(v, axis ? null : currency, axis)}
          series={[{ name: t("Money in"), values: months.map((r: Rec) => sum(r, "received", "due_in", "planned_in")) }, { name: t("Money out"), values: months.map((r: Rec) => sum(r, "paid", "due_out", "planned_out")) }]} /></Suspense>
        <Scroll className="sheet"><table className="w-full"><thead><tr className="border-b border-ink"><th scope="col" className="cap sticky start-0 bg-sheet px-4 py-2.5 text-start">{t("Month")}</th>{[...FLOW, "net", "cumulative"].map((c) => <th key={c} scope="col" className="cap px-3 text-end">{t(words(c))}</th>)}</tr></thead>
          <tbody>{months.map((r: Rec) => <tr key={r.month} className={cn("border-b hover:bg-hover", !r.is_future && "bg-ground/60")}><th scope="row" className="sticky start-0 bg-sheet px-4 py-2 text-start font-normal whitespace-nowrap">{label(r.month)}</th>{FLOW.map((c) => <td key={c} className="px-3 text-end">{amount(r[c])}</td>)}<td className="px-3 text-end">{amount(r.net, true)}</td><td className="px-3 text-end font-medium">{amount(r.cumulative, true)}</td></tr>)}</tbody>
          <tfoot><tr className="border-t border-ink bg-ground font-semibold"><th scope="row" className="sticky start-0 bg-ground px-4 py-3 text-start">{t("Total")}</th>{FLOW.map((c) => <td key={c} className="px-3 text-end">{amount(totals[c])}</td>)}<td colSpan={2} /></tr></tfoot></table></Scroll>
        <Panel title={t("How to read this page")}><div className="space-y-3 px-4 py-3">
          {(Number(held.payable) > 0 || Number(held.receivable) > 0) && <p>{t("Retention not yet released: {{payable}} held from others, {{receivable}} held from us.", { payable: money(held.payable, currency), receivable: money(held.receivable, currency) })}</p>}
          <ul className="list-disc space-y-1 ps-5 text-soft">{assumptions.map((a: string) => <li key={a}>{t(a)}</li>)}</ul></div></Panel>
      </div>}
    </Page>
  );
}

/** Bill of quantities editor for one estimate. */
export function Estimate() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const refresh = useRefresh();
  const { estimateId = "" } = useParams();
  const head = w.meta.resources.estimates!, lineRes = w.meta.resources.estimate_lines!;
  const est = useRecord(head, estimateId);
  const lines = useQuery<Rec[]>({
    queryKey: ["list", w.orgId, w.projectId, "estimate_lines", estimateId],
    queryFn: async () => { const out: Rec[] = []; for (let page = 1; ; page++) { const r = await get<List>(`${w.path}/estimate_lines${query({ estimate_id: estimateId, sort: "position", page_size: 200, page })}`); out.push(...r.items); if (out.length >= r.total) return out; } },
  });
  const others = useQuery<List>({ queryKey: ["list", w.orgId, w.projectId, "estimates", "all"], queryFn: () => get(`${w.path}/estimates?page_size=100&sort=-created_at`) });
  const [adding, setAdding] = useState(false), [open, setOpen] = useState<string | null>(null), [settings, setSettings] = useState(false), [other, setOther] = useState("");
  const [comparing, setComparing] = useState(false), [group, setGroup] = useState<string | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  const file = useRef<HTMLInputElement>(null);
  const run = useMutation({ mutationFn: (fn: () => Promise<unknown>) => fn(), onError: setProblem });
  if (est.error && !est.data) return <Page><Failed error={est.error} /></Page>;
  if (!est.data) return <Page><Loading rows={10} /></Page>;
  const e = est.data.record, draft = e.status === "draft" && w.can("estimating.write");
  const sections = [...new Set((lines.data ?? []).map((l) => l.section ?? ""))];
  const base = `${w.path}/estimates/${estimateId}`;
  const importFile = (f: File) => run.mutate(async () => {
    const form = new FormData(); form.set("file", f);
    const r = await post(`${base}/import`, form);
    setProblem(null); toast(t("{{n}} items imported", { n: r.imported })); await refresh();
  });
  const template = () => saveTemplate("boq-template.csv", "section,code,description,unit,quantity,waste_percent,material_rate,labour_rate,equipment_rate,other_rate");
  return (
    <Page>
      <TitleBlock title={<span><bdi className="text-soft">{e.number}</bdi> <bdi>{e.name}</bdi></span>} cells={[[t("Revision"), number(e.revision)], [t("Status"), <Status key="s" value={e.status} />], [t("Total"), <bdi key="t" className="num">{money(e.total, e.currency)}</bdi>]]}
        actions={<>
          {draft && <Button kind="primary" onClick={() => setAdding(true)}><Plus />{t("Item")}</Button>}
          <Actions resource={head} detail={est.data} />
          <Menu trigger={<Button>{t("More")}</Button>} items={[
            { label: t("Notes, percentages and files"), icon: <Sheet />, onSelect: () => setSettings(true) },
            ...(draft ? [{ label: t("Import items (CSV or Excel)"), icon: <FileInput />, onSelect: () => file.current?.click() }, { label: t("Download the import template"), icon: <Download />, onSelect: template }] : []),
            ...((others.data?.total ?? 0) > 1 ? [{ label: t("Compare with another estimate"), icon: <GitCompare />, onSelect: () => setComparing(true) }] : []),
            ...(!draft && w.can("estimating.write") ? [{ label: t("Create a new revision"), icon: <Plus />, onSelect: () => run.mutate(async () => { const r = await post(`${base}/revise`); await refresh(); void go(`${w.url}/estimates/${r.id}`); }) }] : []),
            ...(e.status === "approved" && w.can("cost.write") ? [{ label: t("Create the project budget"), icon: <Wallet />, onSelect: () => { setProblem(null); setGroup("section"); } }] : []),
            null, ...exportItems(`${base}/export`, t, `${t("Export")}: `),
          ]} />
        </>} />
      <input ref={file} type="file" hidden accept=".csv,.xlsx" onChange={(x) => { const f = x.target.files?.[0]; x.target.value = ""; if (f) importFile(f); }} />
      {problem !== null && group === null && <Refusal error={problem} />}
      {run.isPending && <Notice className="mb-4">{t("Working")}</Notice>}
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_19rem]">
        <Scroll className="sheet">
          {lines.error ? <Failed error={lines.error} /> : !lines.data ? <Loading /> : !lines.data.length ? <Empty title={t("This bill has no items yet")} action={draft && <div className="flex gap-2"><Button kind="primary" onClick={() => setAdding(true)}><Plus />{t("Add an item")}</Button><Button onClick={() => file.current?.click()}><FileInput />{t("Import items (CSV or Excel)")}</Button></div>}>{t("Type quantities, calculate them from a formula, or take them off with measurements linked to a drawing.")}</Empty> : (
            <table className="w-full"><thead><tr className="border-b border-ink">{["Code", "Description"].map((h) => <th key={h} scope="col" className="cap px-3 py-2.5 text-start">{t(h)}</th>)}{["Net quantity", "Waste", "Gross quantity", "Unit rate", "Amount"].map((h) => <th key={h} scope="col" className="cap px-3 text-end whitespace-nowrap">{t(h)}</th>)}</tr></thead>
              {sections.map((s) => {
                const own = lines.data.filter((l) => (l.section ?? "") === s);
                return <tbody key={s}><tr className="border-b bg-ground"><th colSpan={7} scope="colgroup" className="px-3 py-1.5 text-start"><bdi>{s || t("No section")}</bdi></th></tr>
                  {own.map((l) => <tr key={l.id} className="border-b align-top hover:bg-hover"><td className="px-3 py-2.5"><button type="button" className="text-blue-2 hover:underline" onClick={() => setOpen(l.id)}><bdi>{l.code}</bdi></button></td><td className="min-w-52 px-3 py-2.5"><bdi>{l.description}</bdi><span className="block text-[12px] text-soft">{t({ entered: "Entered quantity", formula: "Quantity from a formula", measurement: "Quantity from measurements" }[l.quantity_source as string] ?? "")}</span></td><td className="num px-3 py-2.5 text-end whitespace-nowrap">{quantity(l.net_quantity)} {l.unit}</td><td className="num px-3 py-2.5 text-end">{percent(l.waste_percent, 2)}</td><td className="num px-3 py-2.5 text-end">{quantity(l.gross_quantity)}</td><td className="num px-3 py-2.5 text-end">{money(l.unit_rate)}</td><td className="num px-3 py-2.5 text-end font-medium">{money(l.amount)}</td></tr>)}</tbody>;
              })}</table>
          )}
        </Scroll>
        <Panel title={t("Build-up")}><dl className="px-4 py-3">{[["Direct cost", e.direct_cost], ["Overheads", e.overhead_amount, e.overhead_percent], ["Contingency", e.contingency_amount, e.contingency_percent], ["Tax", e.tax_amount, e.tax_percent]].map(([k, v, p]) => <div key={k} className="flex justify-between gap-3 border-b py-2"><dt>{t(k)}{p != null && Number(p) !== 0 && <span className="num ms-1.5 text-soft">{percent(p, 2)}</span>}</dt><dd className="num">{money(v)}</dd></div>)}<div className="flex justify-between gap-3 pt-2.5 text-base font-semibold"><dt>{t("Total")}</dt><dd className="num">{money(e.total, e.currency)}</dd></div></dl>{e.basis && <div className="border-t px-4 py-3"><h3 className="cap">{t("Basis")}</h3><p className="whitespace-pre-wrap" dir="auto">{e.basis}</p></div>}</Panel>
      </div>
      <Dialog wide open={adding} onClose={() => setAdding(false)} title={t("New BoQ item")}><RecordForm resource={lineRes} preset={{ estimate_id: estimateId }} onCancel={() => setAdding(false)} onDone={() => setAdding(false)} /></Dialog>
      <Drawer open={!!open} title={t("BoQ item")} onClose={() => setOpen(null)}>{open && <RecordView resource={lineRes} id={open} onClose={() => setOpen(null)} />}</Drawer>
      <Drawer open={settings} title={e.name} onClose={() => setSettings(false)}>{settings && <RecordView resource={head} id={estimateId} onClose={() => setSettings(false)} />}</Drawer>
      <Dialog open={group !== null} onClose={() => setGroup(null)} title={t("Create the project budget")} description={t("The budget starts as a draft copied from this estimate. It counts once it is approved.")}
        footer={<><Button onClick={() => setGroup(null)}>{t("Cancel")}</Button><Button kind="primary" busy={run.isPending} onClick={() => run.mutate(async () => { const r = await post(`${base}/budget`, { group_by: group }); await refresh(); void go(`${w.url}/r/budgets/${r.id}`); })}>{t("Create budget")}</Button></>}>
        <Field label={t("Budget lines")}>{(p) => <Select {...p} value={group ?? ""} onChange={(x) => setGroup(x.target.value)} options={[{ value: "section", label: t("One per section") }, { value: "item", label: t("One per item") }]} />}</Field>{problem !== null && <Notice tone="bad" className="mt-3">{errorText(problem, t)}</Notice>}
      </Dialog>
      <Dialog wide open={comparing} onClose={() => setComparing(false)} title={t("Compare estimates")}>
        <Field label={t("Compare this estimate with")}>{(p) => <Select {...p} value={other} onChange={(x) => setOther(x.target.value)} empty={t("Choose an estimate")} options={(others.data?.items ?? []).filter((x) => x.id !== estimateId).map((x) => ({ value: x.id, label: `${x.number} r${x.revision} ${x.name}` }))} />}</Field>
        {other && <Comparison from={other} to={estimateId} />}
      </Dialog>
    </Page>
  );
}
function Comparison({ from, to }: { from: string; to: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec>({ queryKey: ["compare", from, to], queryFn: () => get(`${w.path}/estimates/${from}/compare/${to}`) });
  if (!q.data) return q.error ? <Failed error={q.error} /> : <Loading rows={4} />;
  const rows = q.data.rows.filter((r: Rec) => r.state !== "same");
  return (
    <div className="mt-4">
      <p className="mb-3">{t("Total changes from {{from}} to {{to}}, a difference of {{change}}.", { from: money(q.data.from_total, q.data.currency), to: money(q.data.to_total, q.data.currency), change: money(q.data.change) })}</p>
      {!rows.length ? <p className="text-soft">{t("The items are the same.")}</p> : <Scroll><table className="w-full text-[13px]"><thead><tr className="border-b border-ink"><th className="cap py-1.5 text-start">{t("Item")}</th><th className="cap px-2 text-start">{t("Change")}</th><th className="cap px-2 text-end">{t("From quantity")}</th><th className="cap px-2 text-end">{t("From rate")}</th><th className="cap text-end">{t("Difference")}</th></tr></thead><tbody>{rows.map((r: Rec) => <tr key={r.code} className="border-b"><td className="py-2"><bdi className="text-soft">{r.code}</bdi> <bdi>{r.description}</bdi></td><td className="px-2">{t(words(r.state))}</td><td className="num px-2 text-end">{money(r.quantity_effect)}</td><td className="num px-2 text-end">{money(r.rate_effect)}</td><td className="num text-end font-medium">{money(r.change)}</td></tr>)}</tbody></table></Scroll>}
    </div>
  );
}
