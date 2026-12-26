import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Columns3, Download, FileInput, FolderArchive, ListFilter, Plus, Search, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { RecordForm, useRefresh } from "@/components/form";
import { exportItems, saveFile } from "@/components/importing";
import { RefInput } from "@/components/inputs";
import { RecordView } from "@/components/record";
import { Button, cn, Confirm, Dialog, Drawer, Empty, errorText, Failed, Field, Loading, Menu, Notice, Select, Status, TitleBlock, toast, useDebounced, Scroll } from "@/components/ui";
import { NUMBERS, kindOf, Value } from "@/components/value";
import { BASE, get, type Page, post, query, type Rec } from "@/lib/api";
import { number } from "@/lib/format";
import { words } from "@/lib/i18n";
import { useQueue } from "@/lib/offline";
import { columnsOf, recordUrl, SORT } from "@/lib/registers";
import { type ResourceMeta, useWorkspace } from "@/lib/session";
import { Page as Sheet } from "./shell";

export function RegisterPage() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const { resource = "", recordId } = useParams();
  const meta = w.meta.resources[resource];
  if (!meta || !w.can(`${meta.area}.read`)) return <Sheet><Empty title={t("This register is not available to you")}>{t("Ask an administrator for access, or choose another page from the menu.")}</Empty></Sheet>;
  return <Register key={`${w.projectId}${resource}`} resource={meta} recordId={recordId} />;
}

/** Issues from Navisworks, Solibri, Revit and other programs that write BCF. */
function ImportBcf({ path }: { path: string }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false), [result, setResult] = useState<Rec | null>(null);
  const send = async (f: File) => {
    const form = new FormData(); form.set("file", f);
    setBusy(true);
    try { setResult(await post(path, form)); await refresh(); } catch (e) { toast(errorText(e, t), "bad"); }
    setBusy(false);
  };
  return <>
    <Button busy={busy} onClick={() => file.current?.click()}><FileInput />{t("Import BCF")}</Button>
    <input ref={file} type="file" hidden accept=".bcf,.bcfzip,.zip" aria-label={t("Import BCF")} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void send(f); }} />
    <Dialog open={!!result} onClose={() => setResult(null)} title={t("BCF import finished")} footer={<Button kind="primary" onClick={() => setResult(null)}>{t("Done")}</Button>}>
      {result && <div className="space-y-3"><p>{t("{{created}} new issues, and {{commented}} known issues with new comments.", { created: number(result.created), commented: number(result.commented) })}</p>
        {result.pictures_refused > 0 && <Notice tone="warn">{t("{{n}} pictures were refused by the file check.", { n: number(result.pictures_refused) })}</Notice>}
        {result.differences.length > 0 && <div><p className="font-medium">{t("The file differs from decisions made here. Nothing was overwritten:")}</p><ul className="mt-1 list-disc ps-5">{result.differences.slice(0, 20).map((d: Rec, i: number) => <li key={i}><bdi>{d.number}</bdi>, {t(words(d.field))}: <bdi>{t(words(String(d.here ?? "–")))}</bdi> ({t("in the file: {{value}}", { value: t(words(String(d.file ?? "–"))) })})</li>)}</ul></div>}</div>}
    </Dialog>
  </>;
}

export function Register({ resource, recordId, header, base = {}, basePath }: { resource: ResourceMeta; recordId?: string; header?: ReactNode; base?: Record<string, string>; basePath?: string }) {
  const { t, i18n } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const refresh = useRefresh();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(params.has("new"));
  const [filtering, setFiltering] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulk, setBulk] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const store = `wanger-columns-${resource.name}`;
  const [hidden, setHidden] = useState<string[]>(() => JSON.parse(localStorage.getItem(store) ?? "[]"));
  const [term, setTerm] = useState(params.get("q") ?? "");
  const q = useDebounced(term);
  const update = (changes: Record<string, string | null>) => setParams((p) => {
    for (const [k, v] of Object.entries(changes)) if (v) p.set(k, v); else p.delete(k);
    if (!("page" in changes)) p.delete("page");
    p.delete("new");
    return p;
  }, { replace: true });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (q !== (params.get("q") ?? "")) update({ q }); }, [q]);
  useEffect(() => { localStorage.setItem(store, JSON.stringify(hidden)); }, [hidden, store]);

  const filterable = resource.fields.filter((f) => !(f.name in base) && (f.kind === "enum" || f.kind === "boolean" || f.kind === "ref"));
  const filters = Object.fromEntries([...params].filter(([k]) => resource.fields.some((f) => f.name === k)));
  const sort = params.get("sort") ?? SORT[resource.name] ?? "-created_at", page = Number(params.get("page") ?? 1);
  const api = `${resource.scope === "org" ? w.orgPath : w.path}/${resource.name}`;
  const url = basePath ?? `${resource.scope === "org" ? w.orgUrl : w.url}/r/${resource.name}`;
  const search = { ...base, ...filters, q: params.get("q"), sort };
  const list = useQuery<Page>({
    queryKey: [resource.offline ? "offline-list" : "list", w.orgId, w.projectId, resource.name, search, page],
    queryFn: () => get(`${api}${query({ ...search, page, page_size: 50 })}`), placeholderData: (old) => old,
  });
  const queued = useQueue().ops.filter((o) => o.resource === resource.name && o.project_id === w.projectId && o.action === "create");
  const columns = columnsOf(resource), shown = columns.filter((c) => !hidden.includes(c));
  const canCreate = resource.operations.includes("create") && w.can(resource.write);
  const rows = list.data?.items ?? [], refs = list.data?.refs ?? {};
  const status = resource.fields.find((f) => f.name === "status");
  const kept = new URLSearchParams([...params].filter(([k]) => k !== "new")).toString(); // a shared link must not open an empty form
  const open = (id: string) => void go(resource.name === "projects" || resource.name === "estimates" ? recordUrl(w.orgUrl, w.projectId, resource.name, id) : `${url}/${id}?${kept}`);
  const chosen = rows.filter((r) => selected.has(r.id));
  // Bulk steps: only those open from every selected status, permitted, and needing no extra input.
  const steps = chosen.length ? Object.entries(resource.transitions).filter(([, s]) => w.can(s.permission) && !Object.values(s.fields).some(Boolean) && chosen.every((r) => s.from.includes(r.status))) : [];
  const runBulk = async (action: string) => {
    setBulk(null); setWorking(true);
    const failed: string[] = [];
    for (const r of chosen) await post(`${api}/${r.id}/actions/${action}`, { version: r.version, data: {} }).catch((e) => failed.push(`${r.number ?? r[resource.title]}: ${errorText(e, t)}`));
    setWorking(false); setSelected(new Set()); await refresh();
    if (failed.length) toast(`${t("{{n}} of {{total}} could not be changed", { n: failed.length, total: chosen.length })}. ${failed[0]}`, "bad");
    else toast(t("{{n}} records updated", { n: chosen.length }));
  };
  const active = Object.keys(filters).length;
  return (
    <Sheet>
      {header ?? <TitleBlock title={t(words(resource.name))} cells={[[t("Records"), number(list.data?.total ?? null)]]} actions={<>
        {resource.name === "handover_items" && w.can("documents.read") && <Button onClick={() => location.assign(`${BASE}${w.path}/handover/package?language=${i18n.language}`)}><FolderArchive />{t("Handover package")}</Button>}
        <Menu trigger={<Button><Download />{t("Export")}</Button>} items={[...exportItems(`${api}/export${query(search)}`, t), ...(resource.name === "model_issues" ? [{ label: "BCF", icon: <Download />, onSelect: () => void saveFile(`${api}/export/bcf${query({ status: filters.status })}`) }] : [])]} />
        {resource.name === "model_issues" && canCreate && <ImportBcf path={`${api}/import`} />}
        {canCreate && <Button kind="primary" onClick={() => setAdding(true)}><Plus />{t("New: {{name}}", { name: t(resource.label) })}</Button>}
      </>} />}
      <div className="sheet">
        <div className="flex flex-wrap items-center gap-2 border-b p-3">
          <label className="relative min-w-48 flex-1 sm:max-w-sm"><span className="sr-only">{t("Search this register")}</span><Search className="absolute start-3 top-1/2 size-4 -translate-y-1/2 text-soft" aria-hidden /><input type="search" className="field ps-9" value={term} placeholder={t("Search this register")} onChange={(e) => setTerm(e.target.value)} /></label>
          {status && <Select aria-label={t("Status")} className="w-40" value={filters.status ?? ""} onChange={(e) => update({ status: e.target.value })} empty={t("Any status")} options={status.choices!.map((c) => ({ value: c, label: t(words(c)) }))} />}
          {filterable.length > 1 && <Button aria-expanded={filtering} onClick={() => setFiltering(!filtering)}><ListFilter />{t("Filters")}{active > 0 && <span className="num">({active})</span>}</Button>}
          <Menu trigger={<Button className="max-sm:hidden"><Columns3 />{t("Columns")}</Button>} items={columns.map((c) => ({ label: t(words(c)), checked: !hidden.includes(c), onSelect: () => setHidden(hidden.includes(c) ? hidden.filter((x) => x !== c) : shown.length > 1 ? [...hidden, c] : hidden) }))} />
          {(active > 0 || term) && <Button kind="quiet" onClick={() => { setTerm(""); setParams({}, { replace: true }); }}><X />{t("Clear value")}</Button>}
        </div>
        {filtering && (
          <div className="grid gap-3 border-b bg-ground/60 p-3 sm:grid-cols-3 lg:grid-cols-4">
            {filterable.filter((f) => f.name !== "status").map((f) => (
              <Field key={f.name} label={t(words(f.name))}>{(p) => f.kind === "ref" ? <RefInput {...p} table={f.ref!} value={filters[f.name] ?? ""} onChange={(v) => update({ [f.name]: v })} label={refs[filters[f.name] ?? ""]} />
                : <Select {...p} value={filters[f.name] ?? ""} onChange={(e) => update({ [f.name]: e.target.value })} empty={t("Any")} options={f.kind === "boolean" ? [{ value: "true", label: t("Yes") }, { value: "false", label: t("No") }] : f.choices!.map((c) => ({ value: c, label: t(words(c)) }))} />}</Field>
            ))}
          </div>
        )}
        {selected.size > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b bg-tint px-3 py-2" role="region" aria-label={t("Bulk actions")}>
            <span className="me-2 font-medium">{t("{{n}} selected", { n: selected.size })}</span>
            {steps.map(([name]) => <Button key={name} size="sm" busy={working} onClick={() => setBulk(name)}>{t(words(name))}</Button>)}
            {!steps.length && <span className="text-soft">{t("No step is open to all selected records.")}</span>}
            <Button size="sm" kind="quiet" onClick={() => setSelected(new Set())}>{t("Clear selection")}</Button>
          </div>
        )}
        {queued.length > 0 && <ul className="border-b bg-warn-bg">{queued.map((o) => <li key={o.operation_id} className="flex items-center justify-between gap-3 px-4 py-2 text-warn"><bdi>{o.label}</bdi><span>{o.state === "pending" ? t("Waiting to sync") : t(words(o.state))}</span></li>)}</ul>}
        {list.error && !list.data ? <Failed error={list.error} retry={() => void list.refetch()} /> : !list.data ? <Loading /> : !rows.length ? (
          active || params.get("q") ? <Empty title={t("Nothing matches these filters")} action={<Button onClick={() => { setTerm(""); setParams({}, { replace: true }); }}>{t("Clear filters")}</Button>} />
            : <Empty title={t("No records yet: {{name}}", { name: t(words(resource.name)) })} action={canCreate && <Button kind="primary" onClick={() => setAdding(true)}><Plus />{t("New: {{name}}", { name: t(resource.label) })}</Button>}>{t(HELP[resource.name] ?? "Records you add here are visible to everyone with access to this register.")}</Empty>
        ) : <>
          <Scroll className="hidden sm:block">
            <table className="w-full">
              <thead><tr className="border-b border-ink">
                {!!Object.keys(resource.transitions).length && <th className="w-10 ps-3"><input type="checkbox" className="size-4 accent-blue" aria-label={t("Select all on this page")} checked={rows.every((r) => selected.has(r.id))} onChange={(e) => setSelected(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())} /></th>}
                {shown.map((c) => {
                  const on = sort.replace("-", "") === c, desc = sort.startsWith("-"), num = NUMBERS.includes(kindOf(c, resource.fields));
                  return <th key={c} scope="col" aria-sort={on ? (desc ? "descending" : "ascending") : undefined} className={cn("p-0", num ? "text-end" : "text-start")}>
                    <button type="button" className="cap inline-flex items-center gap-1 px-3 py-2.5 whitespace-nowrap hover:text-ink" onClick={() => update({ sort: on && !desc ? `-${c}` : c })}>{t(words(c))}{on && (desc ? <ArrowDown className="size-3" aria-hidden /> : <ArrowUp className="size-3" aria-hidden />)}</button>
                  </th>;
                })}
              </tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.id} className={cn("cursor-pointer border-b last:border-0 hover:bg-hover", recordId === r.id && "bg-tint")} onClick={(e) => { if (!(e.target as HTMLElement).closest("a,input,button")) open(r.id); }}>
                  {!!Object.keys(resource.transitions).length && <td className="ps-3"><input type="checkbox" className="size-4 accent-blue" aria-label={t("Select {{name}}", { name: r.number ?? r[resource.title] })} checked={selected.has(r.id)} onChange={(e) => { const n = new Set(selected); if (e.target.checked) n.add(r.id); else n.delete(r.id); setSelected(n); }} /></td>}
                  {shown.map((c, i) => (
                    <td key={c} className={cn("max-w-80 px-3 py-2.5 align-top", NUMBERS.includes(kindOf(c, resource.fields)) && "text-end")}>
                      {i === 0 ? <button type="button" className="text-start font-medium text-blue-2 underline-offset-2 hover:underline" onClick={() => open(r.id)}><Value name={c} record={r} fields={resource.fields} refs={refs} /></button>
                        : kindOf(c, resource.fields) === "longtext" ? <span className="line-clamp-2"><Value name={c} record={r} fields={resource.fields} refs={refs} /></span> : <Value name={c} record={r} fields={resource.fields} refs={refs} link />}
                    </td>
                  ))}
                </tr>
              ))}</tbody>
            </table>
          </Scroll>
          <ul className="divide-y sm:hidden">{rows.map((r) => (
            <li key={r.id}><button type="button" onClick={() => open(r.id)} className="block w-full px-4 py-3 text-start active:bg-hover">
              <span className="flex items-start justify-between gap-3"><span className="font-medium"><Value name={shown[0]!} record={r} fields={resource.fields} refs={refs} />{shown[1] && shown[1] !== "status" && <span className="block font-normal"><Value name={shown[1]} record={r} fields={resource.fields} refs={refs} /></span>}</span>{r.status && <Status value={r.status} />}</span>
              <span className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[13px] text-soft">{shown.slice(2).filter((c) => c !== "status" && r[c] !== null && r[c] !== "").slice(0, 3).map((c) => <span key={c}>{t(words(c))}: <Value name={c} record={r} fields={resource.fields} refs={refs} /></span>)}</span>
            </button></li>
          ))}</ul>
          {list.data.total > list.data.page_size && (
            <nav aria-label={t("Pages")} className="flex items-center justify-between gap-3 border-t px-3 py-2">
              <span className="text-soft">{t("{{from}} to {{to}} of {{total}}", { from: number((page - 1) * 50 + 1), to: number(Math.min(page * 50, list.data.total)), total: number(list.data.total) })}</span>
              <span className="flex gap-2"><Button size="sm" disabled={page <= 1} onClick={() => update({ page: String(page - 1) })}>{t("Previous")}</Button><Button size="sm" disabled={page * 50 >= list.data.total} onClick={() => update({ page: String(page + 1) })}>{t("Next")}</Button></span>
            </nav>
          )}
        </>}
      </div>
      <Dialog wide open={adding} onClose={() => { setAdding(false); update({}); }} title={t("New: {{name}}", { name: t(resource.label) })}>
        <RecordForm resource={resource} preset={{ ...base, ...Object.fromEntries(Object.entries(filters).filter(([k]) => k !== "status" && resource.fields.find((f) => f.name === k)?.kind === "ref")) }}
          onCancel={() => { setAdding(false); update({}); }} onDone={(r) => { setAdding(false); if (!r.queued) open(r.id); else update({}); }} />
      </Dialog>
      <Drawer open={!!recordId} onClose={() => void go(`${url}?${kept}`)} title={t(resource.label)}>
        {recordId && <RecordView key={recordId} resource={resource} id={recordId} onClose={() => void go(`${url}?${kept}`)} />}
      </Drawer>
      <Confirm open={!!bulk} title={t("Change {{n}} records?", { n: chosen.length })} body={bulk ? t("Step: {{step}}. Each record is checked and recorded on its own.", { step: t(words(bulk)) }) : ""} action={bulk ? t(words(bulk)) : ""} onClose={() => setBulk(null)} onConfirm={() => void runBulk(bulk!)} />
    </Sheet>
  );
}

const HELP: Record<string, string> = {
  activities: "Activities carry the durations and dates of the plan. Link them on the schedule page to get a critical path.",
  work_items: "Break the work into elements and packages. Costs, activities and documents can all point to them.",
  budgets: "Create a budget from an approved estimate, or enter the lines by hand.",
  daily_reports: "One report per day and shift: people, plant, materials, weather and delays.",
  rfis: "Ask the design team a question, link the drawing it is about and track the answer.",
  documents: "Register a drawing, document or model, then upload its first revision.",
  suppliers: "Suppliers, subcontractors, consultants and clients. Orders can only go to approved companies.",
  progress_reports: "Progress claims from site. An activity only moves when a claim is approved.",
  project_risks: "Score probability and impact from 1 to 5. The insights page suggests risks found in the records.",
  transmittals: "List the documents you send. Sending writes down the exact revision and checksum of each file.",
  retention_releases: "Release money that was held back on an approved invoice. It can be paid once the release is approved.",
  model_issues: "Issues found in building models. Import and export them as BCF to exchange them with modelling programs.",
  exchange_rates: "Enter the rate, the date it applies from and where it came from. No rate is ever assumed.",
};
