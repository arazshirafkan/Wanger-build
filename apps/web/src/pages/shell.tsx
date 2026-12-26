import { useQuery } from "@tanstack/react-query";
import { Bell, Building2, ChevronDown, CloudOff, FolderKanban, HelpCircle, Languages, Loader2, LogOut, Menu as MenuIcon, Plus, RefreshCw, Search, Settings, User, X } from "lucide-react";
import { Dialog as D } from "radix-ui";
import { Fragment, type ReactNode, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router";
import { Button, cn, Confirm, Failed, IconButton, Loading, Menu, useDebounced } from "@/components/ui";
import { ApiError, get, type Page as List, patch, post, query, type Rec } from "@/lib/api";
import { LANGUAGES, setLanguage, words } from "@/lib/i18n";
import { allowed, ORG_NAV, PROJECT_NAV } from "@/lib/nav";
import { useQueue } from "@/lib/offline";
import { useOptions } from "@/lib/options";
import { recordUrl } from "@/lib/registers";
import { client, signOut, useMe, useWorkspace, WorkspaceProvider } from "@/lib/session";

export const Page = ({ children, className }: { children: ReactNode; className?: string }) => <div className={cn("mx-auto w-full max-w-[100rem] p-3 pb-24 sm:p-5 sm:pb-12", className)}>{children}</div>;

export function Logo({ light }: { light?: boolean }) {
  return <span className={cn("flex items-center gap-2.5 font-semibold", light ? "text-white" : "text-ink")}><img src="/icon.svg" alt="" className={cn("size-7", light && "ring-1 ring-white/40")} /><bdi>Wanger Build</bdi></span>;
}
export async function changeLanguage(code: string, signedIn: boolean) {
  setLanguage(code);
  if (signedIn) client.setQueryData(["me"], await patch("/auth/me", { locale: code }).catch(() => client.getQueryData(["me"])));
}
export function LanguageMenu({ signedIn = false, light }: { signedIn?: boolean; light?: boolean }) {
  const { t, i18n } = useTranslation();
  return <Menu trigger={<Button kind="quiet" aria-label={t("Language")} className={light ? "text-white hover:bg-white/15" : ""}><Languages /><span className="max-lg:hidden">{LANGUAGES.find((l) => l.code === i18n.language)?.name}</span></Button>}
    items={LANGUAGES.map((l) => ({ label: l.name, checked: l.code === i18n.language, onSelect: () => void changeLanguage(l.code, signedIn) }))} />;
}

/** Sends people without a session to sign-in, and back again afterwards. */
export function RequireSession({ children }: { children: ReactNode }) {
  const { data, error, refetch } = useMe();
  const at = useLocation();
  if (data === undefined) return error ? <Failed error={error} retry={() => void refetch()} /> : <Loading />;
  if (data === null) return <Navigate to={`/login?next=${encodeURIComponent(at.pathname + at.search)}`} replace />;
  return children;
}
export function WorkspaceLayout() {
  const { t } = useTranslation();
  const { orgId, projectId } = useParams();
  useEffect(() => { if (orgId) localStorage.setItem("wanger-last", `/o/${orgId}${projectId ? `/p/${projectId}` : ""}`); }, [orgId, projectId]);
  return (
    <RequireSession>
      <WorkspaceProvider key={`${orgId}/${projectId ?? ""}`} fallback={<Loading />} failed={(e) => <Page><Failed error={e} retry={() => void client.invalidateQueries()} />{e instanceof ApiError && e.code === "mfa_required" && <Link className="ms-5 text-blue-2 underline" to="/account">{t("Open account settings")}</Link>}<Link className="ms-5 text-blue-2 underline" to="/app">{t("Choose another organization")}</Link></Page>}>
        <Shell />
      </WorkspaceProvider>
    </RequireSession>
  );
}

function Shell() {
  const { t } = useTranslation();
  const [menu, setMenu] = useState(false);
  const [palette, setPalette] = useState(false);
  const at = useLocation();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (!at.pathname.includes("/r/")) main.current?.focus({ preventScroll: false }); // announce the new page to screen readers
  }, [at.pathname]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); } };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  return (
    <div className="flex min-h-full flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:z-[80] focus:m-2 focus:bg-sheet focus:p-3">{t("Skip to content")}</a>
      <TopBar onMenu={() => setMenu(true)} onSearch={() => setPalette(true)} />
      <div className="flex flex-1">
        <aside className="sticky top-14 hidden h-[calc(100dvh-3.5rem)] w-60 shrink-0 overflow-y-auto border-e border-rule bg-sheet lg:block"><SideNav /></aside>
        <main id="main" ref={main} tabIndex={-1} className="min-w-0 flex-1 outline-none"><Crumbs /><Suspense fallback={<Loading />}><Outlet /></Suspense></main>
      </div>
      <BottomNav onMenu={() => setMenu(true)} />
      <D.Root open={menu} onOpenChange={setMenu}><D.Portal><D.Overlay className="fixed inset-0 z-40 bg-ink/45" /><D.Content aria-describedby={undefined} className="fixed inset-y-0 start-0 z-50 w-72 max-w-[85vw] overflow-y-auto bg-sheet">
        <div className="flex h-14 items-center justify-between border-b px-4"><D.Title className="text-base">{t("Menu")}</D.Title><D.Close asChild><Button kind="quiet" size="icon" aria-label={t("Close")}><X /></Button></D.Close></div><div onClick={(e) => { if ((e.target as HTMLElement).closest("a")) setMenu(false); }}><SideNav /></div></D.Content></D.Portal></D.Root>
      {palette && <Palette onClose={() => setPalette(false)} />}
    </div>
  );
}

function TopBar({ onMenu, onSearch }: { onMenu: () => void; onSearch: () => void }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const { data: me } = useMe();
  const queue = useQueue();
  const [leaving, setLeaving] = useState(false);
  const projects = useOptions("projects");
  const waiting = queue.ops.length + queue.files.length;
  const syncProject = queue.ops[0] ?? queue.files[0];
  const unread = useQuery<Rec>({ queryKey: ["unread", w.orgId], queryFn: () => get(`${w.orgPath}/notifications`), refetchInterval: 60_000 });
  const pick = "h-9 max-w-52 justify-between border-white/25 bg-transparent text-white hover:border-white/50 hover:bg-white/10";
  const leave = () => (waiting ? setLeaving(true) : void signOut());
  return (
    <header className="sticky top-0 z-20 flex h-14 items-center gap-1 bg-blue sm:gap-2 px-2 text-white sm:px-4 [&_:focus-visible]:outline-mark">
      <Button kind="quiet" size="icon" className="text-white hover:bg-white/15 lg:hidden" aria-label={t("Open menu")} onClick={onMenu}><MenuIcon /></Button>
      <Link to={w.orgUrl} className="max-md:hidden"><Logo light /></Link>
      <Menu align="start" trigger={<Button className={cn(pick, "max-sm:hidden md:ms-4")} aria-label={t("Organization: {{name}}", { name: w.org.name })}><Building2 /><bdi className="truncate">{w.org.name}</bdi><ChevronDown /></Button>}
        items={[...(me?.organizations ?? []).map((o) => ({ label: o.name, checked: o.id === w.orgId, onSelect: () => void go(`/o/${o.id}`) })), null, { label: t("New organization"), icon: <Plus />, onSelect: () => void go("/onboarding") }]} />
      <Menu align="start" trigger={<Button className={cn(pick, "min-w-0 shrink max-sm:px-2.5")} aria-label={w.project ? t("Project: {{name}}", { name: w.project.name }) : t("Choose a project")}><FolderKanban /><bdi className="truncate">{w.project ? w.project.name : t("Choose a project")}</bdi><ChevronDown /></Button>}
        items={[{ label: t("All projects"), onSelect: () => void go(w.orgUrl) }, null, ...(projects.data ?? []).map((p) => ({ label: p.label, checked: p.value === w.projectId, onSelect: () => void go(`${w.orgUrl}/p/${p.value}`) })), ...(w.can("project.create") ? [null, { label: t("New project"), icon: <Plus />, onSelect: () => void go(`${w.orgUrl}/r/projects?new=1`) }] : [])]} />
      <button type="button" onClick={onSearch} className="ms-auto flex h-9 items-center gap-2 rounded-[3px] px-2 text-white/85 hover:bg-white/10 md:w-64 md:border md:border-white/25 md:px-3"><Search className="size-4 max-md:size-5" aria-hidden /><span className="max-md:sr-only">{t("Search or jump to")}</span><kbd className="ms-auto text-[12px] text-white/70 max-md:hidden" dir="ltr">Ctrl K</kbd></button>
      {(waiting > 0 || !queue.online) && <Button kind="quiet" className="bg-mark text-ink hover:bg-mark/85" onClick={() => void go(syncProject ? `/o/${syncProject.org_id}/p/${syncProject.project_id}/sync` : w.projectId ? `${w.url}/sync` : w.orgUrl)} aria-label={queue.online ? t("{{n}} changes waiting to sync", { n: waiting }) : t("Offline. {{n}} changes waiting", { n: waiting })}>{queue.syncing ? <Loader2 className="animate-spin" /> : queue.online ? <RefreshCw /> : <CloudOff />}{waiting > 0 && <span className="num">{waiting}</span>}</Button>}
      <Link to={`${w.orgUrl}/notifications`} aria-label={t("Notifications, {{n}} unread", { n: unread.data?.unread ?? 0 })} className="relative grid size-9 shrink-0 place-items-center rounded-[3px] hover:bg-white/15"><Bell className="size-5" />{!!unread.data?.unread && <span className="num absolute end-0 top-0 min-w-4 rounded-full bg-mark px-1 text-center text-[11px] leading-4 font-semibold text-ink">{Math.min(unread.data.unread, 99)}</span>}</Link>
      <span className="max-sm:hidden"><LanguageMenu signedIn light /></span>
      <Menu trigger={<Button kind="quiet" size="icon" aria-label={t("Your account")} className="text-white hover:bg-white/15"><User className="!size-5" /></Button>} items={[
        { label: me?.user.name ?? t("Your account"), icon: <User />, onSelect: () => void go("/account") }, { label: t("Account settings"), icon: <Settings />, onSelect: () => void go("/account") },
        { label: t("Help centre"), icon: <HelpCircle />, onSelect: () => void go(`${w.orgUrl}/help`) }, null, { label: t("Sign out"), icon: <LogOut />, onSelect: leave }]} />
      <Confirm open={leaving} danger title={t("Sign out and lose unsent work?")} body={t("{{n}} changes on this device have not reached the server. Signing out deletes them.", { n: waiting })} action={t("Sign out anyway")} onClose={() => setLeaving(false)} onConfirm={() => void signOut()} />
    </header>
  );
}

function useNav() {
  const w = useWorkspace();
  return useMemo(() => ({ groups: allowed(w.projectId ? PROJECT_NAV : ORG_NAV, w.meta, w.can), base: w.url }), [w]);
}
function SideNav() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const at = useLocation();
  const { groups, base } = useNav();
  const isActive = (to: string) => (to ? at.pathname === `${base}/${to}` || at.pathname.startsWith(`${base}/${to}/`) || (to === "r/estimates" && at.pathname.startsWith(`${base}/estimates/`)) : at.pathname.replace(/\/$/, "") === base);
  const current = groups.find((g) => g.items.some((i) => isActive(i.to)))?.label;
  const [open, setOpen] = useState<Record<string, boolean>>({});
  return (
    <nav aria-label={t("Main")} className="py-2">
      {w.project && <Link to={w.orgUrl} className="block px-4 py-2 text-[13px] text-soft hover:text-ink"><span aria-hidden className="inline-block rtl:rotate-180">←</span> {t("Portfolio")}</Link>}
      {groups.map((g) => {
        const only = g.items.length === 1 ? g.items[0]! : null, shown = open[g.label] ?? g.label === current;
        const row = "flex min-h-10 w-full items-center gap-3 border-s-4 px-3 text-start";
        if (only) return <NavLink key={g.label} end to={`${base}/${only.to}`} className={cn(row, isActive(only.to) ? "border-mark bg-tint font-medium" : "border-transparent hover:bg-hover")}><g.icon className="size-4 text-soft" aria-hidden />{t(only.label)}</NavLink>;
        return (
          <Fragment key={g.label}>
            <button type="button" aria-expanded={shown} onClick={() => setOpen({ ...open, [g.label]: !shown })} className={cn(row, "border-transparent hover:bg-hover")}><g.icon className="size-4 text-soft" aria-hidden /><span className="flex-1">{t(g.label)}</span><ChevronDown className={cn("size-3.5 text-soft transition-transform", !shown && "-rotate-90 rtl:rotate-90")} aria-hidden /></button>
            {shown && <ul className="mb-1">{g.items.map((i) => <li key={i.to}><Link to={`${base}/${i.to}`} aria-current={isActive(i.to) ? "page" : undefined} className={cn("flex min-h-8 items-center border-s-4 py-1 ps-10 pe-3 text-[13px]", isActive(i.to) ? "border-mark bg-tint font-medium" : "border-transparent text-soft hover:bg-hover hover:text-ink")}>{t(i.label)}</Link></li>)}</ul>}
          </Fragment>
        );
      })}
    </nav>
  );
}
function BottomNav({ onMenu }: { onMenu: () => void }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const items = w.projectId
    ? [["Overview", w.url, FolderKanban], ...(w.can("site.read") ? [["Site", `${w.url}/site`, Building2]] : []), ["My work", `${w.orgUrl}/my-work`, User]]
    : [["Portfolio", w.orgUrl, FolderKanban], ["My work", `${w.orgUrl}/my-work`, User], ["Notifications", `${w.orgUrl}/notifications`, Bell]];
  return (
    <nav aria-label={t("Quick links")} className="fixed inset-x-0 bottom-0 z-20 grid auto-cols-fr grid-flow-col border-t border-rule bg-sheet pb-[env(safe-area-inset-bottom)] sm:hidden">
      {(items as [string, string, typeof Bell][]).map(([label, to, Icon]) => <NavLink key={label} end to={to} className={({ isActive }) => cn("flex flex-col items-center gap-0.5 border-t-3 py-1.5 text-[12px]", isActive ? "border-mark font-medium" : "border-transparent text-soft")}><Icon className="size-5" aria-hidden />{t(label)}</NavLink>)}
      <button type="button" onClick={onMenu} className="flex flex-col items-center gap-0.5 border-t-3 border-transparent py-1.5 text-[12px] text-soft"><MenuIcon className="size-5" aria-hidden />{t("Menu")}</button>
    </nav>
  );
}
function Crumbs() {
  const { t } = useTranslation();
  const w = useWorkspace();
  const at = useLocation();
  const { groups, base } = useNav();
  const rest = at.pathname.slice(base.length + 1);
  const item = groups.flatMap((g) => g.items).filter((i) => i.to && (rest === i.to || rest.startsWith(`${i.to}/`))).sort((a, b) => b.to.length - a.to.length)[0];
  const title = item ? t(item.label) : rest.startsWith("estimates") ? t("Estimates") : w.project?.name ?? t("Portfolio");
  useEffect(() => { document.title = `${title} | ${w.project?.name ?? w.org.name} | Wanger Build`; }, [title, w]);
  const trail: [string, string | null][] = [[w.org.name, w.orgUrl], ...(w.project ? [[w.project.name, w.url] as [string, string]] : []), ...(rest.startsWith("estimates") ? [[t("Estimates"), `${w.url}/r/estimates`] as [string, string]] : item ? [[t(item.label), null] as [string, null]] : [])];
  return (
    <nav aria-label={t("Breadcrumbs")} className="mx-auto max-w-[100rem] px-3 pt-3 max-sm:hidden sm:px-5"><ol className="flex flex-wrap gap-x-2 text-[13px] text-soft">
      {trail.map(([label, to], i) => <li key={i} className="flex gap-2">{i > 0 && <span aria-hidden>/</span>}{to && i < trail.length - 1 ? <Link to={to} className="hover:text-ink hover:underline"><bdi>{label}</bdi></Link> : <span aria-current="page"><bdi>{label}</bdi></span>}</li>)}
    </ol></nav>
  );
}

/** Ctrl+K: jump to a page, search records, or create one. */
function Palette({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const go = useNavigate();
  const { groups, base } = useNav();
  const [term, setTerm] = useState("");
  const [at, setAt] = useState(0);
  const search = useDebounced(term.trim(), 200);
  const found = useQuery<Rec[]>({
    queryKey: ["search", w.projectId, search], enabled: search.length >= 2, placeholderData: (o) => o,
    queryFn: async () => (w.projectId ? get<Rec[]>(`${w.path}/search${query({ q: search })}`)
      : (await get<List>(`${w.orgPath}/projects${query({ q: search, page_size: 20 })}`)).items.map((p) => ({ type: "projects", id: p.id, label: `${p.code} · ${p.name}`, status: p.status }))),
  });
  const low = term.trim().toLowerCase();
  const hit = (s: string) => !low || s.toLowerCase().includes(low);
  const pages = groups.flatMap((g) => g.items.map((i) => ({ label: t(i.label), note: t(g.label), to: `${base}/${i.to}` }))).filter((x) => hit(x.label));
  const creates = Object.values(w.meta.resources).filter((r) => (r.scope === "org" || w.projectId) && r.operations.includes("create") && w.can(r.write) && groups.some((g) => g.items.some((i) => i.to === `r/${r.name}`)))
    .map((r) => ({ label: t("New: {{name}}", { name: t(r.label) }), note: t("Create"), to: `${r.scope === "org" ? w.orgUrl : w.url}/r/${r.name}?new=1` })).filter((x) => low && hit(x.label));
  const records = (search.length >= 2 ? found.data ?? [] : []).map((r) => ({ label: r.label, note: t(w.meta.resources[r.type]?.label ?? words(r.type)), to: recordUrl(w.orgUrl, w.projectId, r.type, r.id) }));
  const all = [...records, ...pages.slice(0, low ? 8 : 40), ...creates.slice(0, 8)];
  const run = (x?: { to: string }) => { if (x) { onClose(); void go(x.to); } };
  return (
    <D.Root open onOpenChange={(o) => !o && onClose()}><D.Portal><D.Overlay className="fixed inset-0 z-50 bg-ink/45" />
      <D.Content aria-describedby={undefined} className="fixed inset-x-3 top-[8dvh] z-50 mx-auto max-w-xl rounded-[3px] bg-sheet shadow-2xl">
        <D.Title className="sr-only">{t("Search or jump to")}</D.Title>
        <div className="flex items-center gap-3 border-b px-4"><Search className="size-5 text-soft" aria-hidden />
          <input autoFocus role="combobox" aria-expanded aria-controls="palette" aria-activedescendant={all[at] ? `pal-${at}` : undefined} aria-label={t("Search or jump to")} placeholder={w.projectId ? t("Search records in this project, or jump to a page") : t("Search projects, or jump to a page")} className="h-13 w-full bg-transparent text-base outline-none" value={term}
            onChange={(e) => { setTerm(e.target.value); setAt(0); }} onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(at + 1, all.length - 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(at - 1, 0)); } else if (e.key === "Enter") run(all[at]);
            }} />
          <IconButton label={t("Close")} onClick={onClose}><X /></IconButton></div>
        <ul id="palette" role="listbox" className="max-h-[60dvh] overflow-y-auto py-1">
          {all.map((x, i) => <li key={`${x.to}${i}`} id={`pal-${i}`} role="option" aria-selected={i === at} ref={i === at ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined} onMouseMove={() => i !== at && setAt(i)} onClick={() => run(x)} className={cn("flex cursor-pointer items-baseline justify-between gap-4 px-4 py-2.5", i === at && "bg-tint")}><bdi className="min-w-0 truncate">{x.label}</bdi><span className="shrink-0 text-[13px] text-soft">{x.note}</span></li>)}
          {!all.length && <li className="px-4 py-6 text-soft">{found.isFetching ? t("Loading") : t("Nothing matches")}</li>}
        </ul>
      </D.Content></D.Portal></D.Root>
  );
}
export async function markRead(orgPath: string, id?: string) {
  await post(`${orgPath}/notifications/read${query({ notification_id: id })}`);
  await client.invalidateQueries({ predicate: (q) => ["unread", "notifications"].includes(String(q.queryKey[0])) });
}
