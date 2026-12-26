"""Estimating, budget, ledger, procurement and contracts."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Index, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.fields import (
    Base,
    Line,
    OrgRecord,
    OrgRow,
    ProjectRecord,
    choice,
    currency,
    data,
    date,
    flag,
    integer,
    long,
    money,
    num,
    pct,
    qty,
    ref,
    s,
    status,
    ts,
    unit,
)

# --- estimating --------------------------------------------------------------------------------------------


class CatalogItem(Base, OrgRecord):
    """Organization price book. Rates always carry a source and date; none are shipped with the product."""

    __tablename__ = "catalog_items"
    code: Mapped[str] = s(60, req=True)
    description: Mapped[str] = s(300, req=True)
    category: Mapped[str] = choice("material labour equipment subcontract composite", "composite")
    unit: Mapped[str] = unit(req=True)
    material_rate: Mapped[Decimal] = money(default=0)
    labour_rate: Mapped[Decimal] = money(default=0)
    equipment_rate: Mapped[Decimal] = money(default=0)
    currency: Mapped[str] = currency(req=True)
    source: Mapped[str] = s(200, req=True)
    priced_on: Mapped[dt.date] = date(req=True)


class CalculationTemplate(Base, OrgRecord):
    __tablename__ = "calculation_templates"
    name: Mapped[str] = s(160, req=True)
    formula: Mapped[str] = s(500, req=True)
    unit: Mapped[str] = unit(req=True)
    description: Mapped[str | None] = long()
    source: Mapped[str | None] = s(300)


class Estimate(Base, ProjectRecord):
    __tablename__ = "estimates"
    number: Mapped[str] = s(40, ro=True)
    name: Mapped[str] = s(200, req=True)
    revision: Mapped[int] = integer(default=1, ro=True)
    previous_id: Mapped[uuid.UUID | None] = ref("estimates", ro=True)
    currency: Mapped[str] = currency(req=True)
    basis: Mapped[str | None] = long()
    overhead_percent: Mapped[Decimal] = pct(default=0)
    contingency_percent: Mapped[Decimal] = pct(default=0)
    tax_percent: Mapped[Decimal] = pct(default=0)
    status: Mapped[str] = status("draft submitted approved rejected superseded")
    direct_cost: Mapped[Decimal] = money(default=0, ro=True)
    overhead_amount: Mapped[Decimal] = money(default=0, ro=True)
    contingency_amount: Mapped[Decimal] = money(default=0, ro=True)
    tax_amount: Mapped[Decimal] = money(default=0, ro=True)
    total: Mapped[Decimal] = money(default=0, ro=True)


class EstimateLine(Base, ProjectRecord):
    """Bill-of-quantities item.

    Net quantity comes from, in order: the measurement sheet, the formula, or the entered quantity. The
    source is stored so a reader can always see where the number came from.
    """

    __tablename__ = "estimate_lines"
    estimate_id: Mapped[uuid.UUID] = ref("estimates", req=True)
    position: Mapped[int] = integer(default=0)
    section: Mapped[str | None] = s(160)
    code: Mapped[str] = s(60, req=True)
    description: Mapped[str] = s(500, req=True)
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    catalog_item_id: Mapped[uuid.UUID | None] = ref("catalog_items")
    unit: Mapped[str] = unit(req=True)
    entered_quantity: Mapped[Decimal | None] = qty()
    formula: Mapped[str | None] = s(500)
    variables: Mapped[dict] = data()
    waste_percent: Mapped[Decimal] = pct(default=0)
    material_rate: Mapped[Decimal] = money(default=0)
    labour_rate: Mapped[Decimal] = money(default=0)
    equipment_rate: Mapped[Decimal] = money(default=0)
    other_rate: Mapped[Decimal] = money(default=0)
    quantity_source: Mapped[str] = choice("entered formula measurement", "entered", ro=True)
    net_quantity: Mapped[Decimal] = qty(default=0, ro=True, lo=None)
    gross_quantity: Mapped[Decimal] = qty(default=0, ro=True, lo=None)
    unit_rate: Mapped[Decimal] = money(default=0, ro=True)
    amount: Mapped[Decimal] = money(default=0, ro=True, lo=None)


class Measurement(Base, Line):
    """Measurement-sheet row: count x length x width x height, blank dimensions ignored, or a deduction."""

    __tablename__ = "measurements"
    estimate_line_id: Mapped[uuid.UUID] = ref("estimate_lines", req=True)
    description: Mapped[str | None] = s(300)
    location: Mapped[str | None] = s(200)
    drawing_id: Mapped[uuid.UUID | None] = ref("documents")
    count: Mapped[Decimal] = qty(default=1)
    length: Mapped[Decimal | None] = qty()
    width: Mapped[Decimal | None] = qty()
    height: Mapped[Decimal | None] = qty()
    is_deduction: Mapped[bool] = flag(False)
    result: Mapped[Decimal] = qty(default=0, ro=True, lo=None)


# --- budget and ledger -------------------------------------------------------------------------------------


class Budget(Base, ProjectRecord):
    __tablename__ = "budgets"
    __table_args__ = (
        Index("uq_budgets_project", "project_id", unique=True, postgresql_where=text("deleted_at is null")),
    )
    name: Mapped[str] = s(160, req=True)
    estimate_id: Mapped[uuid.UUID | None] = ref("estimates")
    status: Mapped[str] = status("draft submitted approved")
    approved_at: Mapped[dt.datetime | None] = ts(ro=True)
    notes: Mapped[str | None] = long()


class BudgetLine(Base, ProjectRecord):
    __tablename__ = "budget_lines"
    __table_args__ = (
        Index("uq_budget_lines_code", "budget_id", "code", unique=True, postgresql_where=text("deleted_at is null")),
    )
    budget_id: Mapped[uuid.UUID] = ref("budgets", req=True)
    position: Mapped[int] = integer(default=0)
    code: Mapped[str] = s(60, req=True)
    name: Mapped[str] = s(200, req=True)
    category: Mapped[str] = choice("material labour equipment subcontract overhead contingency other", "other")
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    original_amount: Mapped[Decimal] = money(req=True)
    # Manual estimate-to-complete; when empty the engine derives the forecast and says so.
    forecast_to_complete: Mapped[Decimal | None] = money()
    forecast_note: Mapped[str | None] = s(500)


class BudgetRevision(Base, ProjectRecord):
    __tablename__ = "budget_revisions"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    reason: Mapped[str] = long(req=True)
    change_order_id: Mapped[uuid.UUID | None] = ref("change_orders", ro=True)
    status: Mapped[str] = status("draft submitted approved rejected")
    approved_at: Mapped[dt.datetime | None] = ts(ro=True)


class BudgetRevisionLine(Base, Line):
    __tablename__ = "budget_revision_lines"
    budget_revision_id: Mapped[uuid.UUID] = ref("budget_revisions", req=True)
    budget_line_id: Mapped[uuid.UUID] = ref("budget_lines", req=True)
    amount: Mapped[Decimal] = money(req=True, lo=None)
    description: Mapped[str | None] = s(300)


class LedgerEntry(Base, OrgRow):
    """Append-only cost ledger (a database trigger rejects UPDATE and DELETE).

    ``commitment`` = ordered, ``receipt`` = accepted on site, ``actual`` = invoiced or expensed, ``payment`` =
    cash paid. The kinds are never added together. Corrections are reversing entries.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (Index("ix_ledger_entries_project_kind", "project_id", "kind"),)
    project_id: Mapped[uuid.UUID] = ref("projects", req=True)
    kind: Mapped[str] = choice("commitment receipt actual payment", req=True)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    occurred_on: Mapped[dt.date] = date(req=True)
    amount: Mapped[Decimal] = money(req=True, lo=None)
    currency: Mapped[str] = currency(req=True)
    exchange_rate: Mapped[Decimal] = num(24, 10, req=True)
    rate_source: Mapped[str] = s(300, req=True)
    project_amount: Mapped[Decimal] = money(req=True, lo=None)
    source_type: Mapped[str] = s(60, req=True)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True, nullable=False)
    against_commitment: Mapped[bool] = flag(False)
    reverses_id: Mapped[uuid.UUID | None] = ref("ledger_entries")
    description: Mapped[str] = s(300, req=True)
    actor_id: Mapped[uuid.UUID | None] = ref("users")


class Expense(Base, ProjectRecord):
    """Direct cost without a supplier invoice (petty cash, own labour, internal plant)."""

    __tablename__ = "expenses"
    number: Mapped[str] = s(40, ro=True)
    description: Mapped[str] = s(300, req=True)
    expense_date: Mapped[dt.date] = date(req=True)
    category: Mapped[str] = choice("material labour equipment subcontract overhead other", "other")
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    amount: Mapped[Decimal] = money(req=True)
    currency: Mapped[str] = currency(req=True)
    status: Mapped[str] = status("draft submitted approved rejected void")


# --- procurement -------------------------------------------------------------------------------------------


class Supplier(Base, OrgRecord):
    """Supplier, subcontractor, consultant or client organization."""

    __tablename__ = "suppliers"
    name: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("supplier subcontractor consultant client", "supplier")
    trade: Mapped[str | None] = s(120)
    contact_name: Mapped[str | None] = s(160)
    email: Mapped[str | None] = s(254, kind="email")
    phone: Mapped[str | None] = s(40)
    country: Mapped[str | None] = s(2)
    address: Mapped[str | None] = s(400)
    tax_reference: Mapped[str | None] = s(80)
    currency: Mapped[str | None] = currency()
    status: Mapped[str] = status("prospective approved suspended")
    notes: Mapped[str | None] = long()


class Material(Base, OrgRecord):
    __tablename__ = "materials"
    code: Mapped[str] = s(60, req=True)
    name: Mapped[str] = s(200, req=True)
    category: Mapped[str | None] = s(120)
    unit: Mapped[str] = unit(req=True)
    specification: Mapped[str | None] = long()
    lead_time_days: Mapped[int | None] = integer(lo=0)


class PurchaseRequest(Base, ProjectRecord):
    __tablename__ = "purchase_requests"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    needed_by: Mapped[dt.date | None] = date()
    justification: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted approved rejected ordered")


class _ItemLine(Line):
    material_id: Mapped[uuid.UUID | None] = ref("materials")
    description: Mapped[str] = s(300, req=True)
    unit: Mapped[str] = unit(req=True)
    quantity: Mapped[Decimal] = qty(req=True)


class PurchaseRequestLine(Base, _ItemLine):
    __tablename__ = "purchase_request_lines"
    purchase_request_id: Mapped[uuid.UUID] = ref("purchase_requests", req=True)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")


class Rfq(Base, ProjectRecord):
    __tablename__ = "rfqs"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    purchase_request_id: Mapped[uuid.UUID | None] = ref("purchase_requests")
    due_date: Mapped[dt.date | None] = date()
    terms: Mapped[str | None] = long()
    status: Mapped[str] = status("draft issued closed awarded cancelled")


class RfqLine(Base, _ItemLine):
    __tablename__ = "rfq_lines"
    rfq_id: Mapped[uuid.UUID] = ref("rfqs", req=True)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")


class RfqSupplier(Base, Line):
    __tablename__ = "rfq_suppliers"
    __table_args__ = (UniqueConstraint("rfq_id", "supplier_id"),)
    rfq_id: Mapped[uuid.UUID] = ref("rfqs", req=True)
    supplier_id: Mapped[uuid.UUID] = ref("suppliers", req=True)


class Quotation(Base, ProjectRecord):
    __tablename__ = "quotations"
    number: Mapped[str] = s(40, ro=True)
    rfq_id: Mapped[uuid.UUID] = ref("rfqs", req=True)
    supplier_id: Mapped[uuid.UUID] = ref("suppliers", req=True)
    supplier_reference: Mapped[str | None] = s(80)
    quoted_on: Mapped[dt.date] = date(req=True)
    valid_until: Mapped[dt.date | None] = date()
    currency: Mapped[str] = currency(req=True)
    lead_time_days: Mapped[int | None] = integer(lo=0)
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("received awarded declined")
    total: Mapped[Decimal] = money(default=0, ro=True)


class QuotationLine(Base, Line):
    __tablename__ = "quotation_lines"
    quotation_id: Mapped[uuid.UUID] = ref("quotations", req=True)
    rfq_line_id: Mapped[uuid.UUID] = ref("rfq_lines", req=True)
    unit_price: Mapped[Decimal] = money(req=True)
    notes: Mapped[str | None] = s(300)


class PurchaseOrder(Base, ProjectRecord):
    __tablename__ = "purchase_orders"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    supplier_id: Mapped[uuid.UUID] = ref("suppliers", req=True)
    quotation_id: Mapped[uuid.UUID | None] = ref("quotations")
    order_date: Mapped[dt.date] = date(req=True)
    promised_date: Mapped[dt.date | None] = date()
    currency: Mapped[str] = currency(req=True)
    tax_recoverable: Mapped[bool] = flag(False)
    terms: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted approved issued closed cancelled rejected")
    subtotal: Mapped[Decimal] = money(default=0, ro=True)
    tax_amount: Mapped[Decimal] = money(default=0, ro=True)
    total: Mapped[Decimal] = money(default=0, ro=True)


class PurchaseOrderLine(Base, _ItemLine):
    __tablename__ = "purchase_order_lines"
    purchase_order_id: Mapped[uuid.UUID] = ref("purchase_orders", req=True)
    unit_price: Mapped[Decimal] = money(req=True)
    tax_percent: Mapped[Decimal] = pct(default=0)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    accepted_quantity: Mapped[Decimal] = qty(default=0, ro=True)
    rejected_quantity: Mapped[Decimal] = qty(default=0, ro=True)
    returned_quantity: Mapped[Decimal] = qty(default=0, ro=True)


class Delivery(Base, ProjectRecord):
    __tablename__ = "deliveries"
    number: Mapped[str] = s(40, ro=True)
    purchase_order_id: Mapped[uuid.UUID] = ref("purchase_orders", req=True)
    promised_date: Mapped[dt.date] = date(req=True)
    expected_date: Mapped[dt.date] = date(req=True)
    carrier_reference: Mapped[str | None] = s(120)
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("scheduled in_transit received cancelled")


class GoodsReceipt(Base, ProjectRecord):
    __tablename__ = "goods_receipts"
    number: Mapped[str] = s(40, ro=True)
    purchase_order_id: Mapped[uuid.UUID] = ref("purchase_orders", req=True)
    delivery_id: Mapped[uuid.UUID | None] = ref("deliveries")
    kind: Mapped[str] = choice("receipt return", "receipt")
    received_on: Mapped[dt.date] = date(req=True)
    delivery_note: Mapped[str | None] = s(120)
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("draft posted")


class GoodsReceiptLine(Base, Line):
    __tablename__ = "goods_receipt_lines"
    goods_receipt_id: Mapped[uuid.UUID] = ref("goods_receipts", req=True)
    purchase_order_line_id: Mapped[uuid.UUID] = ref("purchase_order_lines", req=True)
    accepted_quantity: Mapped[Decimal] = qty(default=0)
    rejected_quantity: Mapped[Decimal] = qty(default=0)
    reason: Mapped[str | None] = s(300)


# --- contracts, invoices, payments -------------------------------------------------------------------------


class Contract(Base, ProjectRecord):
    __tablename__ = "contracts"
    number: Mapped[str] = s(40, ro=True)
    reference: Mapped[str | None] = s(80)
    title: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("main subcontract supply consultancy other", "subcontract")
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    value: Mapped[Decimal] = money(req=True)
    currency: Mapped[str] = currency(req=True)
    start_date: Mapped[dt.date | None] = date()
    end_date: Mapped[dt.date | None] = date()
    retention_percent: Mapped[Decimal] = pct(default=0, hi=100)
    # When set, an active contract counts as committed cost on this line, like an issued purchase order.
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    scope: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted active completed terminated")
    approved_changes: Mapped[Decimal] = money(default=0, ro=True, lo=None)


class ContractParty(Base, Line):
    __tablename__ = "contract_parties"
    contract_id: Mapped[uuid.UUID] = ref("contracts", req=True)
    name: Mapped[str] = s(200, req=True)
    role: Mapped[str] = s(120, req=True)
    contact: Mapped[str | None] = s(254)


class ContractObligation(Base, ProjectRecord):
    __tablename__ = "contract_obligations"
    contract_id: Mapped[uuid.UUID] = ref("contracts", req=True)
    title: Mapped[str] = s(200, req=True)
    due_date: Mapped[dt.date] = date(req=True)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    consequence: Mapped[str | None] = s(400)
    status: Mapped[str] = status("open met missed waived")


class ChangeOrder(Base, ProjectRecord):
    __tablename__ = "change_orders"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    contract_id: Mapped[uuid.UUID | None] = ref("contracts")
    reason: Mapped[str] = long(req=True)
    origin: Mapped[str] = choice("client design site regulatory other", "other")
    currency: Mapped[str] = currency(req=True)
    schedule_impact_days: Mapped[int] = integer(default=0, lo=-1000, hi=1000)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    drawing_id: Mapped[uuid.UUID | None] = ref("documents")
    rfi_id: Mapped[uuid.UUID | None] = ref("rfis")
    status: Mapped[str] = status("draft submitted approved rejected withdrawn")
    amount: Mapped[Decimal] = money(default=0, ro=True, lo=None)
    decided_at: Mapped[dt.datetime | None] = ts(ro=True)


class ChangeOrderLine(Base, Line):
    __tablename__ = "change_order_lines"
    change_order_id: Mapped[uuid.UUID] = ref("change_orders", req=True)
    description: Mapped[str] = s(300, req=True)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    amount: Mapped[Decimal] = money(req=True, lo=None)


class Claim(Base, ProjectRecord):
    __tablename__ = "claims"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    contract_id: Mapped[uuid.UUID] = ref("contracts", req=True)
    kind: Mapped[str] = choice("time cost time_and_cost other", "cost")
    event_date: Mapped[dt.date] = date(req=True)
    notice_date: Mapped[dt.date | None] = date()
    claimed_amount: Mapped[Decimal | None] = money()
    claimed_days: Mapped[int | None] = integer(lo=0)
    description: Mapped[str] = long(req=True)
    status: Mapped[str] = status("draft notified under_review settled rejected withdrawn")
    outcome: Mapped[str | None] = long()


class Correspondence(Base, ProjectRecord):
    __tablename__ = "correspondence"
    number: Mapped[str] = s(40, ro=True)
    subject: Mapped[str] = s(240, req=True)
    direction: Mapped[str] = choice("incoming outgoing", "outgoing")
    contract_id: Mapped[uuid.UUID | None] = ref("contracts")
    counterparty: Mapped[str | None] = s(200)
    sent_on: Mapped[dt.date] = date(req=True)
    reply_due: Mapped[dt.date | None] = date()
    body: Mapped[str | None] = long()
    status: Mapped[str] = status("open answered closed")


class Invoice(Base, ProjectRecord):
    __tablename__ = "invoices"
    number: Mapped[str] = s(40, ro=True)
    direction: Mapped[str] = choice("payable receivable", "payable")
    supplier_id: Mapped[uuid.UUID] = ref("suppliers", req=True)
    supplier_reference: Mapped[str | None] = s(80)
    purchase_order_id: Mapped[uuid.UUID | None] = ref("purchase_orders")
    contract_id: Mapped[uuid.UUID | None] = ref("contracts")
    invoice_date: Mapped[dt.date] = date(req=True)
    due_date: Mapped[dt.date | None] = date()
    currency: Mapped[str] = currency(req=True)
    tax_recoverable: Mapped[bool] = flag(False)
    # Withheld from the net amount until released. Empty means "as agreed in the contract".
    retention_percent: Mapped[Decimal | None] = pct(hi=100)
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted approved rejected void")
    subtotal: Mapped[Decimal] = money(default=0, ro=True)
    tax_amount: Mapped[Decimal] = money(default=0, ro=True)
    total: Mapped[Decimal] = money(default=0, ro=True)
    paid_amount: Mapped[Decimal] = money(default=0, ro=True)
    retention_amount: Mapped[Decimal] = money(default=0, ro=True)
    retention_released: Mapped[Decimal] = money(default=0, ro=True)


class RetentionRelease(Base, ProjectRecord):
    """Permission to pay out money that was withheld on an invoice. It does not pay anything by itself."""

    __tablename__ = "retention_releases"
    number: Mapped[str] = s(40, ro=True)
    invoice_id: Mapped[uuid.UUID] = ref("invoices", req=True)
    amount: Mapped[Decimal] = money(req=True)
    reason: Mapped[str] = s(300, req=True)
    status: Mapped[str] = status("draft submitted approved rejected void")
    decided_at: Mapped[dt.datetime | None] = ts(ro=True)
    decided_by_id: Mapped[uuid.UUID | None] = ref("users", ro=True)


class InvoiceLine(Base, Line):
    __tablename__ = "invoice_lines"
    invoice_id: Mapped[uuid.UUID] = ref("invoices", req=True)
    description: Mapped[str] = s(300, req=True)
    amount: Mapped[Decimal] = money(req=True)
    tax_percent: Mapped[Decimal] = pct(default=0)
    budget_line_id: Mapped[uuid.UUID | None] = ref("budget_lines")
    purchase_order_line_id: Mapped[uuid.UUID | None] = ref("purchase_order_lines")


class Payment(Base, ProjectRecord):
    __tablename__ = "payments"
    number: Mapped[str] = s(40, ro=True)
    invoice_id: Mapped[uuid.UUID] = ref("invoices", req=True)
    paid_on: Mapped[dt.date] = date(req=True)
    amount: Mapped[Decimal] = money(req=True)
    method: Mapped[str | None] = s(80)
    reference: Mapped[str | None] = s(120)
    status: Mapped[str] = status("recorded void")
