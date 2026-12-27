import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Rec } from "@/lib/api";
import { date, dateTime, money, month, number } from "@/lib/format";
import { words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { useWorkspace } from "@/lib/session";
import { Button, cn, Dialog } from "./ui";
import { RecordForm } from "./form";

/** Fills a server sentence. Dates and amounts arrive raw so each reader sees their own calendar and digits. */
export function useSentence() {
  const { t } = useTranslation();
  return (template: string, params: Rec = {}): string => String(t(template, Object.fromEntries(Object.entries(params).map(([k, v]) => {
    if (typeof v === "string" && /^\d{4}-\d\d-\d\d$/.test(v)) return [k, date(v)];
    if (typeof v === "string" && /^\d{4}-\d\d$/.test(v)) return [k, month(v)];
    if (typeof v === "string" && /^-?\d+\.\d+$/.test(v)) return [k, v.split(".")[1]!.length === 4 || v.split(".")[1]!.length === 2 ? money(v).replace(/([.٫]\d\d)0+$/, "$1") : number(v, 1)];
    if (typeof v === "number") return [k, number(v, 2)];
    if (["status", "category", "severity"].includes(k) && typeof v === "string") return [k, t(words(v))];
    return [k, v ?? "–"];
  }))));
}
const EDGE: Record<string, string> = { critical: "border-s-bad", high: "border-s-warn", medium: "border-s-blue-2", low: "border-s-rule" };

export function Evidence({ items }: { items: Rec[] }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  return <ul className="flex flex-wrap gap-x-4 gap-y-1">{items.map((e, i) => {
    const res = w.meta.resources[e.type];
    return <li key={i}><span className="cap me-1.5">{t(res?.label ?? words(e.type))}</span>{res ? <Link className="text-blue-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, e.type, e.id, res.scope)}><bdi>{e.label}</bdi></Link> : <bdi>{e.label}</bdi>}</li>;
  })}</ul>;
}

export function Insight({ data, compact }: { data: Rec; compact?: boolean }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const say = useSentence();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [risk, setRisk] = useState(false);
  const categories = w.meta.resources.project_risks?.fields.find((f) => f.name === "category")?.choices ?? [];
  return (
    <li className={cn("border-s-4 px-4 py-3", EDGE[data.severity])}>
      <p className="font-medium">{say(data.title, data.params)}</p>
      <p className="mt-0.5 flex flex-wrap gap-x-4 text-[13px] text-soft">
        <span className={cn(data.severity === "critical" && "font-medium text-bad")}>{t(words(data.severity))}</span><span>{t(words(data.category))}</span>
        {data.impact_days ? <span>{t("{{n}} working days", { n: number(data.impact_days) })}</span> : null}{data.impact_amount ? <bdi>{money(data.impact_amount, w.project?.currency)}</bdi> : null}
      </p>
      <p className="mt-1.5">{t(data.action)}</p>
      {!compact && <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="mt-1.5 inline-flex min-h-8 items-center gap-1 text-blue-2 hover:underline"><ChevronDown className={cn("size-4 transition-transform", !open && "-rotate-90 rtl:rotate-90")} aria-hidden />{t("Why this appears")}</button>}
      {open && (
        <div className="mt-2 space-y-3 bg-ground px-3 py-3">
          <div><h4 className="cap">{t("How it was worked out")}</h4><p>{say(data.method, data.params)}</p></div>
          {!!data.assumptions.length && <div><h4 className="cap">{t("Assumptions")}</h4><ul className="list-disc ps-5">{data.assumptions.map((a: string) => <li key={a}>{say(a, data.params)}</li>)}</ul></div>}
          <div><h4 className="cap">{t("Records behind it")}</h4><Evidence items={data.evidence} /></div>
          <p className="cap">{t(words(data.confidence))}, {t("data as of {{time}}", { time: dateTime(data.data_as_of) })}</p>
          {w.can("risk.write") && <Button size="sm" onClick={() => setRisk(true)}>{t("Add to the risk register")}</Button>}
        </div>
      )}
      <Dialog wide open={risk} onClose={() => setRisk(false)} title={t("Add to the risk register")}>
        <RecordForm resource={w.meta.resources.project_risks!} preset={{ title: say(data.title, data.params).slice(0, 200), category: categories.includes(data.category) ? data.category : "other", mitigation: t(data.action), days_exposure: data.impact_days, cost_exposure: data.impact_amount, insight_key: data.key, probability: 3, impact: { critical: 5, high: 4, medium: 3 }[data.severity as string] ?? 2 }}
          onCancel={() => setRisk(false)} onDone={() => { setRisk(false); void qc.invalidateQueries({ queryKey: ["insights"] }); }} />
      </Dialog>
    </li>
  );
}
