/** What each register shows. Field rules come from the server; this file only chooses columns and neighbours. */
import type { ResourceMeta } from "./session";

export const COLUMNS: Record<string, string> = {
  projects: "code name status priority location start_date target_finish",
  project_phases: "sequence name status start_date end_date",
  stakeholders: "name organization_name role influence email phone",
  work_items: "code name kind status responsible_id weight",
  activities: "code name early_start early_finish duration_days total_float percent_complete is_critical responsible_id",
  activity_dependencies: "predecessor_id successor_id kind lag_days",
  schedule_baselines: "name is_current project_finish reason created_at",
  progress_reports: "activity_id as_of percent_complete quantity_done status decided_by_id",
  tasks: "title status priority assignee_id due_date activity_id",
  catalog_items: "code description category unit material_rate labour_rate equipment_rate currency priced_on source",
  calculation_templates: "name formula unit description source",
  estimates: "number name revision status currency direct_cost total",
  estimate_lines: "code section description unit gross_quantity unit_rate amount",
  budgets: "name status approved_at estimate_id", budget_lines: "code name category original_amount forecast_to_complete",
  budget_revisions: "number title status approved_at change_order_id",
  expenses: "number description expense_date category amount currency status budget_line_id",
  invoices: "number supplier_reference direction supplier_id invoice_date due_date total paid_amount currency status",
  retention_releases: "number invoice_id amount reason status",
  transmittals: "number subject recipient purpose sent_at status", model_issues: "number title kind priority assignee_id due_date status",
  payments: "number invoice_id paid_on amount method status",
  suppliers: "name kind trade country status email phone", materials: "code name category unit lead_time_days",
  purchase_requests: "number title needed_by status created_by_id", rfqs: "number title due_date status",
  quotations: "number rfq_id supplier_id quoted_on valid_until total currency lead_time_days status",
  purchase_orders: "number title supplier_id order_date promised_date total currency status",
  deliveries: "number purchase_order_id promised_date expected_date carrier_reference status",
  goods_receipts: "number purchase_order_id kind received_on delivery_note status",
  contracts: "number title kind supplier_id value approved_changes currency status",
  contract_obligations: "title contract_id due_date status", change_orders: "number title origin amount currency schedule_impact_days status",
  claims: "number title kind contract_id event_date claimed_amount claimed_days status",
  correspondence: "number subject direction counterparty sent_on reply_due status",
  daily_reports: "number report_date shift summary weather status created_by_id",
  site_observations: "number title category location observed_at assignee_id status",
  equipment: "code name category ownership inspection_due status", people: "name trade employment supplier_id is_active",
  certifications: "name person_id issuer expires_on", assignments: "activity_id person_id equipment_id start_date end_date allocation_percent",
  timesheets: "person_id work_date activity_id hours overtime_hours status",
  documents: "number title kind discipline current_revision_id updated_at", document_revisions: "document_id label status file_name created_at",
  rfis: "number subject priority status assignee_id due_date drawing_id", rfi_responses: "body is_official created_by_id created_at",
  submittals: "number title kind revision status reviewer_id due_date", checklist_templates: "name kind reference",
  inspections: "number title kind planned_on inspector_id activity_id status", defects: "number title severity location assignee_id due_date status",
  non_conformances: "number title severity disposition supplier_id status", corrective_actions: "number title kind assignee_id due_date status",
  hazards: "number title location owner_id status", incidents: "number title kind severity occurred_at location status",
  handover_items: "title category responsible_id due_date status", assets: "tag name location manufacturer warranty_until",
  project_risks: "number title category score probability impact cost_exposure days_exposure owner_id status",
  holidays: "day name", tax_rates: "name rate_percent recoverable valid_from source", exchange_rates: "base quote rate effective_on source",
};
export const columnsOf = (r: ResourceMeta) =>
  (COLUMNS[r.name]?.split(" ") ?? r.fields.slice(0, 6).map((f) => f.name));

/** Registers shown inside a record, with the field that points back to it. */
export const CHILDREN: Record<string, [string, string][]> = {
  rfis: [["rfi_responses", "rfi_id"]], budgets: [["budget_lines", "budget_id"]],
  contracts: [["invoices", "contract_id"], ["contract_obligations", "contract_id"], ["change_orders", "contract_id"], ["claims", "contract_id"], ["correspondence", "contract_id"]],
  rfqs: [["quotations", "rfq_id"]], purchase_orders: [["deliveries", "purchase_order_id"], ["goods_receipts", "purchase_order_id"], ["invoices", "purchase_order_id"]],
  invoices: [["payments", "invoice_id"], ["retention_releases", "invoice_id"]], inspections: [["defects", "inspection_id"], ["non_conformances", "inspection_id"]],
  non_conformances: [["corrective_actions", "non_conformance_id"]], incidents: [["corrective_actions", "incident_id"]],
  hazards: [["corrective_actions", "hazard_id"]], people: [["certifications", "person_id"]],
  activities: [["progress_reports", "activity_id"], ["tasks", "activity_id"], ["assignments", "activity_id"]],
};
/** Newest or most useful first. */
export const SORT: Record<string, string> = {
  activities: "early_start", work_items: "code", project_risks: "-score", tasks: "due_date", daily_reports: "-report_date", holidays: "day",
  suppliers: "name", people: "name", materials: "code", budget_lines: "position", estimate_lines: "position", project_phases: "sequence",
  certifications: "expires_on", exchange_rates: "-effective_on", progress_reports: "-as_of", contract_obligations: "due_date", rfi_responses: "created_at",
};
export function recordUrl(orgUrl: string, projectId: string | null, type: string, id: string, scope?: "org" | "project"): string {
  if (type === "projects") return `${orgUrl}/p/${id}`;
  if (type === "estimates" && projectId) return `${orgUrl}/p/${projectId}/estimates/${id}`;
  return scope === "org" || !projectId ? `${orgUrl}/r/${type}/${id}` : `${orgUrl}/p/${projectId}/r/${type}/${id}`;
}
