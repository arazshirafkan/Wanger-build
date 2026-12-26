import { useMutation, useQuery } from "@tanstack/react-query";
import { Copy, KeyRound, Trash2, UserPlus, X } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { DateInput, Combobox } from "@/components/inputs";
import { RecordView } from "@/components/record";
import { Button, Confirm, Dialog, errorText, Failed, Field, IconButton, Loading, Notice, Panel, Select, Status, Tabs, TitleBlock, toast } from "@/components/ui";
import { api, BASE, del, get, patch, post, put, type Rec } from "@/lib/api";
import { date, dateTime, number, today } from "@/lib/format";
import { LANGUAGES, words } from "@/lib/i18n";
import { client, signOut, useMe, useWorkspace } from "@/lib/session";
import { changeLanguage, Page } from "./shell";

const save = async (work: Promise<unknown>, t: (s: string) => string, done = "Saved") => {
  try { await work; toast(t(done)); await client.invalidateQueries(); return true; } catch (e) { toast(errorText(e, t), "bad"); return false; }
};
export function useRegions() {
  const { i18n } = useTranslation();
  const zones = useQuery<string[]>({ queryKey: ["timezones"], queryFn: () => get("/reference/timezones"), staleTime: Infinity });
  const country = new Intl.DisplayNames([i18n.language], { type: "region" }), cur = new Intl.DisplayNames([i18n.language], { type: "currency" });
  const countries: { value: string; label: string }[] = [];
  for (let a = 65; a < 91; a++) for (let b = 65; b < 91; b++) {
    const code = String.fromCharCode(a, b), name = country.of(code);
    if (name && name !== code && !["EU", "EZ", "UN", "ZZ", "XA", "XB", "QO", "UK", "FX", "SU", "YU", "DD", "TP", "ZR", "BU", "AN", "CS", "NT", "HV", "DY", "NH", "RH", "VD", "YD"].includes(code)) countries.push({ value: code, label: name });
  }
  countries.sort((x, y) => x.label.localeCompare(y.label, i18n.language));
  const currency = (code: string) => ({ value: code, label: cur.of(code) === code ? code : `${code} · ${cur.of(code)}` });
  return { zones: (zones.data ?? []).map((z) => ({ value: z, label: z.replaceAll("_", " ") })), countries, currency };
}
const CALENDARS = [{ value: "gregory", label: "Gregorian" }, { value: "persian", label: "Persian (Solar Hijri)" }, { value: "islamic-umalqura", label: "Islamic (Umm al-Qura)" }, { value: "buddhist", label: "Buddhist" }];

export function OrgSettings() {
  const { t, i18n } = useTranslation();
  const w = useWorkspace();
  const can = w.can("org.settings");
  const { zones, countries, currency } = useRegions();
  const [v, setV] = useState<Rec>({ ...w.org });
  const on = (k: string) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const weekday = (n: number) => new Intl.DateTimeFormat(i18n.language, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, 1 + n)));
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const keys = ["name", "country", "region", "timezone", "currency", "measurement_system", "calendar", "date_format", "number_locale", "quantity_decimals", "rounding", "weekend_days", "hours_per_day", "engineering_standards", "separation_of_duties", "data_retention_days"];
    const body = Object.fromEntries(keys.filter((k) => JSON.stringify(v[k]) !== JSON.stringify(w.org[k])).map((k) => [k, v[k] === "" ? null : ["quantity_decimals", "data_retention_days"].includes(k) ? Number(v[k]) : v[k]]));
    if (Object.keys(body).length) await save(patch(w.orgPath, { ...body, version: w.org.version }), t);
  };
  const text = (k: string, label: string, hint?: string, mode?: "numeric") => <Field label={t(label)} hint={hint && t(hint)}>{(p) => <input {...p} className="field" inputMode={mode} value={v[k] ?? ""} onChange={on(k)} />}</Field>;
  const pick = (k: string, label: string, options: { value: string; label: string }[], hint?: string) => <Field label={t(label)} hint={hint && t(hint)}>{(p) => <Select {...p} value={v[k] ?? ""} onChange={on(k)} empty={v[k] ? undefined : ""} options={options.map((o) => ({ ...o, label: t(o.label) }))} />}</Field>;
  return (
    <Page className="max-w-4xl"><TitleBlock title={t("Organization settings")} cells={[[t("Plan"), t(words(w.org.plan))]]} />
      <form onSubmit={(e) => void submit(e)}><fieldset disabled={!can} className="space-y-4">
        {!can && <Notice>{t("Only people with the settings permission can change these.")}</Notice>}
        <Panel title={t("Organization")}><div className="grid gap-4 p-4 sm:grid-cols-2">{text("name", "Name")}{pick("country", "Country", countries, "Used as information only. It never sets taxes or rules.")}{text("region", "Region")}
          <Field label={t("Time zone")}>{(p) => <Combobox {...p} options={zones} value={v.timezone ?? ""} label={v.timezone} onChange={(x) => setV({ ...v, timezone: x })} />}</Field></div></Panel>
        <Panel title={t("Money and units")}><div className="grid gap-4 p-4 sm:grid-cols-2">{pick("currency", "Main currency", w.meta.currencies.map((c) => currency(c.code)), "New projects start with this currency. Existing amounts are not converted.")}{pick("measurement_system", "Units offered first", [{ value: "metric", label: "Metric" }, { value: "imperial", label: "Imperial" }])}{pick("rounding", "Rounding of money", [{ value: "half_up", label: "Half up" }, { value: "half_even", label: "Half to even" }])}{text("quantity_decimals", "Decimals shown for quantities", undefined, "numeric")}</div></Panel>
        <Panel title={t("Dates and working time")}><div className="grid gap-4 p-4 sm:grid-cols-2">{pick("calendar", "Calendar", CALENDARS)}{pick("date_format", "Date format", [{ value: "short", label: "Short" }, { value: "medium", label: "Medium" }, { value: "long", label: "Long" }, { value: "iso", label: "ISO 8601" }])}{text("number_locale", "Number format locale", "For example en-GB, de-DE or fa-IR. Empty follows the language.")}{text("hours_per_day", "Working hours per day", undefined, "numeric")}
          <fieldset className="sm:col-span-2"><legend className="mb-1 text-[13px] font-medium">{t("Weekend days")}</legend><div className="flex flex-wrap gap-x-5 gap-y-2">{[0, 1, 2, 3, 4, 5, 6].map((n) => <label key={n} className="flex items-center gap-2"><input type="checkbox" className="size-4 accent-blue" checked={v.weekend_days.includes(n)} onChange={(e) => setV({ ...v, weekend_days: e.target.checked ? [...v.weekend_days, n].sort() : v.weekend_days.filter((x: number) => x !== n) })} />{weekday(n)}</label>)}</div><p className="mt-1 text-[13px] text-soft">{t("Schedules skip these days and the holidays you register.")}</p></fieldset></div></Panel>
        <Panel title={t("Rules")}><div className="space-y-4 p-4"><label className="flex gap-3"><input type="checkbox" className="mt-0.5 size-5 accent-blue" checked={!!v.separation_of_duties} onChange={(e) => setV({ ...v, separation_of_duties: e.target.checked })} /><span><span className="font-medium">{t("Separate requesting from approving")}</span><span className="block text-soft">{t("People cannot approve records they created or submitted themselves.")}</span></span></label>
          <Field label={t("Engineering standards in use")} hint={t("Free text shown to your teams. The application does not check compliance.")}>{(p) => <textarea {...p} rows={3} className="field" value={v.engineering_standards ?? ""} onChange={on("engineering_standards")} />}</Field></div></Panel>
        {can && <div className="flex justify-end"><Button type="submit" kind="primary">{t("Save changes")}</Button></div>}
      </fieldset></form>
    </Page>
  );
}

export function CopyBox({ value, label }: { value: string; label: string }) {
  const { t } = useTranslation();
  return <div className="flex gap-2"><input readOnly dir="ltr" aria-label={label} className="field font-mono text-[13px]" value={value} onFocus={(e) => e.target.select()} /><Button onClick={() => void navigator.clipboard.writeText(value).then(() => toast(t("Copied")))}><Copy />{t("Copy")}</Button></div>;
}
export function Members() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const can = w.can("org.members");
  const members = useQuery<Rec[]>({ queryKey: ["members", w.orgId], queryFn: () => get(`${w.orgPath}/members`) });
  const roles = useQuery<Rec[]>({ queryKey: ["roles", w.orgId], queryFn: () => get(`${w.orgPath}/roles`) });
  const invites = useQuery<Rec[]>({ queryKey: ["invitations", w.orgId], queryFn: () => get(`${w.orgPath}/invitations`), enabled: can });
  const [inviting, setInviting] = useState(false), [email, setEmail] = useState(""), [role, setRole] = useState("");
  const [editing, setEditing] = useState<Rec | null>(null), [disabling, setDisabling] = useState<Rec | null>(null);
  const options = (roles.data ?? []).map((r) => ({ value: r.id, label: t(r.name) }));
  const send = useMutation<Rec>({ mutationFn: () => post(`${w.orgPath}/invitations`, { email, role_id: role }), onSuccess: () => void invites.refetch() });
  const close = () => { setInviting(false); setEmail(""); setRole(""); send.reset(); };
  if (members.error) return <Page><Failed error={members.error} /></Page>;
  return (
    <Page className="max-w-5xl"><TitleBlock title={t("Members and roles")} cells={[[t("Active members"), `${number(members.data?.filter((m) => m.is_active).length ?? null)}${w.org.limits.members ? ` / ${number(w.org.limits.members)}` : ""}`]]} actions={can && <Button kind="primary" onClick={() => setInviting(true)}><UserPlus />{t("Invite someone")}</Button>} />
      <div className="sheet"><Tabs tabs={[
        { value: "members", label: t("Members"), content: !members.data ? <Loading /> : <ul className="divide-y">{members.data.map((m) => <li key={m.id} className="flex flex-wrap items-center gap-3 px-4 py-3"><span className="min-w-0 flex-1 basis-56"><bdi className="font-medium">{m.name}</bdi>{!m.is_active && <span className="ms-2 text-[13px] text-warn">{t("Deactivated")}</span>}<bdi className="block text-soft">{m.email}</bdi></span>{can ? <><Select aria-label={t("Role of {{name}}", { name: m.name })} className="w-52" value={m.role_id} onChange={(e) => void save(patch(`${w.orgPath}/members/${m.id}`, { role_id: e.target.value }), t)} options={options} /><Button size="sm" onClick={() => m.is_active ? setDisabling(m) : void save(patch(`${w.orgPath}/members/${m.id}`, { is_active: true }), t)}>{m.is_active ? t("Deactivate") : t("Reactivate")}</Button></> : <span>{t(m.role)}</span>}</li>)}</ul> },
        ...(can ? [{ value: "invites", label: t("Invitations"), count: invites.data?.length, content: !invites.data?.length ? <p className="p-4 text-soft">{t("No open invitations.")}</p> : <ul className="divide-y">{invites.data.map((i) => <li key={i.id} className="flex items-center gap-3 px-4 py-3"><span className="flex-1"><bdi className="font-medium">{i.email}</bdi><span className="block text-soft">{t(i.role)}, {t("valid until {{date}}", { date: dateTime(i.expires_at) })}</span></span><Button size="sm" onClick={() => void save(del(`${w.orgPath}/invitations/${i.id}`), t, "Invitation withdrawn")}>{t("Withdraw")}</Button></li>)}</ul> }] : []),
        { value: "roles", label: t("Roles"), content: <div>{can && <div className="border-b p-3"><Button size="sm" onClick={() => setEditing({ name: "", permissions: [] })}>{t("New role")}</Button></div>}<ul className="divide-y">{(roles.data ?? []).map((r) => <li key={r.id} className="flex items-center gap-3 px-4 py-3"><span className="flex-1"><span className="font-medium">{t(r.name)}</span><span className="block text-soft">{r.builtin ? t("Built in") : t("Custom")}, {t("{{n}} permissions", { n: number(r.permissions.length) })}</span></span><Button size="sm" onClick={() => setEditing(r)}>{r.builtin || !can ? t("View") : t("Edit")}</Button></li>)}</ul></div> },
      ]} /></div>
      <Dialog open={inviting} onClose={close} title={t("Invite someone")} footer={send.data ? <Button kind="primary" onClick={close}>{t("Done")}</Button> : <><Button onClick={close}>{t("Cancel")}</Button><Button kind="primary" disabled={!email || !role} busy={send.isPending} onClick={() => send.mutate()}>{t("Create invitation")}</Button></>}>
        {send.data ? <div className="space-y-3"><Notice tone="good">{send.data.email_configured ? t("The invitation is on its way to {{email}}.", { email: send.data.email }) : t("E-mail is not set up on this installation, so send this link to {{email}} yourself.", { email: send.data.email })}</Notice><CopyBox label={t("Invitation link")} value={send.data.link} /><p className="text-soft">{t("The link works once, for 7 days, and only for that address. It is not shown again.")}</p></div>
          : <div className="space-y-4"><Field label={t("E-mail address")} required>{(p) => <input {...p} type="email" dir="ltr" className="field" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field><Field label={t("Role")} required hint={t("Add the person to a project afterwards, on the project settings page.")}>{(p) => <Select {...p} value={role} onChange={(e) => setRole(e.target.value)} empty={t("Choose a role")} options={options} />}</Field>{send.error && <Notice tone="bad">{errorText(send.error, t)}</Notice>}</div>}
      </Dialog>
      {editing && <RoleDialog role={editing} readOnly={editing.builtin || !can} onClose={() => setEditing(null)} />}
      <Confirm open={!!disabling} danger title={t("Deactivate {{name}}?", { name: disabling?.name })} body={t("They lose access immediately. Their records and history stay.")} action={t("Deactivate")} onClose={() => setDisabling(null)} onConfirm={() => { void save(patch(`${w.orgPath}/members/${disabling!.id}`, { is_active: false }), t); setDisabling(null); }} />
    </Page>
  );
}
function RoleDialog({ role, readOnly, onClose }: { role: Rec; readOnly: boolean; onClose: () => void }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const [name, setName] = useState(role.name), [chosen, setChosen] = useState<Set<string>>(new Set(role.permissions));
  const [error, setError] = useState<unknown>(null);
  const areas = Object.entries(w.meta.permission_areas), actions = [...new Set(areas.flatMap(([, a]) => a))];
  const submit = async () => {
    try { const body = { name, permissions: [...chosen] }; await (role.id ? put(`${w.orgPath}/roles/${role.id}`, body) : post(`${w.orgPath}/roles`, body)); await client.invalidateQueries({ queryKey: ["roles"] }); onClose(); } catch (e) { setError(e); }
  };
  return (
    <Dialog wide open onClose={onClose} title={role.id ? t(role.name) : t("New role")} description={role.builtin ? t("Built-in roles are fixed. Create a custom role to change permissions.") : undefined} footer={!readOnly && <><Button onClick={onClose}>{t("Cancel")}</Button><Button kind="primary" disabled={!name.trim()} onClick={() => void submit()}>{t("Save role")}</Button></>}>
      {!readOnly && <Field label={t("Name")} required className="mb-4">{(p) => <input {...p} className="field" value={name} onChange={(e) => setName(e.target.value)} />}</Field>}
      <div className="overflow-x-auto"><table className="w-full"><thead><tr className="border-b border-ink"><th className="cap py-2 text-start">{t("Area")}</th>{actions.map((a) => <th key={a} className="cap px-2">{t(words(a))}</th>)}</tr></thead><tbody>{areas.map(([area, own]) => <tr key={area} className="border-b"><th scope="row" className="py-2 text-start font-normal">{t(words(area))}</th>{actions.map((a) => { const p = `${area}.${a}`; return <td key={a} className="px-2 text-center">{own.includes(a) && <input type="checkbox" className="size-4 accent-blue" aria-label={`${t(words(area))}: ${t(words(a))}`} disabled={readOnly || !w.can(p)} checked={chosen.has(p)} onChange={(e) => { const n = new Set(chosen); if (e.target.checked) n.add(p); else n.delete(p); setChosen(n); }} />}</td>; })}</tr>)}</tbody></table></div>
      {error !== null && <Notice tone="bad" className="mt-3">{errorText(error, t)}</Notice>}
    </Dialog>
  );
}

export function Integrations() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const status = useQuery<Rec>({ queryKey: ["integrations", w.orgId], queryFn: () => get(`${w.orgPath}/integrations`) });
  const tokens = useQuery<Rec[]>({ queryKey: ["tokens", w.orgId], queryFn: () => get(`${w.orgPath}/api-tokens`) });
  const hooks = useQuery<Rec[]>({ queryKey: ["webhooks", w.orgId], queryFn: () => get(`${w.orgPath}/webhooks`) });
  const [mode, setMode] = useState<"token" | "hook" | null>(null), [form, setForm] = useState<Rec>({}), [secret, setSecret] = useState<string | null>(null), [error, setError] = useState<unknown>(null);
  const [removing, setRemoving] = useState<{ path: string; name: string } | null>(null);
  const open = (m: "token" | "hook") => { setForm(m === "token" ? { name: "", read_only: true, expires_in_days: "90" } : { url: "", events: "*" }); setError(null); setSecret(null); setMode(m); };
  const submit = async () => {
    try {
      const r = mode === "token" ? await post(`${w.orgPath}/api-tokens`, { ...form, expires_in_days: Number(form.expires_in_days) }) : await post(`${w.orgPath}/webhooks`, { url: form.url, events: form.events.split(/[\s,]+/).filter(Boolean) });
      setSecret(r.token ?? r.secret); await client.invalidateQueries({ predicate: (q) => ["tokens", "webhooks"].includes(String(q.queryKey[0])) });
    } catch (e) { setError(e); }
  };
  if (status.error) return <Page><Failed error={status.error} /></Page>;
  const s = status.data;
  return (
    <Page className="max-w-5xl"><TitleBlock title={t("Integrations")} />
      <div className="space-y-4">
        <Panel title={t("This installation")}>{!s ? <Loading rows={3} /> : <dl className="grid gap-4 p-4 sm:grid-cols-4"><div><dt className="cap">{t("E-mail")}</dt><dd>{s.email ? t("Configured") : t("Not configured")}</dd></div><div><dt className="cap">{t("File storage")}</dt><dd>{s.storage === "s3" ? t("S3-compatible bucket") : t("Server disk")}</dd></div><div><dt className="cap">{t("Assistant")}</dt><dd>{t({ local: "Rules, no language model", disabled: "Turned off", mock: "Test provider" }[s.ai_provider as string] ?? "Language model")}</dd></div><div><dt className="cap">{t("API")}</dt><dd><a className="text-blue-2 hover:underline" href={`${BASE}/docs`} target="_blank" rel="noreferrer">{t("Open the API reference")}</a></dd></div></dl>}</Panel>
        <Panel title={t("API tokens")} action={<Button size="sm" onClick={() => open("token")}><KeyRound />{t("New token")}</Button>}>{!tokens.data?.length ? <p className="p-4 text-soft">{t("No API tokens. A token acts with your own permissions in this organization.")}</p> : <ul className="divide-y">{tokens.data.map((k) => <li key={k.id} className="flex items-center gap-3 px-4 py-3"><span className="flex-1"><bdi className="font-medium">{k.name}</bdi> <code dir="ltr">{k.prefix}…</code><span className="block text-soft">{k.read_only ? t("Read only") : t("Read and write")}, {k.expires_at ? t("valid until {{date}}", { date: date(k.expires_at) }) : t("does not expire")}, {t("last used: {{date}}", { date: k.last_used_at ? dateTime(k.last_used_at) : t("Never") })}</span></span><Button size="sm" onClick={() => setRemoving({ path: `${w.orgPath}/api-tokens/${k.id}`, name: k.name })}>{t("Revoke")}</Button></li>)}</ul>}</Panel>
        <Panel title={t("Webhooks")} action={<Button size="sm" onClick={() => open("hook")}>{t("New webhook")}</Button>}>{!hooks.data?.length ? <p className="p-4 text-soft">{t("No webhooks. Wanger Build can call your systems when records change.")}</p> : <ul className="divide-y">{hooks.data.map((h) => <li key={h.id} className="px-4 py-3"><div className="flex items-center gap-3"><span className="min-w-0 flex-1"><bdi className="block truncate font-medium" dir="ltr">{h.url}</bdi><span className="text-soft" dir="ltr">{h.events.join(", ")}</span></span><IconButton label={t("Delete")} onClick={() => setRemoving({ path: `${w.orgPath}/webhooks/${h.id}`, name: h.url })}><Trash2 /></IconButton></div>{h.deliveries.length > 0 && <ul className="mt-2 space-y-1 text-[13px]">{h.deliveries.slice(0, 5).map((d: Rec) => <li key={d.id} className="flex flex-wrap gap-x-3"><Status value={d.status} /><span dir="ltr">{d.event}</span><span className="text-soft">{dateTime(d.created_at)}, {t("{{n}} attempts", { n: number(d.attempts) })}{d.last_error && `: ${d.last_error}`}</span></li>)}</ul>}</li>)}</ul>}</Panel>
        <Panel title={t("Open formats")}><p className="p-4">{t("Every register exports to CSV, Excel and PDF. Bills of quantities and schedules import from CSV and Excel. IFC files can be stored as model revisions; their schema and element counts are read, but models are not displayed.")}</p></Panel>
      </div>
      <Dialog open={!!mode} onClose={() => setMode(null)} title={mode === "token" ? t("New token") : t("New webhook")} footer={secret ? <Button kind="primary" onClick={() => setMode(null)}>{t("Done")}</Button> : <><Button onClick={() => setMode(null)}>{t("Cancel")}</Button><Button kind="primary" onClick={() => void submit()}>{t("Create")}</Button></>}>
        {secret ? <div className="space-y-3"><Notice tone="warn">{t("Copy this now. It is stored in a protected form and cannot be shown again.")}</Notice><CopyBox label={t("Secret")} value={secret} /></div> : mode === "token" ? <div className="space-y-4"><Field label={t("Name")} required>{(p) => <input {...p} className="field" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field><Field label={t("Valid for, in days")} required>{(p) => <input {...p} inputMode="numeric" className="field num" value={form.expires_in_days} onChange={(e) => setForm({ ...form, expires_in_days: e.target.value })} />}</Field><label className="flex items-center gap-3"><input type="checkbox" className="size-5 accent-blue" checked={form.read_only} onChange={(e) => setForm({ ...form, read_only: e.target.checked })} />{t("Read only")}</label></div>
          : <div className="space-y-4"><Field label={t("Address (https)")} required>{(p) => <input {...p} dir="ltr" className="field" value={form.url ?? ""} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="https://" />}</Field><Field label={t("Events")} required hint={t("Use * for everything, or names such as purchase_orders.issued, separated by commas.")}>{(p) => <input {...p} dir="ltr" className="field" value={form.events ?? ""} onChange={(e) => setForm({ ...form, events: e.target.value })} />}</Field></div>}
        {error !== null && <Notice tone="bad" className="mt-3">{errorText(error, t)}</Notice>}
      </Dialog>
      <Confirm open={!!removing} danger title={t("Remove {{name}}?", { name: removing?.name })} body={t("Systems that use it stop working immediately.")} action={t("Remove")} onClose={() => setRemoving(null)} onConfirm={() => { void save(api("DELETE", removing!.path), t, "Removed"); setRemoving(null); }} />
    </Page>
  );
}

export function ProjectSettings() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const can = w.can("project.write");
  const team = useQuery<Rec[]>({ queryKey: ["team", w.projectId], queryFn: () => get(`${w.path}/team`) });
  const members = useQuery<Rec[]>({ queryKey: ["members", w.orgId], queryFn: () => get(`${w.orgPath}/members`), enabled: can });
  const roles = useQuery<Rec[]>({ queryKey: ["roles", w.orgId], queryFn: () => get(`${w.orgPath}/roles`), enabled: can });
  const [adding, setAdding] = useState(false), [form, setForm] = useState<Rec>({}), [copy, setCopy] = useState<Rec | null>(null), [error, setError] = useState<unknown>(null);
  const attempt = async (work: () => Promise<unknown>) => { setError(null); try { await work(); return true; } catch (e) { setError(e); return false; } };
  return (
    <Page className="max-w-5xl"><TitleBlock title={t("Project details and team")} actions={w.can("project.create") && <Button onClick={() => { setError(null); setCopy({ code: "", name: `${w.project!.name} 2`.slice(0, 200), start_date: today() }); }}><Copy />{t("Copy the plan to a new project")}</Button>} />
      <div className="sheet mb-4"><RecordView resource={w.meta.resources.projects!} id={w.projectId!} /></div>
      <Panel title={t("Project team")} action={can && <Button size="sm" onClick={() => { setError(null); setForm({ user_id: "", role_id: "", responsibility: "" }); setAdding(true); }}><UserPlus />{t("Add to the team")}</Button>}>
        {!team.data ? team.error ? <Failed error={team.error} /> : <Loading rows={3} /> : !team.data.length ? <p className="p-4 text-soft">{t("Nobody has been added yet. Owners and administrators can open every project.")}</p> : <ul className="divide-y">{team.data.map((m) => <li key={m.id} className="flex items-center gap-3 px-4 py-3"><span className="min-w-0 flex-1"><bdi className="font-medium">{m.name}</bdi><span className="block text-soft">{t(m.role)}{m.role_id && ` (${t("this project only")})`}{m.responsibility && <>, <bdi>{m.responsibility}</bdi></>}</span></span>{can && <IconButton label={t("Remove {{name}} from the project", { name: m.name })} onClick={() => void save(del(`${w.path}/team/${m.id}`), t, "Removed")}><X /></IconButton>}</li>)}</ul>}
      </Panel>
      <Dialog open={adding} onClose={() => setAdding(false)} title={t("Add to the team")} footer={<><Button onClick={() => setAdding(false)}>{t("Cancel")}</Button><Button kind="primary" disabled={!form.user_id} onClick={() => void attempt(() => put(`${w.path}/team`, { user_id: form.user_id, role_id: form.role_id || null, responsibility: form.responsibility || null })).then((ok) => { if (ok) { setAdding(false); void team.refetch(); } })}>{t("Add")}</Button></>}>
        <div className="space-y-4"><Field label={t("Person")} required>{(p) => <Select {...p} value={form.user_id ?? ""} onChange={(e) => setForm({ ...form, user_id: e.target.value })} empty={t("Choose a person")} options={(members.data ?? []).filter((m) => m.is_active).map((m) => ({ value: m.user_id, label: m.name }))} />}</Field><Field label={t("Role in this project")} hint={t("Leave empty to use the role the person has in the organization.")}>{(p) => <Select {...p} value={form.role_id ?? ""} onChange={(e) => setForm({ ...form, role_id: e.target.value })} empty={t("Same as in the organization")} options={(roles.data ?? []).map((r) => ({ value: r.id, label: t(r.name) }))} />}</Field><Field label={t("Responsibility")}>{(p) => <input {...p} className="field" value={form.responsibility ?? ""} onChange={(e) => setForm({ ...form, responsibility: e.target.value })} />}</Field>{error !== null && <Notice tone="bad">{errorText(error, t)}</Notice>}</div>
      </Dialog>
      <Dialog open={!!copy} onClose={() => setCopy(null)} title={t("Copy the plan to a new project")} description={t("Phases, work breakdown, activities and links are copied and moved to the new start date. Costs, progress and people are not.")} footer={<><Button onClick={() => setCopy(null)}>{t("Cancel")}</Button><Button kind="primary" disabled={!copy?.code || !copy.name || !copy.start_date} onClick={() => void attempt(async () => { const r = await post(`${w.path}/duplicate`, copy); setCopy(null); void go(`${w.orgUrl}/p/${r.id}`); })}>{t("Create project")}</Button></>}>
        {copy && <div className="space-y-4"><Field label={t("Code")} required>{(p) => <input {...p} className="field" value={copy.code} onChange={(e) => setCopy({ ...copy, code: e.target.value })} />}</Field><Field label={t("Name")} required>{(p) => <input {...p} className="field" value={copy.name} onChange={(e) => setCopy({ ...copy, name: e.target.value })} />}</Field><Field label={t("Start date")} required>{(p) => <DateInput {...p} value={copy.start_date} onChange={(v) => setCopy({ ...copy, start_date: v })} />}</Field>{error !== null && <Notice tone="bad">{errorText(error, t)}</Notice>}</div>}
      </Dialog>
    </Page>
  );
}

/** Personal settings, outside any organization. */
export function Account({ frame }: { frame: (c: ReactNode) => ReactNode }) {
  const { t, i18n } = useTranslation();
  const { data: me } = useMe();
  const sessions = useQuery<Rec[]>({ queryKey: ["sessions"], queryFn: () => get("/auth/sessions") });
  const [name, setName] = useState(me!.user.name), [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [error, setError] = useState<unknown>(null);
  const change = async (e: FormEvent) => { e.preventDefault(); setError(null); try { await post("/auth/password", pw); setPw({ current_password: "", new_password: "" }); toast(t("Password changed. Other devices were signed out.")); void sessions.refetch(); } catch (x) { setError(x); } };
  return frame(
    <Page className="max-w-3xl"><TitleBlock title={t("Account settings")} />
      <div className="space-y-4">
        {!me!.user.email_verified && <Notice tone="warn">{t("Your e-mail address is not confirmed yet.")} <button type="button" className="underline" onClick={() => void save(post("/auth/verify-email/resend"), t, "A new link is on its way.")}>{t("Send the link again")}</button></Notice>}
        <Panel title={t("Profile")}><form className="grid gap-4 p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); void save(patch("/auth/me", { name }), t); }}><Field label={t("Name")}>{(p) => <input {...p} className="field" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />}</Field><Field label={t("E-mail address")}>{(p) => <input {...p} className="field" dir="ltr" disabled value={me!.user.email} />}</Field><Field label={t("Language")}>{(p) => <Select {...p} value={i18n.language} onChange={(e) => void changeLanguage(e.target.value, true)} options={LANGUAGES.map((l) => ({ value: l.code, label: l.name }))} />}</Field><div className="flex items-end justify-end"><Button type="submit" kind="primary" disabled={!name.trim()}>{t("Save changes")}</Button></div></form></Panel>
        <Panel title={t("Password")}><form className="grid gap-4 p-4 sm:grid-cols-2" onSubmit={(e) => void change(e)}><input type="email" autoComplete="username" hidden readOnly value={me!.user.email} /><Field label={t("Current password")}>{(p) => <input {...p} type="password" autoComplete="current-password" className="field" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />}</Field><Field label={t("New password")} hint={t("At least 10 characters")}>{(p) => <input {...p} type="password" autoComplete="new-password" className="field" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />}</Field>{error !== null && <Notice tone="bad" className="sm:col-span-2">{errorText(error, t)}</Notice>}<div className="sm:col-span-2 sm:text-end"><Button type="submit" disabled={!pw.current_password || !pw.new_password}>{t("Change password")}</Button></div></form></Panel>
        <Panel title={t("Signed-in devices")}><ul className="divide-y">{(sessions.data ?? []).map((s) => <li key={s.id} className="flex items-center gap-3 px-4 py-3"><span className="min-w-0 flex-1"><bdi className="block truncate" dir="ltr">{s.user_agent || "–"}</bdi><span className="text-soft">{t("last used: {{date}}", { date: dateTime(s.last_seen_at) })}</span></span>{s.current ? <span className="text-good">{t("This device")}</span> : <Button size="sm" onClick={() => void save(del(`/auth/sessions/${s.id}`), t, "Signed out")}>{t("Sign out")}</Button>}</li>)}</ul></Panel>
        <Button onClick={() => void signOut()}>{t("Sign out")}</Button>
      </div>
    </Page>,
  );
}
