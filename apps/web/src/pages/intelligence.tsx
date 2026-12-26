import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { DateInput, RefInput } from "@/components/inputs";
import { Evidence, Insight, useSentence } from "@/components/insight";
import { Button, cn, Empty, errorText, Failed, Field, Loading, Notice, Panel, Select, Status, TitleBlock } from "@/components/ui";
import { get, post, type Rec } from "@/lib/api";
import { date, dateTime, money, number, signed } from "@/lib/format";
import { i18next, words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { useWorkspace } from "@/lib/session";
import { toDecimal } from "@/lib/values";
import { Page } from "./shell";

export function Insights() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [category, setCategory] = useState("");
  const q = useQuery<Rec[]>({ queryKey: ["insights", w.projectId], queryFn: () => get(`${w.path}/insights`) });
  const all = q.data ?? [], cats = [...new Set(all.map((i) => i.category as string))];
  return (
    <Page className="max-w-4xl">
      <TitleBlock title={t("Insights")} cells={[[t("Open"), number(q.data?.length ?? null)]]} actions={cats.length > 1 && <Select aria-label={t("Category")} className="w-44" value={category} onChange={(e) => setCategory(e.target.value)} empty={t("All categories")} options={cats.map((c) => ({ value: c, label: t(words(c)) }))} />} />
      <p className="mb-4 text-soft">{t("Each point is calculated from project records by a fixed rule. Open one to see the rule, its assumptions and the records it used. No statistical prediction is involved.")}</p>
      <div className="sheet">{q.error ? <Failed error={q.error} retry={() => void q.refetch()} /> : !q.data ? <Loading /> : !all.length ? <Empty title={t("Nothing needs attention")}>{t("The rules check schedule, cost, supply, quality and safety records each time this page opens.")}</Empty> : <ul className="divide-y">{all.filter((i) => !category || i.category === category).map((i) => <Insight key={i.key} data={i} />)}</ul>}</div>
    </Page>
  );
}

const KINDS: Record<string, [string, string, "days" | "date" | null]> = {
  activity_delay: ["An activity takes longer", "activities", "days"], delivery_delay: ["A delivery arrives later", "deliveries", "date"], change_order: ["A change order is approved", "change_orders", null],
  document_revision: ["A drawing or document changes", "documents", null], supplier_change: ["A supplier drops out", "suppliers", null], material_change: ["A material changes", "materials", null],
};
const APPROVAL: Record<string, string> = {
  "change_orders.approve": "The change order needs approval before any of this takes effect.", "contracts.value_change": "The contract value changes when it is approved.",
  "contracts.notice": "Check whether the contract requires notice of this delay.", "document_revisions.approve": "The new revision needs approval before it is used on site.",
};
export function Impact() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [form, setForm] = useState({ kind: "activity_delay", record_id: "", days: "5", new_date: "" });
  const kinds = Object.entries(KINDS).filter(([, [, r]]) => w.meta.resources[r] && w.can(`${w.meta.resources[r]!.area}.read`));
  const [, table, extra] = KINDS[form.kind]!;
  const run = useMutation<Rec>({ mutationFn: () => post(`${w.path}/impact`, { kind: form.kind, record_id: form.record_id, days: extra === "days" ? Number(toDecimal(form.days)) : null, new_date: extra === "date" ? form.new_date || null : null }) });
  const r = run.data, s = r?.schedule;
  return (
    <Page className="max-w-5xl">
      <TitleBlock title={t("What if")} />
      <Panel><form className="grid items-end gap-4 p-4 sm:grid-cols-[1fr_1.4fr_10rem_auto]" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}>
        <Field label={t("What changes")}>{(p) => <Select {...p} value={form.kind} onChange={(e) => { run.reset(); setForm({ ...form, kind: e.target.value, record_id: "" }); }} options={kinds.map(([k, [label]]) => ({ value: k, label: t(label) }))} />}</Field>
        <Field label={t(w.meta.resources[table]!.label)} required>{(p) => <RefInput {...p} key={table} table={table} value={form.record_id} onChange={(v) => setForm({ ...form, record_id: v })} />}</Field>
        {extra === "days" ? <Field label={t("Extra working days")}>{(p) => <input {...p} inputMode="numeric" className="field num" value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })} />}</Field> : extra === "date" ? <Field label={t("New arrival date")}>{(p) => <DateInput {...p} value={form.new_date} onChange={(v) => setForm({ ...form, new_date: v })} />}</Field> : <span />}
        <Button type="submit" kind="primary" disabled={!form.record_id || (extra === "date" && !form.new_date)} busy={run.isPending}>{t("Calculate")}</Button>
      </form></Panel>
      <p className="my-3 text-soft">{t("This is a calculation on a copy. Nothing in the project changes.")}</p>
      {run.error && <Notice tone="bad">{errorText(run.error, t)}</Notice>}
      {r && (
        <div className="space-y-4" aria-live="polite">
          {s && <Panel title={t("Effect on the schedule")}><div className="px-4 py-3">
            <p className={cn("text-xl font-semibold", s.finish_change_days > 0 && "text-bad")}>{s.finish_change_days ? t("The finish moves by {{n}} working days, from {{from}} to {{to}}", { n: signed(s.finish_change_days), from: date(s.from_finish), to: date(s.to_finish) }) : t("The finish date does not move")}</p>
            {s.activities.length > 0 && <div className="mt-3 overflow-x-auto"><table className="w-full"><thead><tr className="border-b border-ink"><th className="cap py-1.5 text-start">{t("Activity")}</th><th className="cap px-3 text-start">{t("Finish now")}</th><th className="cap px-3 text-start">{t("Finish then")}</th><th className="cap text-start">{t("Note")}</th></tr></thead><tbody>{s.activities.map((a: Rec) => <tr key={a.id} className="border-b"><td className="py-2"><Link className="text-blue-2 hover:underline" to={`${w.url}/schedule/${a.id}`}><bdi>{a.code} {a.name}</bdi></Link></td><td className="px-3">{date(a.from_finish)}</td><td className="px-3 font-medium">{date(a.to_finish)}</td><td>{a.becomes_critical && <span className="text-bad">{t("Becomes critical")}</span>}</td></tr>)}</tbody></table></div>}
            {s.obligations?.length > 0 && <div className="mt-4"><h3 className="cap">{t("Contract obligations affected")}</h3><Evidence items={s.obligations.map((o: Rec) => ({ type: "contract_obligations", label: o.label ?? o.title, ...o }))} /></div>}
          </div></Panel>}
          {r.cost && <Panel title={t("Effect on cost")}><div className="overflow-x-auto px-4 py-3"><table className="w-full"><tbody>{(r.cost.lines ?? []).map((l: Rec, i: number) => <tr key={i} className="border-b">{Object.entries(l).filter(([k]) => !k.endsWith("id")).map(([k, v]) => <td key={k} className="py-2 pe-4"><span className="cap block">{t(words(k))}</span>{typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) ? <bdi className="num">{money(v, r.cost.currency)}</bdi> : <bdi>{v == null ? "–" : String(v)}</bdi>}</td>)}</tr>)}</tbody></table>{r.cost.total != null && <p className="mt-3 text-lg font-semibold">{t("Total")}: <bdi className="num">{money(r.cost.total, r.cost.currency)}</bdi></p>}</div></Panel>}
          <Panel title={t("Connected records to review")}>{r.related.length ? <ul className="divide-y">{r.related.map((e: Rec, i: number) => <li key={i} className="flex items-center justify-between gap-3 px-4 py-2"><span><span className="cap me-2">{t(w.meta.resources[e.node.type]?.label ?? words(e.node.type))}</span><Link className="text-blue-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, e.node.type, e.node.id, w.meta.resources[e.node.type]?.scope)}><bdi>{e.node.label}</bdi></Link></span>{e.node.status && <Status value={e.node.status} />}</li>)}</ul> : <p className="px-4 py-4 text-soft">{t("Nothing")}</p>}</Panel>
          {(r.assumptions.length > 0 || r.approvals.length > 0) && <Panel title={t("Assumptions and approvals")}><ul className="list-disc space-y-1 py-3 ps-9 pe-4">{r.assumptions.map((a: string) => <li key={a}>{t(a)}</li>)}{r.approvals.map((a: string) => <li key={a}>{t(APPROVAL[a] ?? a)}</li>)}</ul></Panel>}
        </div>
      )}
    </Page>
  );
}

const FEATURE: Record<string, string> = {
  status: "Project status", schedule_risk: "Schedule position", budget_variance: "Budget position", procurement_risk: "Supply risks", daily_reports: "Site reports", rfis: "RFIs", correspondence: "Correspondence",
  project_report: "Project report", executive_briefing: "Short briefing", missing_information: "Missing information", anomalies: "Unusual entries", change_impact: "Impact of a change order", ask: "Search in documents",
};
function Answer({ a }: { a: Rec }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const say = useSentence();
  const src = (n: number) => a.sources.find((x: Rec) => x.n === n);
  const cite = (s: Rec) => <Link key={s.n} className="num ms-1 inline-block min-w-6 border border-rule bg-sheet px-1 text-center text-[12px] text-blue-2 hover:bg-tint" title={s.label} aria-label={t("Source {{n}}: {{label}}", { n: s.n, label: s.label })} to={recordUrl(w.orgUrl, w.projectId, s.type, s.id, w.meta.resources[s.type]?.scope)}>{number(s.n)}</Link>;
  if (!a.sources.length) return <p className="text-soft">{a.feature === "ask" ? t("No document in this project contains those words. Only the text inside uploaded files is searched.") : t("There is nothing in the records to report on.")}</p>;
  return (
    <div className="space-y-3">
      <Notice tone={a.generated_by_model ? "warn" : "info"}>{a.generated_by_model ? t("Written by a language model ({{model}}) from the sources below. Check it before you rely on it.", { model: a.model ?? a.provider }) : t("Assembled by fixed rules from project records. No language model was used.")}{a.fell_back && ` ${t("The model did not answer, so the rule-based version is shown.")}`}{a.uncited && ` ${t("Some statements have no source.")}`}</Notice>
      {a.generated_by_model ? <div className="space-y-2 whitespace-pre-wrap" dir="auto">{String(a.output).split(/(\[\d+\])/).map((x, i) => { const m = /^\[(\d+)\]$/.exec(x), s = m && src(Number(m[1])); return s ? cite(s) : <span key={i}>{x}</span>; })}</div>
        : <ul className="divide-y border-y">{a.sources.map((s: Rec) => <li key={s.n} className="py-2.5">{say(s.template, s.params)}{cite(s)}</li>)}</ul>}
      <details><summary className="cursor-pointer text-blue-2">{t("Sources ({{n}})", { n: number(a.sources.length) })}</summary><ol className="mt-2 space-y-1">{a.sources.map((s: Rec) => <li key={s.n} className="flex gap-2"><span className="num w-6 text-soft">{number(s.n)}</span><span><bdi>{s.label}</bdi>{s.page && <span className="text-soft">, {t("page {{n}}", { n: number(s.page) })}</span>}</span></li>)}</ol></details>
    </div>
  );
}
export function Assistant() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [question, setQuestion] = useState(""), [change, setChange] = useState("");
  const info = useQuery<Rec>({ queryKey: ["ai", w.projectId], queryFn: () => get(`${w.path}/ai`) });
  const run = useMutation<Rec, Error, { feature: string; question?: string; record_id?: string }>({ mutationFn: ({ feature, ...b }) => post(`${w.path}/ai/${feature}`, { ...b, language: i18next.language }), onSuccess: () => void info.refetch() });
  if (info.error) return <Page><Failed error={info.error} /></Page>;
  const u = info.data?.usage;
  return (
    <Page className="max-w-5xl">
      <TitleBlock title={t("Assistant")} cells={u ? [[t("Method"), t({ local: "Rules, no language model", disabled: "Turned off", mock: "Test provider" }[u.provider as string] ?? "Language model")], [t("Requests today"), `${number(u.requests_today)} / ${number(u.requests_per_day)}`]] : []} />
      <div className="grid items-start gap-4 lg:grid-cols-[18rem_1fr]">
        <Panel title={t("Summaries")}><ul className="py-1">{(info.data?.features ?? []).filter((f: string) => !["ask", "change_impact"].includes(f)).map((f: string) => <li key={f}><button type="button" disabled={run.isPending} onClick={() => run.mutate({ feature: f })} className={cn("min-h-10 w-full border-s-4 px-4 text-start hover:bg-hover", run.variables?.feature === f ? "border-mark font-medium" : "border-transparent")}>{t(FEATURE[f] ?? words(f))}</button></li>)}</ul></Panel>
        <div className="space-y-4">
          <Panel><div className="space-y-4 p-4">
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (question.trim()) run.mutate({ feature: "ask", question }); }}><Field className="flex-1" label={t("Search the text of project documents")}>{(p) => <input {...p} className="field" dir="auto" maxLength={1000} value={question} onChange={(e) => setQuestion(e.target.value)} />}</Field><Button type="submit" kind="primary" disabled={!question.trim()} busy={run.isPending && run.variables?.feature === "ask"}>{t("Ask")}</Button></form>
            {w.can("contracts.read") && <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); run.mutate({ feature: "change_impact", record_id: change }); }}><Field className="flex-1" label={t("Explain the impact of a change order")}>{(p) => <RefInput {...p} table="change_orders" value={change} onChange={setChange} />}</Field><Button type="submit" disabled={!change} busy={run.isPending && run.variables?.feature === "change_impact"}>{t("Explain")}</Button></form>}
          </div></Panel>
          <Panel title={run.data ? t(FEATURE[run.data.feature] ?? "") : t("Answer")}><div className="p-4" aria-live="polite">{run.isPending ? <Loading rows={3} /> : run.error ? <Notice tone="bad">{errorText(run.error, t)}</Notice> : run.data ? <Answer a={run.data} /> : <p className="text-soft">{t("Choose a summary or ask a question. Every statement links to the record it came from, and only records you are allowed to open are used.")}</p>}</div></Panel>
          {!!info.data?.history.length && <Panel title={t("Your recent requests")}><ul className="divide-y">{info.data.history.slice(0, 8).map((h: Rec) => <li key={h.id}><details className="px-4 py-2.5"><summary className="cursor-pointer">{t(FEATURE[h.feature] ?? words(h.feature))}{h.question && <>: <bdi>{h.question}</bdi></>} <span className="text-[13px] text-soft">{dateTime(h.created_at)}</span></summary><div className="mt-3"><Answer a={h} /></div></details></li>)}</ul></Panel>}
        </div>
      </div>
    </Page>
  );
}
