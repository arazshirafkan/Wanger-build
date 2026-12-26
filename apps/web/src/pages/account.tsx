import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Dialog, errorText, Field, Notice, Panel, Select, TitleBlock, toast } from "@/components/ui";
import { del, get, patch, post, type Rec } from "@/lib/api";
import { dateTime, number } from "@/lib/format";
import { LANGUAGES, words } from "@/lib/i18n";
import { client, signOut, useMe } from "@/lib/session";
import { CopyBox, save } from "./settings";
import { changeLanguage, Page } from "./shell";

const EVENTS: Record<string, string> = {
  signed_in: "Signed in", sign_in_failed: "Sign-in failed: wrong password", code_failed: "Wrong verification code",
  recovery_code_used: "Signed in with a recovery code", password_changed: "Password changed", password_reset: "Password reset",
  reset_requested: "Password reset requested", mfa_enabled: "Two-step verification turned on", mfa_disabled: "Two-step verification turned off",
  recovery_codes_replaced: "Recovery codes replaced", operator_reset_mfa: "Two-step verification removed by the operator",
  operator_end_sessions: "Sessions ended by the operator", operator_block: "Account blocked by the operator", operator_unblock: "Account unblocked by the operator",
};

/** Set-up, recovery codes and removal of the second factor. */
function TwoStep({ enabled, left, changed }: { enabled: boolean; left: number; changed: () => void }) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<"setup" | "disable" | "codes" | null>(null);
  const [password, setPassword] = useState(""), [code, setCode] = useState("");
  const [setup, setSetup] = useState<Rec | null>(null), [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<unknown>(null), [busy, setBusy] = useState(false);
  const close = () => { setMode(null); setPassword(""); setCode(""); setSetup(null); setCodes(null); setError(null); };
  const next = async (e?: FormEvent) => {
    e?.preventDefault(); setError(null); setBusy(true);
    try {
      if (mode === "setup" && !setup) { setSetup(await post("/auth/mfa/setup", { password })); setCode(""); }
      else if (mode === "disable") { await post("/auth/mfa/disable", { password, code }); toast(t("Two-step verification turned off")); changed(); close(); }
      else { const r = mode === "setup" ? await post("/auth/mfa/enable", { code }) : await post("/auth/mfa/recovery-codes", { password, code }); setCodes(r.recovery_codes); changed(); }
    } catch (x) { setError(x); } finally { setBusy(false); }
  };
  const ask = <Field label={t("Current password")} required>{(p) => <input {...p} type="password" autoComplete="current-password" className="field" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>;
  const digits = <Field label={t("Code from the app")} required hint={mode === "setup" ? undefined : t("A recovery code works too.")}>{(p) => <input {...p} dir="ltr" inputMode={mode === "setup" ? "numeric" : undefined} autoComplete="one-time-code" className="field font-mono" value={code} onChange={(e) => setCode(e.target.value)} />}</Field>;
  return (
    <Panel title={t("Two-step verification")}><div className="space-y-3 p-4">
      <p className="flex items-start gap-2">{enabled && <ShieldCheck className="mt-0.5 size-5 shrink-0 text-good" aria-hidden />}{enabled ? t("On. Signing in needs your password and a code from your authenticator app.") : t("Off. Turn it on so that a stolen password is not enough to enter your account.")}</p>
      {enabled && left < 4 && <Notice tone="warn">{t("{{n}} recovery codes are left. Create new ones soon.", { n: number(left) })}</Notice>}
      <div className="flex flex-wrap gap-2">{enabled ? <><Button onClick={() => setMode("codes")}>{t("New recovery codes")}</Button><Button kind="danger" onClick={() => setMode("disable")}>{t("Turn off")}</Button></> : <Button kind="primary" onClick={() => setMode("setup")}>{t("Turn on")}</Button>}</div>
      <Dialog open={!!mode} onClose={close} title={codes ? t("Save your recovery codes") : mode === "disable" ? t("Turn off two-step verification") : mode === "codes" ? t("New recovery codes") : t("Turn on two-step verification")}
        footer={codes ? <Button kind="primary" onClick={close}>{t("I have saved them")}</Button> : <><Button onClick={close}>{t("Cancel")}</Button><Button kind={mode === "disable" ? "danger" : "primary"} busy={busy} disabled={setup ? !code : !password || (mode !== "setup" && !code)} onClick={() => void next()}>{mode === "disable" ? t("Turn off") : t("Continue")}</Button></>}>
        {codes ? <div className="space-y-3"><p>{t("Each code signs you in once if you lose your phone. They are not shown again.")}</p><ul dir="ltr" className="grid grid-cols-2 gap-2 rounded-[3px] bg-tint p-3 font-mono">{codes.map((c) => <li key={c}>{c}</li>)}</ul><Button onClick={() => void navigator.clipboard.writeText(codes.join("\n")).then(() => toast(t("Copied")))}>{t("Copy")}</Button></div>
          : <form className="space-y-4" onSubmit={(e) => void next(e)}>
            {setup ? <><p>{t("Scan this with an authenticator app, then enter the code it shows.")}</p>
              <svg role="img" aria-label={t("QR code for the authenticator app")} viewBox={`-4 -4 ${setup.qr.size + 8} ${setup.qr.size + 8}`} className="mx-auto size-52 bg-white" shapeRendering="crispEdges"><path d={setup.qr.path} fill="#000" /></svg>
              <div><p className="mb-1 text-soft">{t("Or type this key into the app:")}</p><CopyBox label={t("Set-up key")} value={setup.secret} /></div>{digits}</>
              : <>{ask}{mode !== "setup" && digits}</>}
            {!!error && <Notice tone="bad">{errorText(error, t)}</Notice>}<button type="submit" hidden /></form>}
      </Dialog>
    </div></Panel>
  );
}

export function Account({ frame }: { frame: (c: ReactNode) => ReactNode }) {
  const { t, i18n } = useTranslation();
  const { data: me } = useMe();
  const sessions = useQuery<Rec[]>({ queryKey: ["sessions"], queryFn: () => get("/auth/sessions") });
  const events = useQuery<Rec[]>({ queryKey: ["security-events"], queryFn: () => get("/auth/events") });
  const [name, setName] = useState(me!.user.name), [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [error, setError] = useState<unknown>(null);
  const change = async (e: FormEvent) => { e.preventDefault(); setError(null); try { await post("/auth/password", pw); setPw({ current_password: "", new_password: "" }); toast(t("Password changed. Other devices were signed out.")); void sessions.refetch(); } catch (x) { setError(x); } };
  return frame(
    <Page className="max-w-3xl"><TitleBlock title={t("Account settings")} />
      <div className="space-y-4">
        {!me!.user.email_verified && <Notice tone="warn">{t("Your e-mail address is not confirmed yet.")} <button type="button" className="underline" onClick={() => void save(post("/auth/verify-email/resend"), t, "A new link is on its way.")}>{t("Send the link again")}</button></Notice>}
        <Panel title={t("Profile")}><form className="grid gap-4 p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); void save(patch("/auth/me", { name }), t); }}><Field label={t("Name")}>{(p) => <input {...p} className="field" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />}</Field><Field label={t("E-mail address")}>{(p) => <input {...p} className="field" dir="ltr" disabled value={me!.user.email} />}</Field><Field label={t("Language")}>{(p) => <Select {...p} value={i18n.language} onChange={(e) => void changeLanguage(e.target.value, true)} options={LANGUAGES.map((l) => ({ value: l.code, label: l.name }))} />}</Field><div className="flex items-end justify-end"><Button type="submit" kind="primary" disabled={!name.trim()}>{t("Save changes")}</Button></div></form></Panel>
        <Panel title={t("Password")}><form className="grid gap-4 p-4 sm:grid-cols-2" onSubmit={(e) => void change(e)}><input type="email" autoComplete="username" hidden readOnly value={me!.user.email} /><Field label={t("Current password")}>{(p) => <input {...p} type="password" autoComplete="current-password" className="field" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />}</Field><Field label={t("New password")} hint={t("At least 10 characters")}>{(p) => <input {...p} type="password" autoComplete="new-password" className="field" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />}</Field>{error !== null && <Notice tone="bad" className="sm:col-span-2">{errorText(error, t)}</Notice>}<div className="sm:col-span-2 sm:text-end"><Button type="submit" disabled={!pw.current_password || !pw.new_password}>{t("Change password")}</Button></div></form></Panel>
        <TwoStep enabled={me!.user.mfa_enabled} left={me!.user.recovery_codes_left} changed={() => { void client.invalidateQueries({ queryKey: ["me"] }); void sessions.refetch(); void events.refetch(); }} />
        <Panel title={t("Signed-in devices")}><ul className="divide-y">{(sessions.data ?? []).map((s) => <li key={s.id} className="flex items-center gap-3 px-4 py-3"><span className="min-w-0 flex-1"><bdi className="block truncate" dir="ltr">{s.user_agent || "–"}</bdi><span className="text-soft">{t("last used: {{date}}", { date: dateTime(s.last_seen_at) })}</span></span>{s.current ? <span className="text-good">{t("This device")}</span> : <Button size="sm" onClick={() => void save(del(`/auth/sessions/${s.id}`), t, "Signed out")}>{t("Sign out")}</Button>}</li>)}</ul></Panel>
        <Panel title={t("Recent security activity")}><ul className="divide-y">{(events.data ?? []).map((e) => <li key={e.id} className="px-4 py-3"><span className={/failed/.test(e.kind) ? "text-warn" : ""}>{t(EVENTS[e.kind] ?? words(e.kind))}</span><span className="block text-[13px] text-soft">{dateTime(e.created_at)}{e.ip && <> · <bdi dir="ltr">{e.ip}</bdi></>}</span></li>)}</ul></Panel>
        <Button onClick={() => void signOut()}>{t("Sign out")}</Button>
      </div>
    </Page>,
  );
}
