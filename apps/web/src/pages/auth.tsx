import { useMutation, useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { Combobox } from "@/components/inputs";
import { Button, buttonClass, cn, errorText, Field, Loading, Notice, Select, toast } from "@/components/ui";
import { ApiError, post, type Rec } from "@/lib/api";
import { client, type Me, signOut, useMe } from "@/lib/session";
import { LanguageMenu, Logo } from "./shell";
import { useRegions } from "./settings";

function Frame({ title, children, wide }: { title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => { document.title = `${title} | Wanger Build`; }, [title]);
  return (
    <div className="flex min-h-full flex-col"><header className="flex h-16 items-center justify-between px-4"><Link to="/"><Logo /></Link><LanguageMenu /></header>
      <main className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:pt-14"><div className={cn("w-full border border-ink bg-sheet", wide ? "max-w-2xl" : "max-w-md")}><h1 className="border-b border-ink px-6 py-4 text-xl">{title}</h1><div className="px-6 py-5">{children}</div></div></main></div>
  );
}
/** Only paths inside this application may be used as a return address. */
export const safeNext = (next: string | null) => (next && /^\/(?![/\\])/.test(next) ? next : "/app");
const pending = () => sessionStorage.getItem("wanger-invitation");
const useToken = () => useState(() => location.hash.slice(1))[0];

export function SignIn({ register }: { register?: boolean }) {
  const { t, i18n } = useTranslation();
  const go = useNavigate();
  const [params] = useSearchParams();
  const me = useMe();
  const [v, setV] = useState({ name: "", email: params.get("email") ?? "", password: "", code: "" });
  const next = pending() ? "/invitation" : safeNext(params.get("next"));
  const run = useMutation<Me>({
    mutationFn: () => post(register ? "/auth/register" : "/auth/login", register ? { name: v.name, email: v.email, password: v.password, locale: i18n.language } : { email: v.email, password: v.password, code: v.code || undefined }),
    onSuccess: (data) => { client.clear(); client.setQueryData(["me"], data); void go(next, { replace: true }); },
  });
  if (me.data && !run.isPending) return <Navigate to={next} replace />;
  const errors = run.error instanceof ApiError ? run.error.fields : {};
  // The password was right and a second factor is needed. The field stays until sign-in succeeds.
  const second = !register && run.error instanceof ApiError && ["mfa_required", "bad_code"].includes(run.error.code) || !!v.code;
  const input = (k: keyof typeof v, label: string, type: string, auto: string, hint?: string) => <Field label={t(label)} required error={errors[k] && t(errors[k]!)} hint={hint && t(hint)}>{(p) => <input {...p} type={type} dir={k === "name" ? "auto" : "ltr"} autoComplete={auto} required className="field" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />}</Field>;
  return (
    <Frame title={register ? t("Create an account") : t("Sign in")}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}>
      {register && input("name", "Your name", "text", "name")}{input("email", "E-mail address", "email", "email")}{input("password", "Password", "password", register ? "new-password" : "current-password", register ? "At least 10 characters" : undefined)}
      {second && <Field label={t("Verification code")} required hint={t("From your authenticator app, or one of your recovery codes.")}>{(p) => <input {...p} autoFocus dir="ltr" autoComplete="one-time-code" required className="field font-mono" value={v.code} onChange={(e) => setV({ ...v, code: e.target.value })} />}</Field>}
      {run.error && !(run.error instanceof ApiError && run.error.code === "mfa_required") && <Notice tone="bad">{errorText(run.error, t)}</Notice>}
      <Button type="submit" kind="primary" className="w-full" busy={run.isPending}>{register ? t("Create an account") : t("Sign in")}</Button>
      <p className="flex flex-wrap justify-between gap-2">{register ? <Link className="text-blue-2 hover:underline" to={`/login?${params}`}>{t("I already have an account")}</Link> : <><Link className="text-blue-2 hover:underline" to={`/register?${params}`}>{t("Create an account")}</Link><Link className="text-blue-2 hover:underline" to="/forgot-password">{t("Forgot password?")}</Link></>}</p>
    </form></Frame>
  );
}
export function Forgot() {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const run = useMutation({ mutationFn: () => post("/auth/forgot-password", { email }) });
  return <Frame title={t("Reset your password")}>{run.isSuccess ? <Notice tone="good">{t("If that address has an account, a reset link is on its way.")}</Notice> : <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}><Field label={t("E-mail address")} required>{(p) => <input {...p} type="email" required dir="ltr" autoComplete="email" className="field" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>{run.error && <Notice tone="bad">{errorText(run.error, t)}</Notice>}<Button type="submit" kind="primary" className="w-full" busy={run.isPending}>{t("Send the link")}</Button></form>}<p className="mt-4"><Link className="text-blue-2 hover:underline" to="/login">{t("Back to sign in")}</Link></p></Frame>;
}
export function Reset() {
  const { t } = useTranslation();
  const token = useToken();
  const [password, setPassword] = useState("");
  const run = useMutation({ mutationFn: () => post("/auth/reset-password", { token, password }) });
  return <Frame title={t("Choose a new password")}>{run.isSuccess ? <><Notice tone="good">{t("Your password was changed and all devices were signed out.")}</Notice><Link to="/login" className={cn(buttonClass({ kind: "primary" }), "mt-4 w-full")}>{t("Sign in")}</Link></> : <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}><Field label={t("New password")} required hint={t("At least 10 characters")}>{(p) => <input {...p} type="password" required autoComplete="new-password" className="field" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>{(run.error || !token) && <Notice tone="bad">{token ? errorText(run.error, t) : t("This link is incomplete. Open it from the message again.")}</Notice>}<Button type="submit" kind="primary" className="w-full" disabled={!token} busy={run.isPending}>{t("Save password")}</Button></form>}</Frame>;
}
export function Verify() {
  const { t } = useTranslation();
  const token = useToken(), sent = useRef(false);
  const run = useMutation({ mutationFn: () => post("/auth/verify-email", { token }), onSuccess: () => void client.invalidateQueries({ queryKey: ["me"] }) });
  useEffect(() => { if (token && !sent.current) { sent.current = true; run.mutate(); } });
  return <Frame title={t("Confirm your e-mail address")}>{!token ? <Notice tone="bad">{t("This link is incomplete. Open it from the message again.")}</Notice> : run.isSuccess ? <Notice tone="good">{t("Your address is confirmed.")}</Notice> : run.error ? <Notice tone="bad">{errorText(run.error, t)}</Notice> : <Loading rows={1} />}<Link to="/app" className={cn(buttonClass({ kind: "primary" }), "mt-4 w-full")}>{t("Go to the app")}</Link></Frame>;
}
export function Invitation() {
  const { t } = useTranslation();
  const go = useNavigate();
  const { data: me } = useMe();
  const hash = useToken(), token = hash || pending() || "";
  const info = useQuery<Rec>({ queryKey: ["invitation", token], queryFn: () => post("/auth/invitations/preview", { token }), enabled: !!token, retry: false });
  const accept = useMutation<Rec>({ mutationFn: () => post("/auth/invitations/accept", { token }), onSuccess: async (r) => { sessionStorage.removeItem("wanger-invitation"); await client.invalidateQueries({ queryKey: ["me"] }); void go(`/o/${r.organization_id}`, { replace: true }); } });
  useEffect(() => { if (hash) sessionStorage.setItem("wanger-invitation", hash); }, [hash]);
  useEffect(() => { if (info.error) sessionStorage.removeItem("wanger-invitation"); }, [info.error]);
  const d = info.data;
  return <Frame title={t("Invitation")}>{!token || info.error ? <><Notice tone="bad">{token ? errorText(info.error, t) : t("This link is incomplete. Open it from the message again.")}</Notice><Link className="mt-4 inline-block text-blue-2 underline" to="/app">{t("Go to the app")}</Link></> : !d ? <Loading rows={3} /> : <div className="space-y-4">
    <p className="text-lg">{t("You are invited to join {{organization}} as {{role}}.", { organization: d.organization, role: t(d.role_name) })}</p><p className="text-soft">{t("The invitation is for {{email}}.", { email: d.email })}</p>
    {accept.error && <Notice tone="bad">{errorText(accept.error, t)}</Notice>}
    {me ? me.user.email === d.email ? <Button kind="primary" className="w-full" busy={accept.isPending} onClick={() => accept.mutate()}>{t("Accept the invitation")}</Button> : <><Notice tone="warn">{t("You are signed in as {{email}}. Sign out to use the invited address.", { email: me.user.email })}</Notice><Button className="w-full" onClick={() => void signOut()}>{t("Sign out")}</Button></>
      : <Link className={cn(buttonClass({ kind: "primary" }), "w-full")} to={`/${d.has_account ? "login" : "register"}?email=${encodeURIComponent(d.email)}`}>{d.has_account ? t("Sign in to accept") : t("Create an account to accept")}</Link>}
  </div>}</Frame>;
}

/** Sends a signed-in person to where they last worked. */
export function AppHome() {
  const { data: me } = useMe();
  if (pending()) return <Navigate to="/invitation" replace />;
  const last = localStorage.getItem("wanger-last"), orgs = me?.organizations ?? [];
  if (last && orgs.some((o) => last.startsWith(`/o/${o.id}`))) return <Navigate to={last} replace />;
  return <Navigate to={orgs[0] ? `/o/${orgs[0].id}` : "/onboarding"} replace />;
}
const CURRENCIES = "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD GBP GEL GHS GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SOS SRD SSP SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW".split(" ");
export function Onboarding() {
  const { t, i18n } = useTranslation();
  const go = useNavigate();
  const { zones, countries, currency } = useRegions();
  const [v, setV] = useState<Rec>({ name: "", country: "", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, currency: "", measurement_system: "metric", calendar: "gregory" });
  const set = (k: string) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const run = useMutation<Rec>({
    mutationFn: () => post("/orgs", { ...Object.fromEntries(Object.entries(v).filter(([, x]) => x)), language: i18n.language }),
    onSuccess: async (o) => { await client.invalidateQueries({ queryKey: ["me"] }); toast(t("{{name}} is ready. Create your first project.", { name: o.name })); void go(`/o/${o.id}/r/projects?new=1`, { replace: true }); },
  });
  return (
    <Frame wide title={t("Set up your organization")}><p className="mb-5 text-soft">{t("These choices decide how dates, money and quantities are shown. You can change them later.")}</p><form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}>
      <Field label={t("Organization name")} required className="sm:col-span-2">{(p) => <input {...p} required maxLength={160} autoComplete="organization" className="field" value={v.name} onChange={set("name")} />}</Field>
      <Field label={t("Country")} hint={t("Used as information only. It never sets taxes or rules.")}>{(p) => <Select {...p} value={v.country} onChange={set("country")} empty="" options={countries} />}</Field>
      <Field label={t("Main currency")} required>{(p) => <Select {...p} required value={v.currency} onChange={set("currency")} empty={t("Choose a currency")} options={CURRENCIES.map(currency)} />}</Field>
      <Field label={t("Time zone")} required>{(p) => <Combobox {...p} options={zones} label={v.timezone} value={v.timezone} onChange={(x) => setV({ ...v, timezone: x })} />}</Field>
      <Field label={t("Units offered first")}>{(p) => <Select {...p} value={v.measurement_system} onChange={set("measurement_system")} options={[{ value: "metric", label: t("Metric") }, { value: "imperial", label: t("Imperial") }]} />}</Field>
      <Field label={t("Calendar")}>{(p) => <Select {...p} value={v.calendar} onChange={set("calendar")} options={[["gregory", "Gregorian"], ["persian", "Persian (Solar Hijri)"], ["islamic-umalqura", "Islamic (Umm al-Qura)"], ["buddhist", "Buddhist"]].map(([value, label]) => ({ value: value!, label: t(label!) }))} />}</Field>
      {run.error && <Notice tone="bad" className="sm:col-span-2">{errorText(run.error, t)}</Notice>}
      <div className="flex justify-between gap-2 sm:col-span-2"><Button kind="quiet" onClick={() => void signOut()}>{t("Sign out")}</Button><Button type="submit" kind="primary" busy={run.isPending} disabled={!v.name.trim() || !v.currency}>{t("Create organization")}</Button></div>
    </form></Frame>
  );
}
