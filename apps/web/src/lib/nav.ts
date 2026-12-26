import type { ComponentType } from "react";
import {
  Activity, BarChart3, Boxes, CalendarRange, ClipboardCheck, Coins, FileStack, Gauge, HardHat, KeyRound, LifeBuoy, type LucideProps, Package,
  Scale, ScrollText, Settings, ShieldAlert, Truck, Users,
} from "lucide-react";
import { words } from "./i18n";
import type { Meta } from "./session";

export interface NavItem { label: string; to: string; need?: string }
export interface NavGroup { label: string; icon: ComponentType<LucideProps>; items: NavItem[] }
const reg = (...names: string[]) => names.map((n) => ({ label: words(n), to: `r/${n}`, need: `register:${n}` }));

export const PROJECT_NAV: NavGroup[] = [
  { label: "Overview", icon: Gauge, items: [{ label: "Project overview", to: "" }, { label: "Insights", to: "insights" }, { label: "What if", to: "impact" }, { label: "Analytics", to: "analytics" }, { label: "Assistant", to: "assistant", need: "ai.use" }] },
  { label: "Planning", icon: CalendarRange, items: [{ label: "Schedule", to: "schedule", need: "planning.read" }, ...reg("activities"), { label: "Work breakdown", to: "wbs", need: "planning.read" }, ...reg("tasks", "progress_reports", "project_phases", "activity_dependencies", "schedule_baselines")] },
  { label: "Cost", icon: Coins, items: [{ label: "Cost report", to: "cost", need: "cost.read" }, { label: "Cash flow", to: "cash-flow", need: "cost.read" }, ...reg("estimates", "budgets", "budget_revisions", "expenses", "invoices", "payments", "retention_releases")] },
  { label: "Procurement", icon: Truck, items: reg("purchase_requests", "rfqs", "quotations", "purchase_orders", "deliveries") },
  { label: "Site", icon: HardHat, items: [{ label: "Site today", to: "site", need: "site.read" }, ...reg("daily_reports", "goods_receipts", "site_observations", "assignments", "timesheets"), { label: "Sync centre", to: "sync" }] },
  { label: "Documents", icon: FileStack, items: [...reg("documents", "transmittals", "rfis", "submittals", "model_issues", "correspondence")] },
  { label: "Quality and safety", icon: ClipboardCheck, items: reg("inspections", "defects", "non_conformances", "corrective_actions", "hazards", "incidents") },
  { label: "Contracts", icon: ScrollText, items: reg("contracts", "contract_obligations", "change_orders", "claims") },
  { label: "Risk", icon: ShieldAlert, items: reg("project_risks") },
  { label: "Handover", icon: KeyRound, items: reg("handover_items", "assets") },
  { label: "Project settings", icon: Settings, items: [{ label: "Project details and team", to: "settings" }, ...reg("stakeholders"), { label: "Activity history", to: "history" }] },
];
export const ORG_NAV: NavGroup[] = [
  { label: "Portfolio", icon: BarChart3, items: [{ label: "Portfolio", to: "" }, { label: "My work", to: "my-work" }, ...reg("projects")] },
  { label: "Companies", icon: Boxes, items: [...reg("suppliers"), { label: "Supplier performance", to: "supplier-performance", need: "procurement.read" }] },
  { label: "Resources", icon: Users, items: reg("people", "certifications", "equipment") },
  { label: "Libraries", icon: Package, items: reg("materials", "catalog_items", "calculation_templates", "checklist_templates") },
  { label: "Rates and calendar", icon: Scale, items: reg("exchange_rates", "tax_rates", "holidays") },
  { label: "Administration", icon: Settings, items: [{ label: "Organization settings", to: "settings" }, { label: "Members and roles", to: "members" }, { label: "Integrations", to: "integrations", need: "org.integrations" }, { label: "Audit centre", to: "audit", need: "org.audit" }] },
  { label: "Notifications", icon: Activity, items: [{ label: "Notifications", to: "notifications" }] },
  { label: "Help", icon: LifeBuoy, items: [{ label: "Help centre", to: "help" }] },
];
export function allowed(groups: NavGroup[], meta: Meta, can: (p: string) => boolean): NavGroup[] {
  const ok = (i: NavItem) => !i.need || (i.need.startsWith("register:") ? !!meta.resources[i.need.slice(9)] && can(`${meta.resources[i.need.slice(9)]!.area}.read`) : can(i.need));
  return groups.map((g) => ({ ...g, items: g.items.filter(ok) })).filter((g) => g.items.length);
}
