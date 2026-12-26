import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { Tooltip } from "radix-ui";
import { lazy, StrictMode, Suspense, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { useTranslation } from "react-i18next";
import { createBrowserRouter, Link, Outlet, RouterProvider, useRouteError } from "react-router";
import { useRegisterSW } from "virtual:pwa-register/react";
import { useRefresh } from "./components/form";
import { Button, Loading, Toaster } from "./components/ui";
import { applyDirection } from "./lib/i18n";
import { onApplied } from "./lib/offline";
import { client, persistable, persister, SessionEffects } from "./lib/session";
import { AppHome, Forgot, Invitation, Onboarding, Reset, SignIn, Verify } from "./pages/auth";
import { Features, HelpContent, HelpPublic, Landing, NotFound, Pricing } from "./pages/public";
import { RegisterPage } from "./pages/register";
import { LanguageMenu, Logo, RequireSession, WorkspaceLayout } from "./pages/shell";
import { Site, Sync } from "./pages/site";
import "./styles.css";

const page = <M,>(load: () => Promise<M>, name: keyof M) => lazy(async () => ({ default: (await load())[name] as React.ComponentType<any> }));
const Overview = page(() => import("./pages/overview"), "default"), Analytics = page(() => import("./pages/overview"), "Analytics");
const Schedule = page(() => import("./pages/schedule"), "default"), Wbs = page(() => import("./pages/schedule"), "Wbs");
const CostReport = page(() => import("./pages/cost"), "CostReport"), Estimate = page(() => import("./pages/cost"), "Estimate"), CashFlow = page(() => import("./pages/cost"), "CashFlow");
const Insights = page(() => import("./pages/intelligence"), "Insights"), Impact = page(() => import("./pages/intelligence"), "Impact"), Assistant = page(() => import("./pages/intelligence"), "Assistant");
const org = () => import("./pages/org"), settings = () => import("./pages/settings");
const Portfolio = page(org, "Portfolio"), MyWork = page(org, "MyWork"), Notifications = page(org, "Notifications"), SupplierPerformance = page(org, "SupplierPerformance"), Audit = page(org, "Audit");
const Account = page(() => import("./pages/account"), "Account");
const OrgSettings = page(settings, "OrgSettings"), Members = page(settings, "Members"), Integrations = page(settings, "Integrations"), ProjectSettings = page(settings, "ProjectSettings");

function Root() {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const { needRefresh: [ready], updateServiceWorker } = useRegisterSW();
  useEffect(() => onApplied(() => void refresh()));
  return <>
    <SessionEffects /><Suspense fallback={<Loading />}><Outlet /></Suspense><Toaster />
    {ready && <div role="status" className="fixed inset-x-4 bottom-20 z-[60] mx-auto flex max-w-md items-center justify-between gap-3 rounded-[3px] bg-ink px-4 py-3 text-white shadow-lg sm:bottom-6">{t("A new version is available.")}<Button size="sm" onClick={() => void updateServiceWorker(true)}>{t("Reload")}</Button></div>}
  </>;
}
function Crash() {
  const { t } = useTranslation();
  const error = useRouteError() as Error;
  return <div className="mx-auto max-w-xl px-4 py-16"><h1 className="text-2xl">{t("This page stopped working")}</h1><p className="mt-3 text-soft">{t("Your saved data is not affected. Reload the page, and report the message below if it happens again.")}</p><pre dir="ltr" className="mt-4 overflow-x-auto bg-ground p-3 text-[13px]">{error?.message}</pre><div className="mt-5 flex gap-2"><Button kind="primary" onClick={() => location.reload()}>{t("Reload")}</Button><Link to="/app" className="self-center text-blue-2 underline">{t("Go to the app")}</Link></div></div>;
}
const AccountPage = () => <RequireSession><Account frame={(c: React.ReactNode) => <div><header className="flex h-14 items-center justify-between bg-blue px-4"><Link to="/app"><Logo light /></Link><LanguageMenu signedIn light /></header><main>{c}</main></div>} /></RequireSession>;

const router = createBrowserRouter([{
  element: <Root />, errorElement: <Crash />, children: [
    { path: "/", element: <Landing /> }, { path: "/features", element: <Features /> }, { path: "/pricing", element: <Pricing /> }, { path: "/help", element: <HelpPublic /> },
    { path: "/login", element: <SignIn key="in" /> }, { path: "/register", element: <SignIn key="up" register /> }, { path: "/forgot-password", element: <Forgot /> }, { path: "/reset-password", element: <Reset /> }, { path: "/verify-email", element: <Verify /> }, { path: "/invitation", element: <Invitation /> },
    { path: "/app", element: <RequireSession><AppHome /></RequireSession> }, { path: "/onboarding", element: <RequireSession><Onboarding /></RequireSession> }, { path: "/account", element: <AccountPage /> },
    { path: "/o/:orgId", element: <WorkspaceLayout />, children: [
      { index: true, element: <Portfolio /> }, { path: "my-work", element: <MyWork /> }, { path: "notifications", element: <Notifications /> }, { path: "supplier-performance", element: <SupplierPerformance /> },
      { path: "settings", element: <OrgSettings /> }, { path: "members", element: <Members /> }, { path: "integrations", element: <Integrations /> }, { path: "audit", element: <Audit /> }, { path: "help", element: <HelpContent /> }, { path: "r/:resource/:recordId?", element: <RegisterPage /> },
    ] },
    { path: "/o/:orgId/p/:projectId", element: <WorkspaceLayout />, children: [
      { index: true, element: <Overview /> }, { path: "insights", element: <Insights /> }, { path: "impact", element: <Impact /> }, { path: "analytics", element: <Analytics /> }, { path: "assistant", element: <Assistant /> },
      { path: "schedule/:recordId?", element: <Schedule /> }, { path: "wbs/:recordId?", element: <Wbs /> }, { path: "cost", element: <CostReport /> }, { path: "cash-flow", element: <CashFlow /> }, { path: "estimates/:estimateId", element: <Estimate /> },
      { path: "site", element: <Site /> }, { path: "sync", element: <Sync /> }, { path: "settings", element: <ProjectSettings /> }, { path: "history", element: <Audit project /> }, { path: "r/:resource/:recordId?", element: <RegisterPage /> },
    ] },
    { path: "*", element: <NotFound /> },
  ],
}]);

applyDirection();
createRoot(document.getElementById("root")!).render(
  <StrictMode><PersistQueryClientProvider client={client} persistOptions={{ persister, maxAge: 7 * 864e5, buster: __BUILD__, dehydrateOptions: { shouldDehydrateQuery: (q) => q.state.status === "success" && persistable(q.queryKey) } }}><Tooltip.Provider delayDuration={400}><RouterProvider router={router} /></Tooltip.Provider></PersistQueryClientProvider></StrictMode>,
);
