"""Every register in the product: workflow, line items and domain rules, in one readable place."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from .. import models as m
from ..core import expr
from ..core.context import Ctx
from ..core.entitlements import require_capacity
from ..core.errors import Conflict, Forbidden, Invalid
from ..core.resource import REGISTRY, Resource, lines_of, next_number, notify, record, register, resolve
from ..core.resource import Transition as T
from . import estimating, finance, schedule


def _flow(*extra: tuple[str, T], reopen: bool = True) -> dict[str, T]:
    """The usual draft -> submitted -> approved / rejected cycle."""
    steps = {
        "submit": T("submitted", ("draft",), tone="positive"),
        "approve": T("approved", ("submitted",), "approve", tone="positive"),
        "reject": T("rejected", ("submitted",), "approve", tone="danger"),
    }
    if reopen:
        steps["reopen"] = T("draft", ("rejected", "submitted"))
    return steps | dict(extra)


# --- hooks ---------------------------------------------------------------------------------------------------


def _date_order(start: str, end: str):
    def check(ctx: Ctx, obj: Any, *_: Any) -> None:
        a, b = getattr(obj, start), getattr(obj, end)
        if a and b and b < a:
            raise Invalid(f"{end} is before {start}", details={"field": end})
    return check


def _project_saved(ctx: Ctx, project: m.Project, _lines: dict, is_new: bool) -> None:
    if is_new:
        ctx.db.add(m.ProjectMembership(organization_id=ctx.org.id, project_id=project.id, user_id=ctx.user.id,
                                       created_by_id=ctx.user.id))


def _project_before(ctx: Ctx, project: m.Project, _lines: dict, is_new: bool) -> None:
    _date_order("start_date", "target_finish")(ctx, project)
    if is_new:
        used = ctx.db.scalar(select(func.count()).select_from(m.Project).where(
            m.Project.organization_id == ctx.org.id, m.Project.deleted_at.is_(None))) or 0
        require_capacity(ctx.org.plan, "projects", used)
    else:
        original = ctx.db.scalar(select(m.Project.__table__.c.currency).where(m.Project.__table__.c.id == project.id))
        if original != project.currency and ctx.db.scalar(
                select(m.LedgerEntry.id).where(m.LedgerEntry.project_id == project.id).limit(1)):
            raise Conflict("The project currency cannot change after costs have been recorded", code="locked")


def _wbs_before(ctx: Ctx, item: m.WorkItem, *_: Any) -> None:
    parent, seen = item.parent_id, {item.id}
    while parent:
        if parent in seen:
            raise Invalid("A WBS element cannot sit inside itself", code="circular_dependency")
        seen.add(parent)
        parent = ctx.db.scalar(select(m.WorkItem.parent_id).where(m.WorkItem.id == parent))


def _activity_before(ctx: Ctx, a: m.Activity, *_: Any) -> None:
    if a.is_milestone:
        a.duration_days = 0
    if a.actual_finish and not a.actual_start:
        raise Invalid("Enter the actual start before the actual finish", details={"field": "actual_start"})
    _date_order("actual_start", "actual_finish")(ctx, a)
    if a.actual_finish and a.percent_complete < 100:
        a.percent_complete = Decimal(100)
    elif not a.actual_finish and a.percent_complete >= 100:
        a.percent_complete = Decimal(99)
    if a.progress_method == "quantity" and not a.planned_quantity:
        raise Invalid("Quantity-based progress needs a planned quantity", details={"field": "planned_quantity"})


def _reschedule(ctx: Ctx, obj: Any, *_: Any) -> None:
    schedule.recalculate(ctx)


def _dependency_before(ctx: Ctx, d: m.ActivityDependency, *_: Any) -> None:
    if d.predecessor_id == d.successor_id:
        raise Invalid("An activity cannot depend on itself", code="circular_dependency")


def _progress_before(ctx: Ctx, p: m.ProgressReport, *_: Any) -> None:
    a = ctx.db.get(m.Activity, p.activity_id)
    assert a
    if a.progress_method == "quantity":
        if p.quantity_done is None:
            raise Invalid(f"{a.code} is measured by quantity: enter the quantity completed to date",
                          details={"field": "quantity_done"})
        p.percent_complete = min(Decimal(100), (p.quantity_done * 100 / (a.planned_quantity or 1))
                                 .quantize(Decimal("0.0001")))
    elif p.percent_complete is None:
        raise Invalid("Enter the percent complete", details={"field": "percent_complete"})
    elif a.progress_method == "milestone" and p.percent_complete not in (0, 100):
        raise Invalid(f"{a.code} is measured by milestone: progress is either 0 or 100")


def _progress_approved(ctx: Ctx, p: m.ProgressReport, _data: dict) -> None:
    """Only this step moves an activity. Dates it has to fill in are written to the audit log as such."""
    a = ctx.db.scalar(select(m.Activity).where(m.Activity.id == p.activity_id).with_for_update(key_share=True))
    assert a and p.percent_complete is not None
    changes = {"percent_complete": [str(a.percent_complete), str(p.percent_complete)],
               "progress_report": [None, str(p.id)]}
    a.percent_complete, a.remaining_days = p.percent_complete, None
    if p.percent_complete > 0 and not a.actual_start:
        a.actual_start = p.as_of
        changes["actual_start"] = [None, f"{p.as_of} (taken from the progress report date)"]
    if p.percent_complete >= 100:
        a.actual_finish = max(p.as_of, a.actual_start or p.as_of)
        changes["actual_finish"] = [None, str(a.actual_finish)]
    elif a.actual_finish:
        changes["actual_finish"] = [str(a.actual_finish), None]
        a.actual_finish = None
    ctx.db.flush()
    record(ctx, "progress_approved", a, changes)
    schedule.recalculate(ctx)


def _set(**values: Any):
    def hook(ctx: Ctx, obj: Any, _data: dict) -> None:
        for name, value in values.items():
            setattr(obj, name, value() if callable(value) else value)
    return hook


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _template_before(ctx: Ctx, t: m.CalculationTemplate, *_: Any) -> None:
    expr.parse(t.formula)


def _no_self_payment_edit(ctx: Ctx, pay: m.Payment, lines: dict, is_new: bool) -> None:
    if not is_new:
        raise Conflict("Payments cannot be edited. Void this one and record it again.", code="locked")


def _quotation_before(ctx: Ctx, q: m.Quotation, lines: dict[str, list[Any]], _new: bool) -> None:
    wanted = {line.id: line for line in lines_of(ctx, REGISTRY["rfqs"], "lines", [q.rfq_id])}
    total = Decimal(0)
    for line in lines["lines"]:
        if line.rfq_line_id not in wanted:
            raise Invalid("A quotation line refers to a different RFQ")
        total += finance.rnd(ctx, wanted[line.rfq_line_id].quantity * line.unit_price, q.currency)
    invited = select(m.RfqSupplier.id).where(m.RfqSupplier.rfq_id == q.rfq_id, m.RfqSupplier.supplier_id == q.supplier_id)
    if not ctx.db.scalar(invited):
        raise Invalid("This supplier was not invited to the RFQ", details={"field": "supplier_id"})
    q.total = total


def _award(ctx: Ctx, q: m.Quotation, _data: dict) -> None:
    """Award creates a draft purchase order from the quoted prices; nothing is ordered until it is issued."""
    rfq = ctx.db.scalar(select(m.Rfq).where(m.Rfq.id == q.rfq_id).with_for_update(key_share=True))
    assert rfq
    if rfq.status not in ("issued", "closed"):
        raise Conflict(f"{rfq.number} is {rfq.status}", code="invalid_state")
    prices = {line.rfq_line_id: line for line in lines_of(ctx, REGISTRY["quotations"], "lines", [q.id])}
    if not prices:
        raise Invalid("The quotation has no prices")
    today = finance.today(ctx)
    po = m.PurchaseOrder(
        id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id,
        number=next_number(ctx, "PO"), title=rfq.title, supplier_id=q.supplier_id, quotation_id=q.id,
        order_date=today, currency=q.currency, status="draft", terms=rfq.terms,
        promised_date=today + dt.timedelta(days=q.lead_time_days) if q.lead_time_days is not None else None)
    ctx.db.add(po)
    ctx.db.flush()
    lines = [m.PurchaseOrderLine(
        organization_id=ctx.org.id, purchase_order_id=po.id, position=n, material_id=r.material_id,
        description=r.description, unit=r.unit, quantity=r.quantity, unit_price=prices[r.id].unit_price,
        tax_percent=Decimal(0), budget_line_id=r.budget_line_id, activity_id=r.activity_id)
        for n, r in enumerate(lines_of(ctx, REGISTRY["rfqs"], "lines", [rfq.id])) if r.id in prices]
    ctx.db.add_all(lines)
    finance.total_order(ctx, po, {"lines": lines}, True)
    rfq.status = "awarded"
    for other in ctx.db.scalars(select(m.Quotation).where(
            m.Quotation.rfq_id == rfq.id, m.Quotation.id != q.id, m.Quotation.status == "received")):
        other.status = "declined"
    if rfq.purchase_request_id and (pr := ctx.db.get(m.PurchaseRequest, rfq.purchase_request_id)):
        pr.status = "ordered"
    ctx.db.flush()
    record(ctx, "awarded", rfq, {"purchase_order": [None, po.number]})
    record(ctx, "created", po, {"from_quotation": [None, q.number]})


def _rfq_issue(ctx: Ctx, rfq: m.Rfq, _data: dict) -> None:
    res = REGISTRY["rfqs"]
    if not lines_of(ctx, res, "lines", [rfq.id]) or not lines_of(ctx, res, "suppliers", [rfq.id]):
        raise Invalid("Add at least one line and one supplier first")


def _order_approved_supplier(ctx: Ctx, po: m.PurchaseOrder, data: dict) -> None:
    supplier = ctx.db.get(m.Supplier, po.supplier_id)
    if supplier and supplier.status == "suspended":
        raise Conflict(f"{supplier.name} is suspended", code="invalid_state")
    finance.issue_order(ctx, po, data)


def _transmittal_send(ctx: Ctx, tr: m.Transmittal, _data: dict) -> None:
    """Write down exactly which revision of every document goes out. Later revisions do not change this record."""
    items = lines_of(ctx, REGISTRY["transmittals"], "items", [tr.id])
    if not items:
        raise Invalid("Add at least one document first")
    if len({i.document_id for i in items}) < len(items):
        raise Invalid("A document is listed twice")
    for item in items:
        doc = ctx.db.get(m.Document, item.document_id)
        assert doc
        rev = ctx.db.get(m.DocumentRevision, doc.current_revision_id) if doc.current_revision_id else None
        if rev is None and tr.purpose == "approval":
            rev = ctx.db.scalars(select(m.DocumentRevision).where(
                m.DocumentRevision.document_id == doc.id, m.DocumentRevision.status == "in_review",
                m.DocumentRevision.deleted_at.is_(None)).order_by(m.DocumentRevision.created_at.desc())).first()
        if rev is None:
            raise Invalid(f"{doc.number} has no approved revision. Unapproved documents can only be sent for approval")
        item.revision_id, item.revision_label, item.sha256 = rev.id, rev.label, rev.sha256
    tr.sent_at = _now()


def _issue_before(ctx: Ctx, issue: m.ModelIssue, *_: Any) -> None:
    issue.guid = issue.guid or str(uuid.uuid4())
    issue.bcf = issue.bcf or {}


def _delivery_before(ctx: Ctx, d: m.Delivery, *_: Any) -> None:
    po = ctx.db.get(m.PurchaseOrder, d.purchase_order_id)
    if po and po.status not in ("issued", "closed"):
        raise Conflict(f"{po.number} has not been issued", code="invalid_state")


def _inspection_before(ctx: Ctx, i: m.Inspection, lines: dict[str, list[Any]], is_new: bool) -> None:
    if is_new and i.checklist_template_id and not lines["items"]:
        for n, t in enumerate(lines_of(ctx, REGISTRY["checklist_templates"], "items", [i.checklist_template_id])):
            ctx.db.add(m.InspectionItem(organization_id=ctx.org.id, inspection_id=i.id, position=n,
                                        requirement=t.requirement, acceptance=t.acceptance,
                                        is_critical=t.is_critical, result="pending"))


def _inspection_items(ctx: Ctx, i: m.Inspection) -> list[Any]:
    items = lines_of(ctx, REGISTRY["inspections"], "items", [i.id])
    if not items:
        raise Invalid("The inspection has no checklist items")
    if any(x.result == "pending" for x in items):
        raise Invalid("Record a result for every checklist item first")
    return items


def _inspection_pass(ctx: Ctx, i: m.Inspection, _data: dict) -> None:
    if any(x.result == "fail" for x in _inspection_items(ctx, i)):
        raise Invalid("An inspection with failed items cannot pass")


def _inspection_fail(ctx: Ctx, i: m.Inspection, _data: dict) -> None:
    """Each failed item opens a defect that points back to this inspection."""
    failed = [x for x in _inspection_items(ctx, i) if x.result == "fail"]
    if not failed:
        raise Invalid("Mark at least one checklist item as failed")
    for x in failed:
        d = m.Defect(id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id,
                     created_by_id=ctx.user.id, number=next_number(ctx, "DEF"), title=x.requirement[:200],
                     description=x.remark, severity="critical" if x.is_critical else "minor", location=i.location,
                     activity_id=i.activity_id, inspection_id=i.id, status="open")
        ctx.db.add(d)
        ctx.db.flush()
        record(ctx, "created", d, {"inspection": [None, i.number]})


def _rfi_response_saved(ctx: Ctx, r: m.RfiResponse, _lines: dict, is_new: bool) -> None:
    rfi = ctx.db.scalar(select(m.Rfi).where(m.Rfi.id == r.rfi_id).with_for_update(key_share=True))
    assert rfi
    if rfi.status not in ("open", "answered"):
        raise Conflict(f"{rfi.number} is {rfi.status}", code="invalid_state")
    if r.is_official and is_new:
        if ctx.user.id != rfi.assignee_id and not ctx.can("collaboration.approve"):
            raise Forbidden("Only the assignee or an approver can give the official answer")
        rfi.status, rfi.answered_at = "answered", _now()
        ctx.db.flush()
        record(ctx, "answered", rfi)
        if rfi.created_by_id:
            notify(ctx, [rfi.created_by_id], "rfi_answered", rfi)


def _revision_approved(ctx: Ctx, rev: m.DocumentRevision, _data: dict) -> None:
    doc = ctx.db.scalar(select(m.Document).where(m.Document.id == rev.document_id).with_for_update(key_share=True))
    assert doc
    for old in ctx.db.scalars(select(m.DocumentRevision).where(
            m.DocumentRevision.document_id == doc.id, m.DocumentRevision.id != rev.id,
            m.DocumentRevision.status == "approved", m.DocumentRevision.deleted_at.is_(None))):
        old.status = "superseded"
        ctx.db.flush()
        record(ctx, "superseded", old, {"by": [None, rev.label]})
    doc.current_revision_id = rev.id
    ctx.db.flush()


def _assignment_before(ctx: Ctx, a: m.Assignment, *_: Any) -> None:
    if bool(a.person_id) == bool(a.equipment_id):
        raise Invalid("Choose either a person or a piece of equipment")
    _date_order("start_date", "end_date")(ctx, a)


def _person_day_limit(ctx: Ctx, t: m.Timesheet, *_: Any) -> None:
    others = ctx.db.scalar(select(func.coalesce(func.sum(m.Timesheet.hours + m.Timesheet.overtime_hours), 0)).where(
        m.Timesheet.person_id == t.person_id, m.Timesheet.work_date == t.work_date, m.Timesheet.id != t.id,
        m.Timesheet.deleted_at.is_(None), m.Timesheet.status != "rejected")) or Decimal(0)
    if others + t.hours + t.overtime_hours > 24:
        raise Invalid("More than 24 hours are recorded for this person on that day")


def _risk_before(ctx: Ctx, r: m.ProjectRisk, *_: Any) -> None:
    r.score = r.probability * r.impact


def _receipt_before(ctx: Ctx, r: m.GoodsReceipt, *_: Any) -> None:
    if r.delivery_id:
        d = ctx.db.get(m.Delivery, r.delivery_id)
        if d and d.purchase_order_id != r.purchase_order_id:
            raise Invalid("That delivery belongs to a different purchase order")


def _own_comment(ctx: Ctx, c: m.Comment, _lines: dict, is_new: bool) -> None:
    resolve(ctx, c.entity_type, c.entity_id)
    if not is_new and c.created_by_id != ctx.user.id:
        raise Forbidden("Only the author can edit a comment")


# --- projects and planning -----------------------------------------------------------------------------------

register(Resource(
    m.Project, "project", "Project", sort="name", search=("code", "name", "client_name", "location"),
    operations=("create", "update"), before_save=_project_before, after_save=_project_saved,
    editable=("planning", "active", "on_hold", "completed"),
    transitions={
        "activate": T("active", ("planning", "on_hold", "completed"), tone="positive"),
        "hold": T("on_hold", ("planning", "active")),
        "complete": T("completed", ("active",), tone="positive"),
        "archive": T("archived", ("planning", "on_hold", "completed"), tone="danger"),
        "restore": T("planning", ("archived",)),
    }))
register(Resource(m.ProjectPhase, "planning", "Phase", sort="sequence",
                  before_save=_date_order("start_date", "end_date"),
                  transitions={"start": T("active", ("planned",)), "complete": T("completed", ("active",)),
                               "reopen": T("active", ("completed",))}))
register(Resource(m.Stakeholder, "project", "Stakeholder", sort="name", search=("name", "organization_name", "role")))
register(Resource(m.WorkItem, "planning", "WBS element", sort="code", before_save=_wbs_before,
                  editable=("draft",), transitions={
                      "approve": T("approved", ("draft",), "approve", tone="positive"),
                      "reopen": T("draft", ("approved", "closed"), "approve"),
                      "close": T("closed", ("approved",))}))
register(Resource(m.Activity, "planning", "Activity", sort="code", before_save=_activity_before,
                  after_save=_reschedule, after_delete=_reschedule, offline=True))
register(Resource(m.ActivityDependency, "planning", "Dependency", title="kind", before_save=_dependency_before,
                  after_save=_reschedule, after_delete=_reschedule))
register(Resource(m.ScheduleBaseline, "planning", "Baseline", write="approve", operations=("create",),
                  after_save=lambda ctx, b, lines, new: schedule.set_baseline(ctx, b)))
register(Resource(
    m.ProgressReport, "planning", "Progress report", title="as_of", search=("notes",), sort="-as_of", offline=True,
    editable=("reported",), before_save=_progress_before,
    transitions={
        "review": T("reviewed", ("reported",), "approve"),
        "approve": T("approved", ("reported", "reviewed"), "approve", {"decision_note": False}, _progress_approved,
                     "positive"),
        "reject": T("rejected", ("reported", "reviewed"), "approve", {"decision_note": True}, tone="danger"),
    }))
register(Resource(
    m.Task, "planning", "Task", title="title", sort="due_date", offline=True,
    transitions={
        "start": T("in_progress", ("todo", "blocked")),
        "block": T("blocked", ("todo", "in_progress"), tone="danger"),
        "complete": T("done", ("todo", "in_progress", "blocked"), hook=_set(completed_at=_now), tone="positive"),
        "cancel": T("cancelled", ("todo", "in_progress", "blocked"), tone="danger"),
        "reopen": T("todo", ("done", "cancelled"), hook=_set(completed_at=None)),
    }))

# --- estimating and cost -------------------------------------------------------------------------------------

register(Resource(m.CatalogItem, "estimating", "Catalog item", title="description", sort="code"))
register(Resource(m.CalculationTemplate, "estimating", "Calculation template", sort="name",
                  before_save=_template_before))
register(Resource(m.Estimate, "estimating", "Estimate", prefix="EST", editable=("draft",),
                  after_save=estimating.estimate_saved, transitions={
                      "submit": T("submitted", ("draft",), tone="positive"),
                      "approve": T("approved", ("submitted",), "approve", hook=estimating.approve, tone="positive"),
                      "reject": T("rejected", ("submitted",), "approve", tone="danger")}))
register(Resource(m.EstimateLine, "estimating", "BoQ item", title="description", sort="position",
                  search=("code", "description", "section"), lines={"measurements": m.Measurement},
                  before_save=estimating.price_line, after_save=estimating.line_saved,
                  after_delete=estimating.line_deleted))
register(Resource(m.Budget, "cost", "Budget", editable=("draft",), transitions={
    "submit": T("submitted", ("draft",), hook=finance.approve_budget, tone="positive"),
    "approve": T("approved", ("submitted",), "approve", hook=finance.approve_budget, tone="positive"),
    "reopen": T("draft", ("submitted",))}))
register(Resource(m.BudgetLine, "cost", "Budget line", sort="position", before_save=finance.guard_budget_line,
                  after_delete=finance.budget_line_deleted))
register(Resource(m.BudgetRevision, "cost", "Budget revision", title="title", prefix="BR", editable=("draft",),
                  lines={"lines": m.BudgetRevisionLine},
                  transitions=_flow(("approve", T("approved", ("submitted",), "approve",
                                                  hook=finance.approve_revision, tone="positive")))))
register(Resource(m.Expense, "cost", "Expense", title="description", prefix="EXP", editable=("draft",),
                  sort="-expense_date",
                  transitions=_flow(
                      ("approve", T("approved", ("submitted",), "approve", hook=finance.approve_expense,
                                    tone="positive")),
                      ("void", T("void", ("approved",), "approve",
                                 hook=lambda c, o, d: finance.reverse(c, o, "Voided"), tone="danger")))))
register(Resource(m.Invoice, "cost", "Invoice", title="supplier_reference", prefix="INV", editable=("draft",),
                  sort="-invoice_date", lines={"lines": m.InvoiceLine}, before_save=finance.total_invoice,
                  transitions=_flow(
                      ("submit", T("submitted", ("draft",), hook=finance.submit_invoice, tone="positive")),
                      ("approve", T("approved", ("submitted",), "approve", hook=finance.approve_invoice,
                                    tone="positive")),
                      ("void", T("void", ("approved",), "approve", hook=finance.void_invoice, tone="danger")))))
register(Resource(m.Payment, "cost", "Payment", title="reference", prefix="PAY", write="approve", sort="-paid_on",
                  operations=("create",), before_save=_no_self_payment_edit, after_save=finance.record_payment,
                  transitions={"void": T("void", ("recorded",), "approve", hook=finance.void_payment, tone="danger")}))
register(Resource(m.RetentionRelease, "cost", "Retention release", title="reason", prefix="RET", editable=("draft",),
                  before_save=finance.check_release, transitions=_flow(
                      ("approve", T("approved", ("submitted",), "approve", hook=finance.approve_release,
                                    tone="positive")),
                      ("void", T("void", ("approved",), "approve", hook=finance.void_release, tone="danger")))))

# --- procurement ---------------------------------------------------------------------------------------------

register(Resource(m.Supplier, "procurement", "Company", sort="name", search=("name", "trade", "contact_name"),
                  transitions={"approve": T("approved", ("prospective", "suspended"), "approve", tone="positive"),
                               "suspend": T("suspended", ("prospective", "approved"), "approve", tone="danger")}))
register(Resource(m.Material, "procurement", "Material", sort="code", search=("code", "name", "category")))
register(Resource(m.PurchaseRequest, "procurement", "Purchase request", title="title", prefix="PR",
                  editable=("draft",), lines={"lines": m.PurchaseRequestLine},
                  transitions=_flow(("submit", T("submitted", ("draft",), hook=finance.require_lines,
                                                 tone="positive")))))
register(Resource(m.Rfq, "procurement", "RFQ", title="title", prefix="RFQ", editable=("draft",),
                  lines={"lines": m.RfqLine, "suppliers": m.RfqSupplier}, transitions={
                      "issue": T("issued", ("draft",), hook=_rfq_issue, tone="positive"),
                      "close": T("closed", ("issued",)),
                      "cancel": T("cancelled", ("draft", "issued", "closed"), tone="danger")}))
register(Resource(m.Quotation, "procurement", "Quotation", title="supplier_reference", prefix="QUO",
                  editable=("received",), lines={"lines": m.QuotationLine}, before_save=_quotation_before,
                  transitions={"award": T("awarded", ("received",), "approve", hook=_award, tone="positive"),
                               "decline": T("declined", ("received",), "approve", tone="danger")}))
register(Resource(m.PurchaseOrder, "procurement", "Purchase order", title="title", prefix="PO", editable=("draft",),
                  lines={"lines": m.PurchaseOrderLine}, before_save=finance.total_order,
                  transitions=_flow(
                      ("submit", T("submitted", ("draft",), hook=finance.require_lines, tone="positive")),
                      ("issue", T("issued", ("approved",), hook=_order_approved_supplier, tone="positive")),
                      ("close", T("closed", ("issued",), hook=finance.close_order)),
                      ("cancel", T("cancelled", ("draft", "submitted", "approved", "issued"), "approve",
                                   hook=finance.cancel_order, tone="danger")))))
register(Resource(m.Delivery, "procurement", "Delivery", title="carrier_reference", prefix="DEL",
                  sort="expected_date", editable=("scheduled", "in_transit"), before_save=_delivery_before,
                  transitions={"dispatch": T("in_transit", ("scheduled",)),
                               "cancel": T("cancelled", ("scheduled", "in_transit"), tone="danger")}))
# Receiving happens on site, so it follows the site permission rather than procurement.
register(Resource(m.GoodsReceipt, "site", "Goods receipt", title="delivery_note", prefix="GRN", editable=("draft",),
                  sort="-received_on", lines={"lines": m.GoodsReceiptLine}, before_save=_receipt_before, offline=True,
                  transitions={"post": T("posted", ("draft",), hook=finance.post_receipt, tone="positive")}))

# --- contracts -----------------------------------------------------------------------------------------------

register(Resource(m.Contract, "contracts", "Contract", title="title", prefix="CON", editable=("draft",),
                  search=("number", "title", "reference"), lines={"parties": m.ContractParty},
                  before_save=finance.contract_before, transitions={
                      "submit": T("submitted", ("draft",), tone="positive"),
                      "activate": T("active", ("submitted",), "approve", hook=finance.activate_contract,
                                    tone="positive"),
                      "reopen": T("draft", ("submitted",)),
                      "complete": T("completed", ("active",), "approve", hook=finance.end_contract),
                      "terminate": T("terminated", ("active",), "approve", hook=finance.end_contract, tone="danger")}))
register(Resource(m.ContractObligation, "contracts", "Obligation", title="title", sort="due_date", transitions={
    "meet": T("met", ("open", "missed"), tone="positive"), "miss": T("missed", ("open",), tone="danger"),
    "waive": T("waived", ("open", "missed"), "approve")}))
register(Resource(m.ChangeOrder, "contracts", "Change order", title="title", prefix="CO", editable=("draft",),
                  lines={"lines": m.ChangeOrderLine}, before_save=finance.total_change_order,
                  transitions=_flow(
                      ("approve", T("approved", ("submitted",), "approve", hook=finance.approve_change_order,
                                    tone="positive")),
                      ("withdraw", T("withdrawn", ("draft", "submitted"), tone="danger")))))
register(Resource(m.Claim, "contracts", "Claim", title="title", prefix="CLM",
                  editable=("draft", "notified", "under_review"), transitions={
                      "notify": T("notified", ("draft",), fields={"notice_date": True}),
                      "review": T("under_review", ("notified",)),
                      "settle": T("settled", ("under_review",), "approve", {"outcome": True}, tone="positive"),
                      "reject": T("rejected", ("under_review",), "approve", {"outcome": True}, tone="danger"),
                      "withdraw": T("withdrawn", ("draft", "notified", "under_review"))}))
register(Resource(m.Correspondence, "contracts", "Correspondence", title="subject", prefix="COR", sort="-sent_on",
                  transitions={"answer": T("answered", ("open",)), "close": T("closed", ("open", "answered"))}))

# --- site and workforce --------------------------------------------------------------------------------------

register(Resource(
    m.DailyReport, "site", "Daily report", title="report_date", prefix="DR", search=("number", "summary", "delays"),
    sort="-report_date", editable=("draft", "rejected"), offline=True,
    lines={"workforce": m.WorkforceEntry, "equipment": m.EquipmentUsage, "materials": m.MaterialConsumption},
    transitions={"submit": T("submitted", ("draft", "rejected"), tone="positive"),
                 "approve": T("approved", ("submitted",), "approve", tone="positive"),
                 "reject": T("rejected", ("submitted",), "approve", tone="danger")}))
register(Resource(m.SiteObservation, "site", "Site observation", title="title", prefix="OBS", sort="-observed_at",
                  offline=True, transitions={"resolve": T("resolved", ("open",), tone="positive"),
                                             "reopen": T("open", ("resolved",))}))
register(Resource(m.Equipment, "workforce", "Equipment", sort="code", transitions={
    "maintain": T("maintenance", ("available",)), "return_to_service": T("available", ("maintenance", "retired")),
    "retire": T("retired", ("available", "maintenance"), tone="danger")}))
register(Resource(m.Person, "workforce", "Person", sort="name", search=("name", "trade")))
register(Resource(m.Certification, "workforce", "Certification", sort="expires_on",
                  before_save=_date_order("issued_on", "expires_on")))
register(Resource(m.Assignment, "workforce", "Assignment", title="notes", sort="start_date",
                  before_save=_assignment_before))
register(Resource(m.Timesheet, "workforce", "Timesheet", title="work_date", search=("notes",), sort="-work_date",
                  editable=("draft",), before_save=_person_day_limit, transitions={
                      "submit": T("submitted", ("draft",)), "approve": T("approved", ("submitted",), tone="positive"),
                      "reject": T("rejected", ("submitted",), tone="danger"),
                      "reopen": T("draft", ("submitted", "rejected"))}))

# --- documents and collaboration -----------------------------------------------------------------------------

register(Resource(m.Document, "documents", "Document", title="title", sort="number",
                  search=("number", "title", "discipline", "category")))
register(Resource(m.DocumentRevision, "documents", "Revision", title="label", operations=(), transitions={
    "approve": T("approved", ("in_review",), "approve", hook=_revision_approved, tone="positive"),
    "reject": T("rejected", ("in_review",), "approve", tone="danger")}))
register(Resource(m.Transmittal, "documents", "Transmittal", title="subject", prefix="TRM", editable=("draft",),
                  search=("number", "subject", "recipient"), lines={"items": m.TransmittalItem}, transitions={
                      "send": T("sent", ("draft",), hook=_transmittal_send, tone="positive"),
                      "acknowledge": T("acknowledged", ("sent",), fields={
                          "acknowledged_by": True, "acknowledged_on": True}, tone="positive"),
                      "void": T("void", ("draft", "sent"), tone="danger")}))
register(Resource(m.ModelIssue, "collaboration", "Model issue", title="title", prefix="MI", before_save=_issue_before,
                  search=("number", "title", "description"), transitions={
                      "start": T("in_progress", ("open",)),
                      "resolve": T("resolved", ("open", "in_progress"), tone="positive"),
                      "close": T("closed", ("open", "in_progress", "resolved")),
                      "reopen": T("open", ("resolved", "closed"))}))
register(Resource(m.Rfi, "collaboration", "RFI", title="subject", prefix="RFI", editable=("draft", "open"),
                  search=("number", "subject", "question"), transitions={
                      "open": T("open", ("draft",), tone="positive"),
                      "close": T("closed", ("answered",), tone="positive"),
                      "reopen": T("open", ("answered", "closed"), hook=_set(answered_at=None)),
                      "void": T("void", ("draft", "open"), tone="danger")}))
register(Resource(m.RfiResponse, "collaboration", "RFI response", title="body", operations=("create",),
                  sort="created_at", after_save=_rfi_response_saved))


def _next_submittal_revision(ctx: Ctx, sub: m.Submittal, _data: dict) -> None:
    sub.revision += 1


register(Resource(m.Submittal, "collaboration", "Submittal", title="title", prefix="SUB", editable=("draft",),
                  transitions={
                      "submit": T("submitted", ("draft",), tone="positive"),
                      "approve": T("approved", ("submitted",), "approve", tone="positive"),
                      "approve_as_noted": T("approved_as_noted", ("submitted",), "approve", tone="positive"),
                      "request_revision": T("revise_and_resubmit", ("submitted",), "approve"),
                      "reject": T("rejected", ("submitted",), "approve", tone="danger"),
                      "revise": T("draft", ("revise_and_resubmit", "rejected"), hook=_next_submittal_revision)}))
register(Resource(m.Comment, "project", "Comment", title="body", write="read", sort="created_at",
                  before_save=_own_comment, operations=("create", "update")))

# --- quality, safety, handover, risk -------------------------------------------------------------------------

register(Resource(m.ChecklistTemplate, "quality", "Checklist", sort="name",
                  lines={"items": m.ChecklistTemplateItem}))
register(Resource(m.Inspection, "quality", "Inspection", title="title", prefix="INS", editable=("planned",),
                  lines={"items": m.InspectionItem}, before_save=_inspection_before, offline=True, transitions={
                      "pass": T("passed", ("planned",), fields={"inspected_on": True}, hook=_inspection_pass,
                                tone="positive"),
                      "fail": T("failed", ("planned",), fields={"inspected_on": True}, hook=_inspection_fail,
                                tone="danger"),
                      "cancel": T("cancelled", ("planned",))}))
register(Resource(m.Defect, "quality", "Defect", title="title", prefix="DEF", editable=("open", "fixed"),
                  offline=True, transitions={
                      "fix": T("fixed", ("open",)), "verify": T("verified", ("fixed",), "approve", tone="positive"),
                      "reopen": T("open", ("fixed", "verified")), "void": T("void", ("open",), "approve",
                                                                            tone="danger")}))
register(Resource(m.NonConformance, "quality", "Non-conformance", title="title", prefix="NCR",
                  editable=("open", "under_review"), transitions={
                      "review": T("under_review", ("open",)),
                      "resolve": T("resolved", ("under_review",), fields={"root_cause": True, "disposition": True}),
                      "close": T("closed", ("resolved",), "approve", tone="positive"),
                      "reopen": T("open", ("resolved", "closed"), "approve")}))
register(Resource(m.CorrectiveAction, "quality", "Corrective action", title="title", prefix="CA",
                  editable=("open", "done"), transitions={
                      "complete": T("done", ("open",)),
                      "verify": T("verified", ("done",), "approve", {"verification_note": True}, tone="positive"),
                      "reopen": T("open", ("done", "verified"))}))
register(Resource(m.Hazard, "safety", "Hazard", title="title", prefix="HAZ", editable=("open", "controlled"),
                  lines={"assessments": m.RiskAssessment}, transitions={
                      "control": T("controlled", ("open",), hook=finance.require_lines, tone="positive"),
                      "close": T("closed", ("open", "controlled"), "approve"),
                      "reopen": T("open", ("controlled", "closed"))}))
register(Resource(m.Incident, "safety", "Incident", title="title", prefix="INC", sort="-occurred_at", offline=True,
                  editable=("reported", "investigating"), transitions={
                      "investigate": T("investigating", ("reported",)),
                      "close": T("closed", ("investigating",), "approve", {"root_cause": True}, tone="positive"),
                      "reopen": T("investigating", ("closed",), "approve")}))
register(Resource(m.HandoverItem, "handover", "Handover item", title="title", sort="due_date",
                  editable=("pending", "ready", "rejected"), transitions={
                      "ready": T("ready", ("pending", "rejected")),
                      "accept": T("accepted", ("ready",), "approve", tone="positive"),
                      "reject": T("rejected", ("ready",), "approve", tone="danger")}))
register(Resource(m.Asset, "handover", "Asset", sort="tag", search=("tag", "name", "serial_number")))
register(Resource(m.ProjectRisk, "risk", "Risk", title="title", prefix="RSK", sort="-score",
                  editable=("open", "mitigating"), before_save=_risk_before, transitions={
                      "mitigate": T("mitigating", ("open",), fields={"mitigation": True}),
                      "close": T("closed", ("open", "mitigating"), tone="positive"),
                      "occur": T("occurred", ("open", "mitigating"), tone="danger"),
                      "reopen": T("open", ("closed", "occurred"))}))

# --- organization reference data -----------------------------------------------------------------------------

for model, label, title in ((m.Holiday, "Holiday", "name"), (m.TaxRate, "Tax rate", "name"),
                            (m.ExchangeRate, "Exchange rate", "source")):
    register(Resource(model, "org", label, title=title, write="settings",
                      sort={"holidays": "day", "tax_rates": "name"}.get(model.__tablename__, "-effective_on")))
