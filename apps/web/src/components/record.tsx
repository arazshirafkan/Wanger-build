import { useMutation, useQuery } from "@tanstack/react-query";
import { Camera, Download, FileText, Link2, MessageSquare, Pencil, Plus, Trash2, Upload, X } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError, BASE, del, type Detail, get, NetworkError, type Page, post, query, type Rec } from "@/lib/api";
import { date, dateTime, fileSize, money, number } from "@/lib/format";
import { words } from "@/lib/i18n";
import { enqueue, enqueueFile, useQueue } from "@/lib/offline";
import { CHILDREN, columnsOf, recordUrl, SORT } from "@/lib/registers";
import { type ResourceMeta, useWorkspace } from "@/lib/session";
import { toPayload } from "@/lib/values";
import { BidComparison } from "./bids";
import { RecordForm, useRefresh } from "./form";
import { Input, RefInput } from "./inputs";
import { Button, Confirm, Dialog, Empty, errorText, Failed, Field, IconButton, Loading, Notice, Select, Status, Tabs, toast, Scroll } from "./ui";
import { NUMBERS, Value } from "./value";

export const recordKey = (r: ResourceMeta, orgId: string, projectId: string | null, id: string) =>
  [r.offline ? "offline-list" : "record", orgId, r.scope === "org" ? null : projectId, r.name, "one", id];

export function useRecord(resource: ResourceMeta, id: string) {
  const w = useWorkspace();
  const base = `${resource.scope === "org" ? w.orgPath : w.path}/${resource.name}/${id}`;
  return { base, ...useQuery<Detail>({ queryKey: recordKey(resource, w.orgId, w.projectId, id), queryFn: () => get(base) }) };
}
const titleOf = (r: ResourceMeta, rec: Rec, refs: Record<string, string>) => {
  const f = r.fields.find((x) => x.name === r.title);
  return [rec.number ?? rec.code ?? rec.tag, f?.kind === "ref" ? refs[rec[r.title]] : rec[r.title]].filter(Boolean).join(" · ");
};

/** Buttons for the workflow steps the server says are open to this person now. */
export function Actions({ resource, detail }: { resource: ResourceMeta; detail: Detail }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const refresh = useRefresh();
  const [step, setStep] = useState<string | null>(null);
  const [data, setData] = useState<Rec>({});
  const path = `${resource.scope === "org" ? w.orgPath : w.path}/${resource.name}/${detail.record.id}`;
  const run = useMutation({
    mutationFn: async (action: string) => {
      const fields = resource.transitions[action]!.fields;
      const body = Object.fromEntries(Object.keys(fields).map((n) => [n, toPayload(data[n], resource.fields.find((f) => f.name === n)!)]).filter(([, v]) => v !== null));
      try {
        await post(`${path}/actions/${action}`, { version: detail.record.version, data: body });
        toast(t("Status changed to {{status}}", { status: t(words(resource.transitions[action]!.to)) }));
      } catch (e) {
        if (!(e instanceof NetworkError && resource.offline && w.projectId)) throw e;
        await enqueue({ org_id: w.orgId, project_id: w.projectId, resource: resource.name, action: "transition", transition: action, entity_id: detail.record.id,
          payload: body, base_version: detail.record.version, label: `${titleOf(resource, detail.record, detail.refs)}: ${t(words(action))}` });
        toast(t("Saved on this device. It will be sent when you are back online."), "info");
      }
      await refresh();
    },
    onSuccess: () => { setStep(null); setData({}); },
  });
  const current = step ? resource.transitions[step]! : null;
  const fields = current ? Object.entries(current.fields) : [];
  return (
    <>
      {detail.actions.map((a) => {
        const tone = resource.transitions[a]?.tone;
        return <Button key={a} size="sm" kind={tone === "positive" ? "positive" : tone === "negative" || tone === "danger" ? "danger" : "plain"} onClick={() => { run.reset(); setData({ inspected_on: "" }); setStep(a); }}>{t(words(a))}</Button>;
      })}
      <Dialog open={!!current} onClose={() => setStep(null)} title={step ? `${t(words(step))}: ${titleOf(resource, detail.record, detail.refs)}` : ""}
        description={current ? t("The status changes to {{status}}. This is recorded in the activity history.", { status: t(words(current.to)) }) : undefined}
        footer={<><Button onClick={() => setStep(null)}>{t("Go back")}</Button><Button kind="primary" busy={run.isPending} disabled={fields.some(([n, need]) => need && !data[n])} onClick={() => run.mutate(step!)}>{step && t(words(step))}</Button></>}>
        {(fields.length > 0 || run.error) && (
          <div className="space-y-4">
            {fields.map(([n, need]) => {
              const f = resource.fields.find((x) => x.name === n)!;
              return <Field key={n} label={t(words(n))} required={need}>{(p) => <Input {...p} field={f} value={data[n] ?? ""} onChange={(v) => setData({ ...data, [n]: v })} />}</Field>;
            })}
            {run.error && <Notice tone="bad">{errorText(run.error, t)}</Notice>}
          </div>
        )}
      </Dialog>
    </>
  );
}

export function RecordView({ resource, id, onClose, page }: { resource: ResourceMeta; id: string; onClose?: () => void; page?: ReactNode }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const refresh = useRefresh();
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const { data, error, refetch, base } = useRecord(resource, id);
  const waiting = useQueue().ops.filter((o) => o.entity_id === id);
  const remove = async () => {
    setRemoving(false);
    try { await del(base); toast(t("Deleted")); onClose?.(); await refresh(); } catch (e) { toast(errorText(e, t), "bad"); }
  };
  if (!data) {
    return (
      <div>{onClose && <div className="flex justify-end p-2"><IconButton label={t("Close")} onClick={onClose}><X /></IconButton></div>}
        {waiting.length ? <Empty title={t("Waiting to sync")}>{t("This record is stored on this device and has not reached the server yet.")} <Link className="text-blue-2 underline" to={`${w.url}/sync`}>{t("Open the sync centre")}</Link></Empty>
          : error ? <Failed error={error} retry={() => void refetch()} /> : <Loading />}
      </div>
    );
  }
  const { record, refs } = data;
  const children = (CHILDREN[resource.name] ?? []).filter(([n]) => w.meta.resources[n] && w.can(`${w.meta.resources[n]!.area}.read`));
  const details = (
    <div className="px-5 py-4">
      {waiting.length > 0 && <Notice tone="warn" className="mb-4">{t("This record has changes that have not reached the server yet.")} <Link className="underline" to={`${w.url}/sync`}>{t("Open the sync centre")}</Link></Notice>}
      <Facts resource={resource} record={record} refs={refs} />
    </div>
  );
  const project = resource.scope === "project";
  return (
    <>
      <div className="flex items-start gap-2 border-b px-5 py-3.5">
        <div className="min-w-0 flex-1">
          <p className="cap">{t(resource.label)}</p>
          <h2 className="text-lg leading-6"><bdi>{titleOf(resource, record, refs)}</bdi></h2>
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            {record.status && <Status value={record.status} />}
            {!editing && <Actions resource={resource} detail={data} />}
          </div>
        </div>
        {data.can_edit && !editing && <Button size="sm" onClick={() => setEditing(true)}><Pencil />{t("Edit")}</Button>}
        {data.can_delete && !editing && <IconButton label={t("Delete")} onClick={() => setRemoving(true)}><Trash2 /></IconButton>}
        {onClose && <IconButton label={t("Close")} onClick={onClose}><X /></IconButton>}
      </div>
      {editing ? <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4"><RecordForm key={record.version} resource={resource} record={record} refs={refs} onDone={() => setEditing(false)} onCancel={() => setEditing(false)} /></div> : (
        <Tabs key={id} tabs={[
          { value: "details", label: t("Details"), content: <>{page}{details}</> },
          ...(resource.name === "documents" ? [{ value: "revisions", label: t("Revisions"), content: <Revisions documentId={id} /> }] : []),
          ...(resource.name === "purchase_orders" ? [{ value: "match", label: t("Order, receipt, invoice"), content: <Matching orderId={id} /> }] : []),
          ...(resource.name === "contracts" ? [{ value: "statement", label: t("Statement"), content: <Statement contractId={id} /> }] : []),
          ...(resource.name === "model_issues" ? [{ value: "model", label: t("From the model"), content: <ModelTopic data={record.bcf} guid={record.guid} /> }] : []),
          ...(resource.name === "rfqs" ? [{ value: "bids", label: t("Compare offers"), content: <BidComparison rfqId={id} /> }] : []),
          ...children.map(([n, fk]) => ({ value: n, label: t(words(n)), content: <Children resource={w.meta.resources[n]!} filter={{ [fk]: id }} parentStatus={record.status} /> })),
          ...(project ? [
            { value: "files", label: t("Files"), content: <Files type={resource.name} id={id} locked={!!resource.editable_states && !resource.editable_states.includes(record.status)} canWrite={w.can(resource.write)} /> },
            { value: "related", label: t("Related"), content: <Related type={resource.name} id={id} canWrite={w.can(resource.write)} /> },
            { value: "activity", label: t("Activity"), content: <Activity type={resource.name} id={id} /> },
          ] : []),
        ]} />
      )}
      <Confirm open={removing} danger title={t("Delete this record?")} body={t("It disappears from the register. The audit log keeps a trace of it.")} action={t("Delete")} onConfirm={() => void remove()} onClose={() => setRemoving(false)} />
    </>
  );
}

function Facts({ resource, record, refs }: { resource: ResourceMeta; record: Rec; refs: Record<string, string> }) {
  const { t } = useTranslation();
  const shown = resource.fields.filter((f) => f.name !== "status" && f.name !== "bcf" && f.name !== "guid" && record[f.name] !== null && record[f.name] !== "" && !(f.kind === "json" && !Object.keys(record[f.name] ?? {}).length) && !(Array.isArray(record[f.name]) && !record[f.name].length));
  return (
    <>
      <dl className="grid gap-x-6 gap-y-3.5 sm:grid-cols-2">
        {shown.map((f) => (
          <div key={f.name} className={f.kind === "longtext" ? "sm:col-span-2" : ""}><dt className="cap">{t(words(f.name))}</dt><dd className="mt-0.5"><Value name={f.name} record={record} fields={resource.fields} refs={refs} link /></dd></div>
        ))}
        <div><dt className="cap">{t("Created")}</dt><dd className="mt-0.5">{dateTime(record.created_at)}{refs[record.created_by_id] && <>, <bdi>{refs[record.created_by_id]}</bdi></>}</dd></div>
      </dl>
      {Object.entries(resource.lines).map(([name, cols]) => !!record[name]?.length && (
        <Scroll key={name} className="mt-6">
          <h3 className="mb-1.5">{t({ lines: "Items", items: "Checklist items", suppliers: "Invited companies", assessments: "Risk assessments" }[name] ?? words(name))}</h3>
          <table className="w-full border-t border-ink text-[13px]">
            <thead><tr>{cols.map((c) => <th key={c.name} scope="col" className={`cap px-2 py-1.5 first:ps-0 ${NUMBERS.includes(c.kind) ? "text-end" : "text-start"}`}>{t(words(c.name))}</th>)}</tr></thead>
            <tbody>{record[name].map((row: Rec) => <tr key={row.id} className="border-t align-top">{cols.map((c) => (
              <td key={c.name} className={`px-2 py-1.5 first:ps-0 ${NUMBERS.includes(c.kind) ? "text-end" : ""}`}>{c.name === "result" && c.kind === "enum" && row.result ? <Status value={{ pass: "passed", fail: "failed" }[row.result as string] ?? row.result} /> : <Value name={c.name} record={{ currency: record.currency, ...row }} fields={cols} refs={refs} />}</td>
            ))}</tr>)}</tbody>
          </table>
        </Scroll>
      ))}
    </>
  );
}

/** A small register inside another record, already filtered to it. */
export function Children({ resource, filter, parentStatus }: { resource: ResourceMeta; filter: Record<string, string>; parentStatus?: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [adding, setAdding] = useState(false);
  const base = resource.scope === "org" ? w.orgPath : w.path;
  const q = useQuery<Page>({
    queryKey: [resource.offline ? "offline-list" : "list", w.orgId, w.projectId, resource.name, filter],
    queryFn: () => get(`${base}/${resource.name}${query({ ...filter, page_size: 100, sort: SORT[resource.name] })}`),
  });
  const cols = columnsOf(resource).filter((c) => !(c in filter)).slice(0, 6);
  const canAdd = resource.operations.includes("create") && w.can(resource.write) && !(resource.name === "budget_lines" && parentStatus !== "draft");
  return (
    <div className="px-5 py-4">
      {canAdd && <Button size="sm" className="mb-3" onClick={() => setAdding(true)}><Plus />{t("New: {{name}}", { name: t(resource.label) })}</Button>}
      {q.error ? <Failed error={q.error} retry={() => void q.refetch()} /> : !q.data ? <Loading rows={3} /> : !q.data.items.length ? <p className="py-4 text-soft">{t("Nothing recorded here yet.")}</p> : resource.name === "rfi_responses" ? (
        <ul className="divide-y">{q.data.items.map((r) => (
          <li key={r.id} className="py-3"><p className="cap"><bdi>{q.data!.refs[r.created_by_id]}</bdi>, {dateTime(r.created_at)}{r.is_official && <strong className="ms-2 text-good">{t("Official answer")}</strong>}</p><p className="mt-1 whitespace-pre-wrap" dir="auto">{r.body}</p></li>
        ))}</ul>
      ) : (
        <Scroll><table className="w-full text-[13px]">
          <thead><tr>{cols.map((c) => <th key={c} scope="col" className="cap border-b border-ink px-2 py-1.5 text-start first:ps-0">{t(words(c))}</th>)}</tr></thead>
          <tbody>{q.data.items.map((r) => <tr key={r.id} className="border-b">{cols.map((c, i) => (
            <td key={c} className="px-2 py-2 first:ps-0">{i === 0 ? <Link className="text-blue-2 underline-offset-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, resource.name, r.id, resource.scope)}><Value name={c} record={r} fields={resource.fields} refs={q.data!.refs} /></Link> : <Value name={c} record={r} fields={resource.fields} refs={q.data!.refs} />}</td>
          ))}</tr>)}</tbody>
        </table></Scroll>
      )}
      <Dialog wide open={adding} onClose={() => setAdding(false)} title={t("New: {{name}}", { name: t(resource.label) })}><RecordForm resource={resource} preset={filter} onDone={() => setAdding(false)} onCancel={() => setAdding(false)} /></Dialog>
    </div>
  );
}

function Matching({ orderId }: { orderId: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec[]>({ queryKey: ["match", orderId], queryFn: () => get(`${w.path}/purchase_orders/${orderId}/match`) });
  if (!q.data) return q.error ? <Failed error={q.error} /> : <Loading rows={3} />;
  const cols = ["ordered_quantity", "received_quantity", "short_quantity"], amounts = ["ordered", "received", "invoiced"];
  const f = [...cols.map((name) => ({ name, kind: "quantity" })), ...amounts.map((name) => ({ name, kind: "money" }))] as any;
  return (
    <Scroll className="px-5 py-4">
      <p className="mb-3 text-soft">{t("Each line compares what was ordered, what the site accepted and what was invoiced. Amounts are before tax.")}</p>
      <table className="w-full text-[13px]"><thead><tr><th scope="col" className="cap border-b border-ink py-1.5 text-start">{t("Description")}</th>
        {cols.map((c) => <th key={c} scope="col" className="cap border-b border-ink px-2 text-end">{t(words(c))}</th>)}{amounts.map((c) => <th key={c} scope="col" className="cap border-b border-ink px-2 text-end">{t(`${words(c)} value`)}</th>)}<th scope="col" className="cap border-b border-ink ps-2 text-start">{t("Status")}</th></tr></thead>
        <tbody>{q.data.map((r) => <tr key={r.line_id} className="border-b"><td className="py-2"><bdi>{r.description}</bdi> ({r.unit})</td>{[...cols, ...amounts].map((c) => <td key={c} className="px-2 text-end"><Value name={c} record={r} fields={f} refs={{}} /></td>)}<td className="ps-2"><Status value={r.status} /></td></tr>)}</tbody></table>
    </Scroll>
  );
}

/** What a contract is worth now, and how much of it is billed, held and paid. */
function Statement({ contractId }: { contractId: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec>({ queryKey: ["statement", contractId], queryFn: () => get(`${w.path}/contracts/${contractId}/statement`) });
  if (!q.data) return q.error ? <Failed error={q.error} /> : <Loading rows={6} />;
  const s = q.data, late = Number(s.billed) > Number(s.revised);
  const row = (label: string, value: string, strong = false) => <div key={label} className={`flex justify-between gap-4 border-b py-2 ${strong ? "font-semibold" : ""}`}><dt>{t(label)}</dt><dd className="num whitespace-nowrap">{money(value, s.currency)}</dd></div>;
  return (
    <div className="space-y-5 px-5 py-4">
      {late && <Notice tone="bad">{t("This contract is billed beyond its value.")}</Notice>}
      {s.invoices_in_other_currencies > 0 && <Notice tone="warn">{t("{{n}} invoices in another currency are not included.", { n: number(s.invoices_in_other_currencies) })}</Notice>}
      <dl>{row("Original value", s.original)}{row("Approved changes", s.approved_changes)}{row("Current value", s.revised, true)}{Number(s.pending_changes) !== 0 && row("Changes waiting for a decision", s.pending_changes)}</dl>
      <dl>{row("Billed before tax", s.billed)}{row("Left to bill", s.to_bill, true)}</dl>
      <dl>{row("Tax", s.tax)}{row("Paid", s.paid)}{row("Retention held", s.retention_held)}{row("Can be paid now", s.payable_now, true)}</dl>
      {s.end_date && <p className="text-soft">{s.approved_days ? t("Approved changes add {{days}} calendar days: from {{from}} to {{to}}, if the contract allows it.", { days: number(s.approved_days), from: date(s.end_date), to: date(s.revised_end_date) }) : t("Ends on {{date}}.", { date: date(s.end_date) })}</p>}
    </div>
  );
}

/** What another program said about a model issue. Comments written here are on the activity tab. */
function ModelTopic({ data, guid }: { data: Rec; guid: string }) {
  const { t } = useTranslation();
  const facts: [string, ReactNode][] = [["Author", data.author], ["Created", data.created && dateTime(data.created)], ["Assigned to", data.assigned_to], ["Labels", data.labels?.join(", ")], ["Identifier", <code key="g" dir="ltr">{guid}</code>]];
  return (
    <div className="space-y-5 px-5 py-4">
      <dl className="grid gap-3 sm:grid-cols-2">{facts.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt className="cap">{t(k)}</dt><dd className="[overflow-wrap:anywhere]"><bdi>{v}</bdi></dd></div>)}</dl>
      {data.elements?.length > 0 && <div><h3>{t("Model elements (IFC GlobalId)")}</h3><p dir="ltr" className="mt-1 font-mono text-[13px] [overflow-wrap:anywhere]">{data.elements.join("  ")}</p></div>}
      <div><h3 className="mb-2">{t("Comments from the file")}</h3>{!data.comments?.length ? <p className="text-soft">{t("Nothing recorded here yet.")}</p> : data.comments.map((c: Rec, i: number) => <div key={i} className="mb-3 border-s-2 border-rule ps-3"><p className="cap"><bdi>{c.author ?? "–"}</bdi>{c.date && <>, {dateTime(c.date)}</>}</p><p className="whitespace-pre-wrap" dir="auto">{c.text}</p></div>)}</div>
    </div>
  );
}

function Revisions({ documentId }: { documentId: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const refresh = useRefresh();
  const res = w.meta.resources.document_revisions!;
  const [label, setLabel] = useState(""), [note, setNote] = useState(""), [file, setFile] = useState<File | null>(null);
  const [viewing, setViewing] = useState<Rec | null>(null);
  const q = useQuery<Page>({ queryKey: ["list", w.orgId, w.projectId, "document_revisions", documentId], queryFn: () => get(`${w.path}/document_revisions${query({ document_id: documentId, sort: "-created_at" })}`) });
  const send = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.set("label", label); if (note) form.set("change_note", note); form.set("file", file!);
      return post(`${w.path}/documents/${documentId}/revisions`, form);
    },
    onSuccess: async () => { setLabel(""); setNote(""); setFile(null); toast(t("Revision uploaded. It becomes current when it is approved.")); await refresh(); },
  });
  return (
    <div className="space-y-5 px-5 py-4">
      {w.can("documents.write") && (
        <form className="grid gap-3 rounded-[3px] border p-3 sm:grid-cols-[8rem_1fr]" onSubmit={(e) => { e.preventDefault(); send.mutate(); }}>
          <Field label={t("Revision")} required>{(p) => <input {...p} className="field" value={label} maxLength={20} onChange={(e) => setLabel(e.target.value)} />}</Field>
          <Field label={t("File")} required>{(p) => <input {...p} type="file" key={file ? "f" : "n"} className="field" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}</Field>
          <Field label={t("What changed")} className="sm:col-span-2">{(p) => <input {...p} className="field" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          {file && <p className="text-soft sm:col-span-2"><bdi>{file.name}</bdi>, {fileSize(file.size)}</p>}
          {send.error && <Notice tone="bad" className="sm:col-span-2">{errorText(send.error, t)}</Notice>}
          <div className="sm:col-span-2"><Button type="submit" kind="primary" size="sm" disabled={!label.trim() || !file} busy={send.isPending}><Upload />{t("Upload revision")}</Button></div>
        </form>
      )}
      {!q.data ? <Loading rows={3} /> : !q.data.items.length ? <p className="text-soft">{t("No file has been uploaded for this document yet.")}</p> : (
        <ul className="divide-y border-y">{q.data.items.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
            <span className="grid h-10 min-w-10 place-items-center border border-ink px-1 font-semibold">{r.label}</span>
            <span className="min-w-0 flex-1"><Status value={r.status} /><span className="mt-0.5 block text-soft"><bdi>{r.file_name}</bdi>, {fileSize(r.size_bytes)}, {dateTime(r.created_at)}</span>{r.change_note && <span className="block" dir="auto">{r.change_note}</span>}</span>
            {["application/pdf", "image/png", "image/jpeg"].includes(r.content_type) && <Button size="sm" onClick={() => setViewing(r)}><FileText />{t("View")}</Button>}
            <a className="inline-flex items-center gap-1.5 text-blue-2 hover:underline" href={`${BASE}${w.path}/document_revisions/${r.id}/file`}><Download className="size-4" aria-hidden />{t("Download")}</a>
            <RevisionActions id={r.id} res={res} />
            {r.file_metadata && Object.keys(r.file_metadata).length > 0 && <ModelFacts data={r.file_metadata} />}
          </li>
        ))}</ul>
      )}
      <Dialog wide open={!!viewing} onClose={() => setViewing(null)} title={viewing ? `${t("Revision")} ${viewing.label}` : ""}>
        {viewing && <>
          {viewing.status !== "approved" && <Notice tone="warn" className="mb-3">{t("This revision is {{status}}. Do not build from it.", { status: t(words(viewing.status)).toLowerCase() })}</Notice>}
          {viewing.content_type === "application/pdf" ? <iframe title={viewing.file_name} className="h-[65dvh] w-full border" src={`${BASE}${w.path}/document_revisions/${viewing.id}/file?inline=true`} />
            : <img alt={viewing.file_name} className="mx-auto max-h-[65dvh]" src={`${BASE}${w.path}/document_revisions/${viewing.id}/file?inline=true`} />}
        </>}
      </Dialog>
    </div>
  );
}
function RevisionActions({ id, res }: { id: string; res: ResourceMeta }) {
  const { data } = useRecord(res, id);
  return data?.actions.length ? <Actions resource={res} detail={data} /> : null;
}
/** Facts read from the file itself, for example the schema and element counts of an IFC model. */
function ModelFacts({ data }: { data: Rec }) {
  const { t } = useTranslation();
  const show = (v: any): string => (v && typeof v === "object" ? Object.entries(v).map(([k, x]) => `${k}: ${show(x)}`).join(", ") : String(v));
  return <dl className="w-full space-y-1 bg-ground px-3 py-2 text-[13px]">{Object.entries(data).slice(0, 12).map(([k, v]) => <div key={k} className="flex gap-2"><dt className="shrink-0 text-soft">{t(words(k))}</dt><dd className="[overflow-wrap:anywhere]" dir="ltr">{show(v)}</dd></div>)}</dl>;
}

/** Shrinks camera photos before upload; site connections are slow and originals are often above 5 MB. */
export async function shrink(file: File): Promise<File> {
  if (!/^image\/(jpeg|png)$/.test(file.type) || file.size < 700_000) return file;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const k = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = bitmap.width * k; canvas.height = bitmap.height * k;
    canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, "image/jpeg", 0.85));
    return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, ".jpg"), { type: "image/jpeg" }) : file;
  } catch { return file; }
}
function Files({ type, id, locked, canWrite }: { type: string; id: string; locked: boolean; canWrite: boolean }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const input = useRef<HTMLInputElement>(null), camera = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const waiting = useQueue().files.filter((f) => f.entity_id === id);
  const q = useQuery<Rec[]>({ queryKey: ["attachments", w.projectId, id, waiting.length], queryFn: () => get(`${w.path}/attachments${query({ entity_type: type, entity_id: id })}`) });
  const add = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    for (const f of Array.from(files)) {
      const ready = await shrink(f);
      await enqueueFile({ org_id: w.orgId, project_id: w.projectId!, entity_type: type, entity_id: id, name: ready.name, blob: ready });
    }
    setBusy(false);
  };
  return (
    <div className="px-5 py-4">
      {canWrite && !locked && (
        <div className="mb-4 flex flex-wrap gap-2">
          <input ref={input} type="file" multiple hidden onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
          <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
          <Button size="sm" busy={busy} onClick={() => input.current?.click()}><Upload />{t("Add files")}</Button>
          <Button size="sm" busy={busy} onClick={() => camera.current?.click()}><Camera />{t("Take a photo")}</Button>
        </div>
      )}
      {locked && <p className="mb-3 text-soft">{t("Files are locked because of the status of this record.")}</p>}
      {waiting.map((f) => <Notice key={f.id} tone={f.state === "rejected" ? "bad" : "warn"} className="mb-2"><bdi>{f.name}</bdi>: {f.state === "rejected" ? f.error : t("Waiting to sync")}</Notice>)}
      {q.error ? <Failed error={q.error} /> : !q.data ? <Loading rows={2} /> : !q.data.length ? !waiting.length && <p className="text-soft">{t("No files attached yet.")}</p> : (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">{q.data.map((f) => {
          const href = `${BASE}${w.path}/attachments/${f.id}/file`;
          return (
            <li key={f.id} className="min-w-0 border">
              {/^image\/(png|jpeg|webp)$/.test(f.content_type) ? <a href={`${href}?inline=true`} target="_blank" rel="noreferrer"><img loading="lazy" src={`${href}?inline=true`} alt={f.caption ?? f.file_name} className="h-28 w-full object-cover" /></a> : <span className="grid h-28 place-items-center bg-ground"><FileText className="size-8 text-soft" aria-hidden /></span>}
              <span className="flex items-center gap-1 p-2"><a href={href} className="min-w-0 flex-1 truncate text-blue-2 hover:underline"><bdi>{f.file_name}</bdi></a>{canWrite && !locked && <button type="button" aria-label={t("Remove {{name}}", { name: f.file_name })} onClick={() => setRemoving(f.id)} className="p-1 text-soft hover:text-bad"><Trash2 className="size-4" /></button>}</span>
            </li>
          );
        })}</ul>
      )}
      <Confirm open={!!removing} danger title={t("Remove this file?")} body={t("The removal is recorded in the activity history.")} action={t("Remove")} onClose={() => setRemoving(null)}
        onConfirm={() => { void del(`${w.path}/attachments/${removing}`).then(() => q.refetch(), (e) => toast(errorText(e, t), "bad")); setRemoving(null); }} />
    </div>
  );
}

const RELATIONS = ["relates_to", "evidence", "causes", "supersedes"];
export function Related({ type, id, canWrite }: { type: string; id: string; canWrite: boolean }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [adding, setAdding] = useState(false);
  const [target, setTarget] = useState({ type: "rfis", id: "", relation: "relates_to" });
  const q = useQuery<Rec>({ queryKey: ["graph", w.projectId, type, id], queryFn: () => get(`${w.path}/graph/${type}/${id}`) });
  const linkable = Object.values(w.meta.resources).filter((r) => r.scope === "project" && w.can(`${r.area}.read`) && !["comments", "rfi_responses", "estimate_lines", "activity_dependencies"].includes(r.name));
  const add = useMutation({
    mutationFn: () => post(`${w.path}/links`, { source_type: type, source_id: id, target_type: target.type, target_id: target.id, relation: target.relation }),
    onSuccess: () => { setAdding(false); setTarget({ ...target, id: "" }); void q.refetch(); },
  });
  return (
    <div className="px-5 py-4">
      {canWrite && <Button size="sm" className="mb-3" onClick={() => setAdding(true)}><Link2 />{t("Link a record")}</Button>}
      {!q.data ? q.error ? <Failed error={q.error} /> : <Loading rows={3} /> : !q.data.edges.length ? <p className="text-soft">{t("Nothing is connected to this record yet.")}</p> : (
        <ul className="divide-y border-y">{q.data.edges.map((e: Rec, i: number) => (
          <li key={i} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
            <span className="w-40 shrink-0 text-soft">{t(words(e.relation))}{e.direction === "in" && ` (${t("incoming")})`}</span>
            <span className="min-w-0 flex-1"><span className="cap me-2">{t(w.meta.resources[e.node.type]?.label ?? words(e.node.type))}</span><Link className="text-blue-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, e.node.type, e.node.id, w.meta.resources[e.node.type]?.scope)}><bdi>{e.node.label}</bdi></Link></span>
            {e.node.status && <Status value={e.node.status} />}
            {e.link_id && canWrite && <IconButton label={t("Remove link")} onClick={() => void del(`${w.path}/links/${e.link_id}`).then(() => q.refetch(), (x) => toast(errorText(x, t), "bad"))}><X /></IconButton>}
          </li>
        ))}</ul>
      )}
      <Dialog open={adding} onClose={() => setAdding(false)} title={t("Link a record")} footer={<><Button onClick={() => setAdding(false)}>{t("Cancel")}</Button><Button kind="primary" disabled={!target.id} busy={add.isPending} onClick={() => add.mutate()}>{t("Link")}</Button></>}>
        <div className="space-y-4">
          <Field label={t("Relation")}>{(p) => <Select {...p} value={target.relation} onChange={(e) => setTarget({ ...target, relation: e.target.value })} options={RELATIONS.map((r) => ({ value: r, label: t(words(r)) }))} />}</Field>
          <Field label={t("Register")}>{(p) => <Select {...p} value={target.type} onChange={(e) => setTarget({ ...target, type: e.target.value, id: "" })} options={linkable.map((r) => ({ value: r.name, label: t(words(r.name)) }))} />}</Field>
          <Field label={t("Record")}>{(p) => <RefInput {...p} key={target.type} table={target.type} value={target.id} onChange={(v) => setTarget({ ...target, id: v })} />}</Field>
          {add.error && <Notice tone="bad">{errorText(add.error, t)}</Notice>}
        </div>
      </Dialog>
    </div>
  );
}

export function HistoryList({ items }: { items: Rec[] }) {
  const { t } = useTranslation();
  const show = (v: any) => (v === null || v === "None" || v === "null" ? "–" : typeof v === "object" ? "…" : String(v).slice(0, 120));
  return (
    <ul className="divide-y">{items.map((h) => (
      <li key={h.id} className="py-2.5">
        <p><strong className="font-medium"><bdi>{h.actor ?? t("System")}</bdi></strong> {t(words(h.action)).toLowerCase()} <span className="text-soft">{t(words(h.entity_type))}</span> <bdi>{h.label}</bdi></p>
        <p className="cap mt-0.5">{dateTime(h.created_at)}</p>
        {Object.entries(h.changes ?? {}).slice(0, 8).map(([k, v]) => <p key={k} className="text-[13px] text-soft">{t(words(k))}: {Array.isArray(v) ? <><bdi>{show(v[0])}</bdi> {t("to")} <bdi className="text-ink">{show(v[1])}</bdi></> : <bdi>{show(v)}</bdi>}</p>)}
      </li>
    ))}</ul>
  );
}
function Activity({ type, id }: { type: string; id: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [body, setBody] = useState("");
  const history = useQuery<Rec>({ queryKey: ["history", id], queryFn: () => get(`${w.path}/history${query({ entity_id: id })}`) });
  const comments = useQuery<Page>({ queryKey: ["comments", id], queryFn: () => get(`${w.path}/comments${query({ entity_type: type, entity_id: id, sort: "created_at", page_size: 100 })}`) });
  const send = useMutation({ mutationFn: () => post(`${w.path}/comments`, { entity_type: type, entity_id: id, body }), onSuccess: () => { setBody(""); void comments.refetch(); }, onError: (e) => toast(errorText(e, t), "bad") });
  return (
    <div className="px-5 py-4">
      <h3 className="mb-2">{t("Comments")}</h3>
      {comments.data?.items.map((c) => <div key={c.id} className="mb-3 border-s-2 border-rule ps-3"><p className="cap"><bdi>{comments.data.refs[c.created_by_id]}</bdi>, {dateTime(c.created_at)}</p><p className="whitespace-pre-wrap" dir="auto">{c.body}</p></div>)}
      <form className="mb-6 flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (body.trim()) send.mutate(); }}>
        <Field label={t("Add a comment")} className="flex-1">{(p) => <textarea {...p} rows={2} className="field" value={body} onChange={(e) => setBody(e.target.value)} />}</Field>
        <Button type="submit" disabled={!body.trim()} busy={send.isPending}><MessageSquare />{t("Send")}</Button>
      </form>
      <h3>{t("History")}</h3>
      {history.data ? <HistoryList items={history.data.items} /> : history.error instanceof ApiError ? <Failed error={history.error} /> : <Loading rows={3} />}
    </div>
  );
}
