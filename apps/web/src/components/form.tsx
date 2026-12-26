import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, useFieldArray, useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { useBlocker } from "react-router";
import { ApiError, type Detail, get, NetworkError, patch, post, type Rec } from "@/lib/api";
import { quantity, today } from "@/lib/format";
import { words } from "@/lib/i18n";
import { enqueue } from "@/lib/offline";
import { type FieldMeta, type ResourceMeta, useWorkspace } from "@/lib/session";
import { schemaFor, toDecimal, toPayload } from "@/lib/values";
import { Input, RefInput } from "./inputs";
import { Button, cn, Confirm, errorText, Field, Notice, toast, useDebounced } from "./ui";

export interface FormResult { id: string; queued: boolean }

/** Refresh everything a change can touch. Schedules, costs and insights all depend on other registers. */
export function useRefresh() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ predicate: (q) => !["meta", "me", "timezones"].includes(String(q.queryKey[0])) });
}

function initial(fields: FieldMeta[], record: Rec | undefined, preset: Rec, org: Rec, project: Rec | null): Rec {
  const out: Rec = {};
  for (const f of fields) {
    let v = record ? record[f.name] : preset[f.name] ?? f.default;
    if (!record && v == null) {
      if (f.kind === "currency") v = project?.currency ?? org.currency;
      else if (f.kind === "date" && f.required && f.name !== "target_finish") v = today();
      else if (f.kind === "datetime" && f.required) v = new Date().toISOString();
    }
    out[f.name] = v ?? (f.kind === "boolean" ? false : "");
  }
  return out;
}
const NARROW = ["date", "datetime", "enum", "integer", "number", "money", "quantity", "percent", "currency", "unit", "boolean", "email", "ref"];

export function RecordForm({ resource, record, refs = {}, preset = {}, onDone, onCancel }: {
  resource: ResourceMeta; record?: Rec; refs?: Record<string, string>; preset?: Rec; onDone: (r: FormResult) => void; onCancel: () => void;
}) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const refresh = useRefresh();
  const [newId] = useState(() => crypto.randomUUID()); // one id per form, so sending twice cannot create two records
  const fields = useMemo(() => resource.fields.filter((f) => !f.readonly && f.kind !== "json" && f.name !== "insight_key" && !(resource.name === "comments")), [resource]);
  const json = resource.fields.find((f) => f.kind === "json" && !f.readonly);
  const start = useMemo(() => {
    const values = initial(fields, record, preset, w.org, w.project);
    if (json) values[json.name] = record?.[json.name] ?? preset[json.name] ?? {};
    for (const [name, cols] of Object.entries(resource.lines)) {
      const rows = record?.[name] ?? preset[name] ?? [];
      values[name] = rows.map((r: Rec) => ({ rid: r.id ?? "", ...Object.fromEntries(cols.map((c) => [c.name, r[c.name] ?? (c.kind === "boolean" ? false : "")])) }));
    }
    return values;
    // The form keeps the version it was opened with; a newer one is reported on save instead of silently replacing input.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const form = useForm<Rec>({ defaultValues: start, resolver: zodResolver(schemaFor(fields, resource.lines) as any) as any });
  const { errors, isDirty, isSubmitting } = form.formState;
  const [problem, setProblem] = useState<unknown>(null);
  const done = useRef(false);
  const blocker = useBlocker(() => isDirty && !done.current);
  const visible = fields.filter((f) => !(f.name in preset && f.kind === "ref" && !record));

  async function save(values: Rec) {
    setProblem(null);
    const body: Rec = {};
    for (const f of fields) {
      const v = toPayload(values[f.name], f);
      // On create, empty optional fields are left out so the server's own defaults apply.
      if (record ? JSON.stringify(v) !== JSON.stringify(toPayload(start[f.name], f)) : v !== null) body[f.name] = v;
    }
    if (json && (record || Object.keys(values[json.name] ?? {}).length)) body[json.name] = values[json.name];
    for (const [name, cols] of Object.entries(resource.lines)) {
      if (record && JSON.stringify(values[name]) === JSON.stringify(start[name])) continue;
      body[name] = (values[name] ?? []).map((row: Rec) => ({
        ...(row.rid ? { id: row.rid } : {}),
        ...Object.fromEntries(cols.filter((c) => !c.readonly).map((c) => [c.name, toPayload(row[c.name], c)]).filter(([, v]) => row.rid || v !== null)),
      }));
    }
    const base = resource.scope === "org" ? w.orgPath : w.path, path = `${base}/${resource.name}`;
    try {
      const out = record ? await patch<Detail>(`${path}/${record.id}`, { ...body, version: record.version }) : await post<Detail>(path, { ...body, id: newId });
      done.current = true;
      toast(record ? t("Saved") : t("{{record}} created", { record: out.record.number ?? out.record[resource.title] ?? t("Record") }));
      await refresh();
      onDone({ id: out.record.id, queued: false });
    } catch (e) {
      if (e instanceof NetworkError && resource.offline && w.projectId) {
        await enqueue({
          org_id: w.orgId, project_id: w.projectId, resource: resource.name, action: record ? "update" : "create", entity_id: record?.id ?? newId,
          payload: body, base_version: record?.version ?? null, label: String(values[resource.title] || values.description || t(words(resource.name))),
        });
        done.current = true;
        toast(t("Saved on this device. It will be sent when you are back online."), "info");
        onDone({ id: record?.id ?? newId, queued: true });
        return;
      }
      if (e instanceof ApiError) {
        if (e.code === "duplicate_id" && !record) { done.current = true; await refresh(); onDone({ id: newId, queued: false }); return; }
        for (const [k, message] of Object.entries(e.fields)) form.setError(k as any, { message });
      }
      setProblem(e);
    }
  }
  const orders = useQuery({
    queryKey: ["open-orders", w.orgId, w.projectId], enabled: resource.name === "goods_receipts",
    queryFn: async () => (await get<Rec[]>(`${w.path}/open-orders`)).map((o) => ({ value: o.id, label: o.label })),
  });
  const message = (e: any) => (e?.message ? t(String(e.message)) : undefined);
  return (
    <form noValidate onSubmit={(e) => void form.handleSubmit(save)(e)} className="space-y-5">
      <div className="grid gap-x-4 gap-y-4 sm:grid-cols-2">
        {visible.map((f) => (
          <Field key={f.name} label={t(words(f.name))} required={f.required} error={message(errors[f.name])} className={cn(!NARROW.includes(f.kind) && "sm:col-span-2")}
            hint={f.kind === "datetime" ? t("Project time") : undefined}>
            {(p) => <Controller control={form.control} name={f.name} render={({ field }) => (
              <Input {...p} field={f} value={field.value} onChange={field.onChange} refLabel={refs[field.value]}
                options={resource.name === "goods_receipts" && f.name === "purchase_order_id" ? orders.data ?? [] : undefined} />
            )} />}
          </Field>
        ))}
      </div>
      {resource.name === "estimate_lines" && <Formula form={form} />}
      {Object.entries(resource.lines).map(([name, cols]) => <Lines key={name} form={form} name={name} columns={cols.filter((c) => !c.readonly)} refs={refs} resource={resource.name} errors={errors} />)}
      {problem !== null && (
        <Notice tone="bad">
          {errorText(problem, t)}
          {problem instanceof ApiError && problem.code === "version_conflict" && <p className="mt-1">{t("Copy anything you need, close this form and open the record again to see the latest version.")}</p>}
          {problem instanceof ApiError && Array.isArray(problem.details) && <ul className="mt-1 list-disc ps-5">{problem.details.slice(0, 6).map((d: any, i: number) => <li key={i}>{t(words(String(d.field).split(".").at(-1)!))}: {t(d.message)}</li>)}</ul>}
        </Notice>
      )}
      <div className="sticky bottom-0 -mx-5 -mb-4 flex justify-end gap-2 border-t bg-sheet px-5 py-3">
        <Button onClick={onCancel}>{t("Cancel")}</Button>
        <Button kind="primary" type="submit" busy={isSubmitting}>{record ? t("Save changes") : t("Create")}</Button>
      </div>
      <Confirm open={blocker.state === "blocked"} danger title={t("Leave without saving?")} body={t("The changes in this form have not been saved.")} action={t("Discard changes")}
        onConfirm={() => blocker.proceed?.()} onClose={() => blocker.reset?.()} />
    </form>
  );
}

const LINE_LABEL: Record<string, string> = {
  lines: "Items", workforce: "Workforce", equipment: "Equipment", materials: "Materials used", parties: "Parties", items: "Checklist items",
  suppliers: "Invited companies", measurements: "Measurements", assessments: "Risk assessments",
};
function Lines({ form, name, columns, refs, resource, errors }: { form: any; name: string; columns: FieldMeta[]; refs: Record<string, string>; resource: string; errors: any }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const { fields, append, remove, replace } = useFieldArray({ control: form.control, name });
  // Lines that point into a parent document (an order or an RFQ) choose from that document's own lines.
  const parentField = { goods_receipts: "purchase_order_id", invoices: "purchase_order_id", quotations: "rfq_id" }[resource];
  const parent = useWatch({ control: form.control, name: parentField ?? "__none" }) as string | undefined;
  const source = useQuery<Rec[]>({
    queryKey: ["parent-lines", resource, parent], enabled: !!parent && !!parentField && name === "lines",
    queryFn: async () => resource === "goods_receipts" ? get(`${w.path}/purchase_orders/${parent}/receivable`)
      : (await get<Detail>(`${w.path}/${resource === "invoices" ? "purchase_orders" : "rfqs"}/${parent}`)).record.lines,
  });
  const options = (source.data ?? []).map((l) => ({ value: l.id, label: `${l.description} (${quantity(l.open ?? l.quantity)} ${l.unit})` }));
  function fill() {
    replace((source.data ?? []).filter((l) => l.open === undefined || Number(l.open) > 0).map((l) => ({
      rid: "", ...Object.fromEntries(columns.map((c) => [c.name, c.kind === "boolean" ? false : ""])),
      ...(resource === "goods_receipts" ? { purchase_order_line_id: l.id, accepted_quantity: l.open } : resource === "quotations" ? { rfq_line_id: l.id }
        : { purchase_order_line_id: l.id, description: l.description, budget_line_id: l.budget_line_id ?? "", tax_percent: l.tax_percent ?? "" }),
    })));
  }
  return (
    <fieldset className="min-w-0 rounded-[3px] border">
      <legend className="ms-3 px-1 font-medium">{t(LINE_LABEL[name] ?? words(name))}</legend>
      <div className="divide-y">
        {fields.map((row, i) => (
          <div key={row.id} className="grid grid-cols-2 gap-3 p-3 sm:grid-cols-4">
            {columns.map((c) => (
              <Field key={c.name} label={t(words(c.name))} required={c.required} error={errors[name]?.[i]?.[c.name]?.message && t(errors[name][i][c.name].message)}
                className={cn((c.kind === "text" || c.kind === "ref") && "col-span-2")}>
                {(p) => <Controller control={form.control} name={`${name}.${i}.${c.name}`} render={({ field }) => (
                  <Input {...p} field={c} value={field.value} onChange={field.onChange} refLabel={refs[field.value]} options={c.ref === "purchase_order_lines" || c.ref === "rfq_lines" ? options : undefined} />
                )} />}
              </Field>
            ))}
            <div className="col-span-full flex justify-end"><Button kind="quiet" size="sm" onClick={() => remove(i)} aria-label={t("Remove row {{n}}", { n: i + 1 })}><Trash2 />{t("Remove")}</Button></div>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-2 p-3">
        <Button size="sm" onClick={() => append({ rid: "", ...Object.fromEntries(columns.map((c) => [c.name, c.default ?? (c.kind === "boolean" ? false : c.kind === "date" ? today() : "")])) })}><Plus />{t("Add row")}</Button>
        {!!source.data?.length && !fields.length && <Button size="sm" onClick={fill}>{t("Fill from the source document")}</Button>}
      </div>
    </fieldset>
  );
}

/** Formula quantities: variables are found by the server's own parser and the result previewed before saving. */
function Formula({ form }: { form: any }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const formula = useDebounced(String(useWatch({ control: form.control, name: "formula" }) ?? ""), 400);
  const variables: Rec = useWatch({ control: form.control, name: "variables" }) ?? {};
  const [template, setTemplate] = useState("");
  const typed = useDebounced(JSON.stringify(variables), 400);
  const templates = useQuery<Rec>({ queryKey: ["templates", w.orgId], queryFn: () => get(`${w.orgPath}/calculation_templates?page_size=200`) });
  const preview = useQuery<Rec>({
    queryKey: ["formula", formula, typed], enabled: !!formula.trim(), placeholderData: (o) => o, retry: false,
    queryFn: () => post(`${w.path}/formula`, { formula, variables: Object.fromEntries(Object.entries(JSON.parse(typed)).map(([k, v]) => [k, toDecimal(String(v))])) }),
  });
  const names: string[] = formula.trim() ? preview.data?.variables ?? [] : [];
  useEffect(() => { // variables no longer used by the formula must not be stored
    if (preview.data && Object.keys(variables).some((k) => !names.includes(k))) form.setValue("variables", Object.fromEntries(Object.entries(variables).filter(([k]) => names.includes(k))));
  });
  return (
    <fieldset className="rounded-[3px] border p-3">
      <legend className="ms-1 px-1 font-medium">{t("Quantity from a formula")}</legend>
      <p className="mb-3 text-soft">{t("Optional. The formula replaces the entered quantity, and measurements replace both. The working is stored with the item.")}</p>
      {!!templates.data?.items.length && (
        <Field label={t("Use a calculation template")} className="mb-3 max-w-sm">{(p) => (
          <RefInput {...p} table="calculation_templates" value={template} options={templates.data!.items.map((x: Rec) => ({ value: x.id, label: x.name }))} onChange={(id) => {
            setTemplate(id);
            const x = templates.data!.items.find((i: Rec) => i.id === id);
            if (x) { form.setValue("formula", x.formula, { shouldDirty: true }); form.setValue("unit", x.unit, { shouldDirty: true }); }
          }} />
        )}</Field>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {names.map((n) => <Field key={n} label={<bdi>{n}</bdi>}>{(p) => <input {...p} dir="ltr" inputMode="decimal" className="field num text-end" value={variables[n] ?? ""} onChange={(e) => form.setValue("variables", { ...variables, [n]: e.target.value }, { shouldDirty: true })} />}</Field>)}
      </div>
      {preview.error && <p className="mt-2 text-bad">{errorText(preview.error, t)}</p>}
      {preview.data?.result != null && !preview.error && <p className="mt-3">{t("Result")}: <strong className="num">{quantity(preview.data.result)}</strong></p>}
    </fieldset>
  );
}
