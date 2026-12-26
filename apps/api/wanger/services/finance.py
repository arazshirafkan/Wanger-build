"""Cost ledger and cost control. See docs/FINANCIAL_MODEL.md for the definitions used here."""

import datetime as dt
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, inspect, select

from ..core.context import Ctx
from ..core.errors import Conflict, Forbidden, Invalid
from ..core.money import ZERO, percent_of, round_money
from ..core.resource import REGISTRY, lines_of, next_number, record
from ..models import (
    AuditLog,
    Budget,
    BudgetLine,
    BudgetRevision,
    BudgetRevisionLine,
    ChangeOrder,
    Contract,
    Delivery,
    ExchangeRate,
    Expense,
    GoodsReceipt,
    Invoice,
    InvoiceLine,
    LedgerEntry,
    Payment,
    PurchaseOrder,
    PurchaseOrderLine,
)


def rnd(ctx: Ctx, amount: Decimal, currency: str) -> Decimal:
    return round_money(amount, currency, ctx.org.rounding)


def today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def exchange_rate(ctx: Ctx, source: str, target: str, on: dt.date) -> tuple[Decimal, str]:
    """Rate in force on a date, with a description of where it came from. Never guesses."""
    if source == target:
        return Decimal(1), "same currency"
    row = ctx.db.scalars(
        select(ExchangeRate)
        .where(ExchangeRate.organization_id == ctx.org.id, ExchangeRate.deleted_at.is_(None),
               ExchangeRate.effective_on <= on,
               ((ExchangeRate.base == source) & (ExchangeRate.quote == target))
               | ((ExchangeRate.base == target) & (ExchangeRate.quote == source)))
        .order_by(ExchangeRate.effective_on.desc(), (ExchangeRate.base == source).desc(),
                  ExchangeRate.created_at.desc())
    ).first()
    if row is None or row.rate == 0:
        raise Invalid(f"No {source} to {target} exchange rate is recorded for {on} or earlier. Add one in "
                      "organization settings.", code="exchange_rate_missing",
                      details={"base": source, "quote": target, "on": on.isoformat()})
    if row.base == source:
        return row.rate, f"{row.source}, effective {row.effective_on}"
    rate = (Decimal(1) / row.rate).quantize(Decimal("1e-10"))
    return rate, f"inverse of {row.base}/{row.quote} {row.rate.normalize():f}: {row.source}, effective {row.effective_on}"


def post(ctx: Ctx, kind: str, source: Any, amount: Decimal, currency: str, on: dt.date, description: str,
         budget_line_id: uuid.UUID | None = None, against_commitment: bool = False) -> LedgerEntry | None:
    assert ctx.project
    if amount == 0:
        return None
    rate, rate_source = exchange_rate(ctx, currency, ctx.project.currency, on)
    entry = LedgerEntry(
        organization_id=ctx.org.id, project_id=ctx.project_id, kind=kind, budget_line_id=budget_line_id,
        occurred_on=on, amount=amount, currency=currency, exchange_rate=rate, rate_source=rate_source,
        project_amount=rnd(ctx, amount * rate, ctx.project.currency), source_type=source.__tablename__,
        source_id=source.id, against_commitment=against_commitment, description=description[:300],
        actor_id=ctx.user.id)
    ctx.db.add(entry)
    return entry


def reverse(ctx: Ctx, source: Any, reason: str) -> None:
    """Cancel every open entry of a source with mirrored entries at the original rate."""
    entries = list(ctx.db.scalars(select(LedgerEntry).where(LedgerEntry.source_id == source.id)))
    reversed_ids = {e.reverses_id for e in entries}
    for e in entries:
        if e.reverses_id is None and e.id not in reversed_ids:
            ctx.db.add(LedgerEntry(
                organization_id=e.organization_id, project_id=e.project_id, kind=e.kind,
                budget_line_id=e.budget_line_id, occurred_on=today(), amount=-e.amount, currency=e.currency,
                exchange_rate=e.exchange_rate, rate_source=e.rate_source, project_amount=-e.project_amount,
                source_type=e.source_type, source_id=e.source_id, against_commitment=e.against_commitment,
                reverses_id=e.id, description=f"{reason}: {e.description}"[:300], actor_id=ctx.user.id))


# --- purchase orders and receipts ----------------------------------------------------------------------------


def _line_cost(ctx: Ctx, net: Decimal, tax_percent: Decimal, currency: str, recoverable: bool) -> Decimal:
    return net if recoverable else net + rnd(ctx, percent_of(net, tax_percent), currency)


def total_order(ctx: Ctx, po: PurchaseOrder, lines: dict[str, list[Any]], _new: bool) -> None:
    nets = [(rnd(ctx, line.quantity * line.unit_price, po.currency), line.tax_percent) for line in lines["lines"]]
    po.subtotal = sum((n for n, _ in nets), ZERO)
    po.tax_amount = sum((rnd(ctx, percent_of(n, t), po.currency) for n, t in nets), ZERO)
    po.total = po.subtotal + po.tax_amount


def require_lines(ctx: Ctx, obj: Any, _data: dict) -> None:
    res = REGISTRY[obj.__tablename__]
    if not any(lines_of(ctx, res, key, [obj.id]) for key in res.lines):
        raise Invalid("Add at least one line first")


def issue_order(ctx: Ctx, po: PurchaseOrder, _data: dict) -> None:
    for line in lines_of(ctx, REGISTRY["purchase_orders"], "lines", [po.id]):
        net = rnd(ctx, line.quantity * line.unit_price, po.currency)
        post(ctx, "commitment", po, _line_cost(ctx, net, line.tax_percent, po.currency, po.tax_recoverable),
             po.currency, po.order_date, f"{po.number} {line.description}", line.budget_line_id)


def cancel_order(ctx: Ctx, po: PurchaseOrder, _data: dict) -> None:
    used = ctx.db.scalar(select(func.count()).select_from(GoodsReceipt).where(
        GoodsReceipt.purchase_order_id == po.id, GoodsReceipt.status == "posted")) or 0
    used += ctx.db.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.purchase_order_id == po.id, Invoice.status == "approved")) or 0
    if used:
        raise Conflict("Goods or invoices are already recorded against this order. Close it instead.", code="in_use")
    reverse(ctx, po, "Cancelled")


def close_order(ctx: Ctx, po: PurchaseOrder, _data: dict) -> None:
    """Release whatever was committed but never invoiced."""
    invoice_ids = select(Invoice.id).where(Invoice.purchase_order_id == po.id)
    rows = ctx.db.execute(
        select(LedgerEntry.budget_line_id,
               func.sum(case((LedgerEntry.kind == "commitment", LedgerEntry.amount), else_=-LedgerEntry.amount)))
        .where(((LedgerEntry.kind == "commitment") & (LedgerEntry.source_id == po.id))
               | ((LedgerEntry.kind == "actual") & LedgerEntry.source_id.in_(invoice_ids)))
        .group_by(LedgerEntry.budget_line_id))
    for budget_line_id, residual in rows.all():
        if residual > 0:
            post(ctx, "commitment", po, -residual, po.currency, po.order_date, f"{po.number} closed: released",
                 budget_line_id)


def post_receipt(ctx: Ctx, receipt: GoodsReceipt, _data: dict) -> None:
    require_lines(ctx, receipt, {})
    po = ctx.db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == receipt.purchase_order_id).with_for_update(key_share=True))
    assert po
    if po.status != "issued":
        raise Conflict(f"{po.number} is {po.status}. Goods can only be received against an issued order.",
                       code="invalid_state")
    returning = receipt.kind == "return"
    for line in lines_of(ctx, REGISTRY["goods_receipts"], "lines", [receipt.id]):
        pol = ctx.db.scalar(select(PurchaseOrderLine).where(
            PurchaseOrderLine.id == line.purchase_order_line_id, PurchaseOrderLine.purchase_order_id == po.id
        ).with_for_update(key_share=True).execution_options(populate_existing=True))
        if pol is None:
            raise Invalid("A receipt line refers to a different purchase order")
        held = pol.accepted_quantity - pol.returned_quantity
        if returning:
            if line.accepted_quantity > held:
                raise Invalid(f"Only {held.normalize():f} {pol.unit} of {pol.description} can be returned")
            pol.returned_quantity += line.accepted_quantity
        else:
            if line.accepted_quantity > pol.quantity - held:
                raise Invalid(f"{pol.description}: accepting {line.accepted_quantity.normalize():f} would exceed the "
                              f"ordered {pol.quantity.normalize():f} {pol.unit}", code="over_receipt")
            pol.accepted_quantity += line.accepted_quantity
            pol.rejected_quantity += line.rejected_quantity
        net = rnd(ctx, line.accepted_quantity * pol.unit_price, po.currency)
        cost = _line_cost(ctx, net, pol.tax_percent, po.currency, po.tax_recoverable)
        post(ctx, "receipt", receipt, -cost if returning else cost, po.currency, receipt.received_on,
             f"{receipt.number} {pol.description}", pol.budget_line_id)
    if receipt.delivery_id and not returning:
        delivery = ctx.db.get(Delivery, receipt.delivery_id)
        if delivery and delivery.status in ("scheduled", "in_transit"):
            delivery.status = "received"
            ctx.db.flush()
            record(ctx, "received", delivery, {"receipt": [None, receipt.number]})


def matching(ctx: Ctx, po: PurchaseOrder) -> list[dict[str, Any]]:
    """Three-way match: ordered, received and invoiced value per order line."""
    invoiced = dict(ctx.db.execute(
        select(InvoiceLine.purchase_order_line_id, func.sum(InvoiceLine.amount))
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(Invoice.purchase_order_id == po.id, Invoice.status == "approved", Invoice.deleted_at.is_(None))
        .group_by(InvoiceLine.purchase_order_line_id)).all())
    out = []
    for line in lines_of(ctx, REGISTRY["purchase_orders"], "lines", [po.id]):
        held = line.accepted_quantity - line.returned_quantity
        ordered = rnd(ctx, line.quantity * line.unit_price, po.currency)
        received = rnd(ctx, held * line.unit_price, po.currency)
        billed = invoiced.get(line.id, ZERO)
        out.append({
            "line_id": line.id, "description": line.description, "unit": line.unit, "ordered_quantity": line.quantity,
            "received_quantity": held, "rejected_quantity": line.rejected_quantity,
            "short_quantity": line.quantity - held, "ordered": ordered, "received": received, "invoiced": billed,
            "status": "over_invoiced" if billed > received else "matched" if billed == received == ordered
            else "awaiting"})
    return out


# --- invoices, payments, expenses ----------------------------------------------------------------------------


def total_invoice(ctx: Ctx, inv: Invoice, lines: dict[str, list[Any]], _new: bool) -> None:
    items = lines["lines"]
    inv.subtotal = sum((rnd(ctx, i.amount, inv.currency) for i in items), ZERO)
    inv.tax_amount = sum((rnd(ctx, percent_of(i.amount, i.tax_percent), inv.currency) for i in items), ZERO)
    inv.total = inv.subtotal + inv.tax_amount
    if inv.purchase_order_id:
        po = ctx.db.get(PurchaseOrder, inv.purchase_order_id)
        if po and (po.supplier_id != inv.supplier_id or po.currency != inv.currency):
            raise Invalid("The invoice must use the same supplier and currency as its purchase order")
        valid = {line.id for line in lines_of(ctx, REGISTRY["purchase_orders"], "lines", [inv.purchase_order_id])}
        if any(i.purchase_order_line_id and i.purchase_order_line_id not in valid for i in items):
            raise Invalid("An invoice line refers to a different purchase order")
    elif any(i.purchase_order_line_id for i in items):
        raise Invalid("Choose the purchase order before linking its lines")


def approve_invoice(ctx: Ctx, inv: Invoice, _data: dict) -> None:
    require_lines(ctx, inv, {})
    if inv.direction != "payable":
        return
    if inv.purchase_order_id:
        po = ctx.db.get(PurchaseOrder, inv.purchase_order_id)
        if po and po.status not in ("issued", "closed"):
            raise Conflict(f"{po.number} has not been issued", code="invalid_state")
    for line in lines_of(ctx, REGISTRY["invoices"], "lines", [inv.id]):
        cost = _line_cost(ctx, rnd(ctx, line.amount, inv.currency), line.tax_percent, inv.currency,
                          inv.tax_recoverable)
        budget_line = line.budget_line_id
        if budget_line is None and line.purchase_order_line_id:
            pol = ctx.db.get(PurchaseOrderLine, line.purchase_order_line_id)
            budget_line = pol.budget_line_id if pol else None
        post(ctx, "actual", inv, cost, inv.currency, inv.invoice_date, f"{inv.number} {line.description}",
             budget_line, against_commitment=inv.purchase_order_id is not None)


def void_invoice(ctx: Ctx, inv: Invoice, _data: dict) -> None:
    if inv.paid_amount > 0:
        raise Conflict("Void the payments on this invoice first", code="in_use")
    reverse(ctx, inv, "Voided")


def record_payment(ctx: Ctx, pay: Payment, _lines: dict, is_new: bool) -> None:
    inv = ctx.db.scalar(select(Invoice).where(Invoice.id == pay.invoice_id).with_for_update(key_share=True)
                        .execution_options(populate_existing=True))
    assert inv
    if not is_new:
        return
    if inv.status != "approved":
        raise Conflict("Only an approved invoice can be paid", code="invalid_state")
    if ctx.org.separation_of_duties and ctx.db.scalar(select(AuditLog.id).where(
            AuditLog.entity_id == inv.id, AuditLog.action == "approve", AuditLog.actor_id == ctx.user.id).limit(1)):
        raise Forbidden("Separation of duties is on: someone other than the approver of the invoice must record the "
                        "payment", code="separation_of_duties")
    if pay.amount <= 0:
        raise Invalid("The payment must be greater than zero")
    if pay.amount != rnd(ctx, pay.amount, inv.currency):
        raise Invalid(f"{inv.currency} does not have that many decimal places")
    outstanding = inv.total - inv.paid_amount
    if pay.amount > outstanding:
        raise Invalid(f"The payment exceeds the outstanding {outstanding:.2f} {inv.currency}", code="overpayment")
    inv.paid_amount += pay.amount
    if inv.direction != "payable":
        return
    # Each budget line's paid cost tracks (cost x paid / total). Posting the difference to what is already in the
    # ledger means rounding never accumulates and a fully paid invoice matches its actual cost exactly.
    def by_line(*where: Any) -> dict[Any, Decimal]:
        return dict(ctx.db.execute(select(LedgerEntry.budget_line_id, func.sum(LedgerEntry.amount)).where(*where)
                                   .group_by(LedgerEntry.budget_line_id)).all())

    cost = by_line(LedgerEntry.source_id == inv.id, LedgerEntry.kind == "actual")
    paid = by_line(LedgerEntry.kind == "payment",
                   LedgerEntry.source_id.in_(select(Payment.id).where(Payment.invoice_id == inv.id)))
    for line_id, amount in cost.items():
        due = rnd(ctx, amount * inv.paid_amount / inv.total, inv.currency)
        post(ctx, "payment", pay, due - paid.get(line_id, ZERO), inv.currency, pay.paid_on,
             f"{pay.number} {inv.number}", line_id)


def void_payment(ctx: Ctx, pay: Payment, _data: dict) -> None:
    inv = ctx.db.scalar(select(Invoice).where(Invoice.id == pay.invoice_id).with_for_update(key_share=True)
                        .execution_options(populate_existing=True))
    assert inv
    inv.paid_amount -= pay.amount
    reverse(ctx, pay, "Voided")


def approve_expense(ctx: Ctx, exp: Expense, _data: dict) -> None:
    post(ctx, "actual", exp, exp.amount, exp.currency, exp.expense_date, f"{exp.number} {exp.description}",
         exp.budget_line_id)


# --- budget --------------------------------------------------------------------------------------------------


def guard_budget_line(ctx: Ctx, line: BudgetLine, _lines: dict, is_new: bool) -> None:
    budget = ctx.db.get(Budget, line.budget_id)
    assert budget
    if budget.status == "draft":
        return
    if is_new and line.original_amount == 0:
        return
    changed = {a.key for a in inspect(line).attrs if a.history.has_changes()} if not is_new else {"original_amount"}
    if changed & {"original_amount", "budget_id", "code"}:
        raise Conflict("The budget is approved. Change amounts with a budget revision so the history is kept.",
                       code="locked")


def budget_line_deleted(ctx: Ctx, line: BudgetLine) -> None:
    budget = ctx.db.get(Budget, line.budget_id)
    if budget and budget.status != "draft" and line.original_amount != 0:
        raise Conflict("The budget is approved. Use a budget revision instead.", code="locked")


def approve_budget(ctx: Ctx, budget: Budget, _data: dict) -> None:
    if not ctx.db.scalar(select(func.count()).select_from(BudgetLine).where(
            BudgetLine.budget_id == budget.id, BudgetLine.deleted_at.is_(None))):
        raise Invalid("Add at least one budget line first")


def require_approved_budget(ctx: Ctx, *_: Any) -> None:
    if not ctx.db.scalar(select(Budget.id).where(Budget.project_id == ctx.project_id, Budget.status == "approved",
                                                 Budget.deleted_at.is_(None))):
        raise Conflict("Approve the project budget before revising it", code="invalid_state")


def approve_revision(ctx: Ctx, rev: BudgetRevision, _data: dict) -> None:
    require_lines(ctx, rev, {})
    require_approved_budget(ctx)


def total_change_order(ctx: Ctx, co: ChangeOrder, lines: dict[str, list[Any]], _new: bool) -> None:
    co.amount = sum((rnd(ctx, i.amount, co.currency) for i in lines["lines"]), ZERO)
    if co.contract_id:
        contract = ctx.db.get(Contract, co.contract_id)
        if contract and contract.currency != co.currency:
            raise Invalid(f"Use the contract currency, {contract.currency}")


def approve_change_order(ctx: Ctx, co: ChangeOrder, _data: dict) -> None:
    """An approved change order revises the contract value and, through a traceable revision, the budget."""
    assert ctx.project
    lines = lines_of(ctx, REGISTRY["change_orders"], "lines", [co.id])
    if co.contract_id:
        contract = ctx.db.scalar(select(Contract).where(Contract.id == co.contract_id).with_for_update(key_share=True))
        assert contract
        contract.approved_changes += co.amount
        ctx.db.flush()
        record(ctx, "value_changed", contract, {"change_order": [None, co.number], "amount": [None, str(co.amount)]})
    coded = [i for i in lines if i.budget_line_id and i.amount]
    if not coded:
        return
    require_approved_budget(ctx)
    rate, source = exchange_rate(ctx, co.currency, ctx.project.currency, today())
    now = dt.datetime.now(dt.UTC)
    rev = BudgetRevision(
        id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id,
        number=next_number(ctx, "BR"), title=f"{co.number} {co.title}"[:200], status="approved", approved_at=now,
        reason=f"Approved change order {co.number}. Exchange rate {rate.normalize():f} ({source}).",
        change_order_id=co.id)
    ctx.db.add(rev)
    ctx.db.flush()
    ctx.db.add_all(BudgetRevisionLine(
        organization_id=ctx.org.id, budget_revision_id=rev.id, position=n, budget_line_id=i.budget_line_id,
        amount=rnd(ctx, i.amount * rate, ctx.project.currency), description=i.description)
        for n, i in enumerate(coded))
    ctx.db.flush()
    record(ctx, "approved", rev, {"source": [None, co.number]})


# --- cost report ---------------------------------------------------------------------------------------------

MEASURES = ("original", "approved_changes", "revised", "committed", "received", "actual", "paid", "outstanding",
            "open_commitment", "forecast", "variance")


def cost_report(ctx: Ctx) -> dict[str, Any]:
    """Per budget line: every figure is a sum of ledger or budget rows; the forecast states its method."""
    assert ctx.project
    budget = ctx.db.scalar(select(Budget).where(Budget.project_id == ctx.project_id, Budget.deleted_at.is_(None)))
    lines = list(ctx.db.scalars(select(BudgetLine).where(
        BudgetLine.project_id == ctx.project_id, BudgetLine.deleted_at.is_(None))
        .order_by(BudgetLine.position, BudgetLine.code)))
    changes = dict(ctx.db.execute(
        select(BudgetRevisionLine.budget_line_id, func.sum(BudgetRevisionLine.amount))
        .join(BudgetRevision, BudgetRevision.id == BudgetRevisionLine.budget_revision_id)
        .where(BudgetRevision.project_id == ctx.project_id, BudgetRevision.status == "approved",
               BudgetRevision.deleted_at.is_(None))
        .group_by(BudgetRevisionLine.budget_line_id)).all())
    sums: dict[Any, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    latest = None
    for line_id, kind, total, last in ctx.db.execute(
            select(LedgerEntry.budget_line_id, LedgerEntry.kind, func.sum(LedgerEntry.project_amount),
                   func.max(LedgerEntry.created_at))
            .where(LedgerEntry.project_id == ctx.project_id)
            .group_by(LedgerEntry.budget_line_id, LedgerEntry.kind)):
        sums[line_id][kind] += total
        latest = max(latest, last) if latest else last

    # Open commitment is worked out per order, so one over-invoiced order cannot hide another's open balance.
    per_order: dict[tuple[Any, Any], Decimal] = defaultdict(lambda: ZERO)
    for line_id, po_id, total in ctx.db.execute(
            select(LedgerEntry.budget_line_id, LedgerEntry.source_id, func.sum(LedgerEntry.project_amount))
            .where(LedgerEntry.project_id == ctx.project_id, LedgerEntry.kind == "commitment")
            .group_by(LedgerEntry.budget_line_id, LedgerEntry.source_id)):
        per_order[line_id, po_id] += total
    for line_id, order_id, total in ctx.db.execute(
            select(LedgerEntry.budget_line_id, Invoice.purchase_order_id, func.sum(LedgerEntry.project_amount))
            .join(Invoice, Invoice.id == LedgerEntry.source_id)
            .where(LedgerEntry.project_id == ctx.project_id, LedgerEntry.kind == "actual",
                   LedgerEntry.against_commitment)
            .group_by(LedgerEntry.budget_line_id, Invoice.purchase_order_id)):
        per_order[line_id, order_id] -= total
    open_by_line: dict[Any, Decimal] = defaultdict(lambda: ZERO)
    for (line_id, _po), balance in per_order.items():
        open_by_line[line_id] += max(ZERO, balance)

    def row(line: BudgetLine | None) -> dict[str, Any]:
        s = sums[line.id if line else None]
        original = line.original_amount if line else ZERO
        approved = changes.get(line.id, ZERO) if line else ZERO
        revised = original + approved
        open_commitment = open_by_line[line.id if line else None]
        exposure = s["actual"] + open_commitment
        if line and line.forecast_to_complete is not None:
            forecast, method = s["actual"] + line.forecast_to_complete, "manual"
        elif exposure > revised:
            forecast, method = exposure, "exposure"
        else:
            forecast, method = revised, "budget"
        return {
            "id": line.id if line else None, "code": line.code if line else None, "name": line.name if line else None,
            "category": line.category if line else None, "version": line.version if line else None,
            "original": original, "approved_changes": approved, "revised": revised, "committed": s["commitment"],
            "received": s["receipt"], "actual": s["actual"], "paid": s["payment"],
            "outstanding": s["actual"] - s["payment"], "open_commitment": open_commitment, "forecast": forecast,
            "variance": revised - forecast, "forecast_method": method,
            "forecast_to_complete": line.forecast_to_complete if line else None,
        }

    rows = [row(line) for line in lines]
    if any(sums[None].values()):
        rows.append(row(None))
    totals = {m: sum((r[m] for r in rows), ZERO) for m in MEASURES}
    return {"currency": ctx.project.currency, "budget": budget and {
        "id": budget.id, "name": budget.name, "status": budget.status, "version": budget.version},
        "rows": rows, "totals": totals, "as_of": latest,
        "method": {
            "manual": "Actual cost plus the entered estimate to complete",
            "exposure": "Actual cost plus open commitments, which already exceed the revised budget",
            "budget": "Revised budget, because actual cost plus open commitments are still within it",
        }}
