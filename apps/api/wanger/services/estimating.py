"""Quantity take-off, bill of quantities and estimate revisions."""

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select

from ..core import expr
from ..core.context import Ctx
from ..core.errors import Conflict, Invalid
from ..core.money import HUNDRED, ZERO, percent_of, round_money
from ..core.resource import record
from ..models import Budget, BudgetLine, CatalogItem, Estimate, EstimateLine, Measurement

QUANTUM = Decimal("0.000001")


def measure(m: Measurement) -> Decimal:
    value = m.count if m.count is not None else Decimal(1)
    for side in (m.length, m.width, m.height):
        if side is not None:
            value *= side
    return (-value if m.is_deduction else value).quantize(QUANTUM)


def numeric_variables(raw: dict[str, Any]) -> dict[str, Decimal]:
    out = {}
    for name, value in raw.items():
        if not expr.NAME.match(name):
            raise Invalid(f"{name!r} is not a valid variable name")
        try:
            out[name] = Decimal(str(value))
        except InvalidOperation:
            raise Invalid(f"Variable {name!r} must be a number") from None
        if not out[name].is_finite():
            raise Invalid(f"Variable {name!r} must be a number")
    return out


def _editable_estimate(ctx: Ctx, estimate_id: uuid.UUID) -> Estimate:
    est = ctx.db.scalar(select(Estimate).where(Estimate.id == estimate_id).with_for_update(key_share=True)
                        .execution_options(populate_existing=True))
    assert est
    if est.status != "draft":
        raise Conflict(f"{est.number} revision {est.revision} is {est.status}. Create a new revision to change it.",
                       code="locked")
    return est


def price_line(ctx: Ctx, line: EstimateLine, lines: dict[str, list[Any]], is_new: bool) -> None:
    est = _editable_estimate(ctx, line.estimate_id)
    if line.catalog_item_id:
        item = ctx.db.get(CatalogItem, line.catalog_item_id)
        assert item
        if item.unit != line.unit:
            raise Invalid(f"Catalog item {item.code} is priced per {item.unit}, but this line is in {line.unit}")
        if item.currency != est.currency:
            raise Invalid(f"Catalog item {item.code} is priced in {item.currency}, but the estimate is in "
                          f"{est.currency}")
        rates = (line.material_rate, line.labour_rate, line.equipment_rate, line.other_rate)
        if is_new and not any(rates):
            line.material_rate, line.labour_rate = item.material_rate, item.labour_rate
            line.equipment_rate = item.equipment_rate
    for m in lines["measurements"]:
        m.result = measure(m)
    if lines["measurements"]:
        line.quantity_source, net = "measurement", sum((m.result for m in lines["measurements"]), ZERO)
    elif line.formula:
        line.quantity_source, net = "formula", expr.evaluate(line.formula, numeric_variables(line.variables))
    else:
        line.quantity_source, net = "entered", line.entered_quantity or ZERO
    if net < 0:
        raise Invalid("The net quantity is negative. Check the deductions.")
    if net >= Decimal("1e13"):
        raise Invalid("The quantity is too large")
    line.net_quantity = net.quantize(QUANTUM)
    line.gross_quantity = (line.net_quantity * (HUNDRED + line.waste_percent) / HUNDRED).quantize(QUANTUM)
    line.unit_rate = line.material_rate + line.labour_rate + line.equipment_rate + line.other_rate
    line.amount = round_money(line.gross_quantity * line.unit_rate, est.currency, ctx.org.rounding)


def retotal(ctx: Ctx, est: Estimate) -> None:
    def r(x: Decimal) -> Decimal:
        return round_money(x, est.currency, ctx.org.rounding)

    est.direct_cost = ctx.db.scalar(select(func.coalesce(func.sum(EstimateLine.amount), 0)).where(
        EstimateLine.estimate_id == est.id, EstimateLine.deleted_at.is_(None))) or ZERO
    est.overhead_amount = r(percent_of(est.direct_cost, est.overhead_percent))
    est.contingency_amount = r(percent_of(est.direct_cost + est.overhead_amount, est.contingency_percent))
    before_tax = est.direct_cost + est.overhead_amount + est.contingency_amount
    est.tax_amount = r(percent_of(before_tax, est.tax_percent))
    est.total = before_tax + est.tax_amount


def line_saved(ctx: Ctx, line: EstimateLine, *_: Any) -> None:
    est = ctx.db.get(Estimate, line.estimate_id)
    assert est
    retotal(ctx, est)


def line_deleted(ctx: Ctx, line: EstimateLine) -> None:
    retotal(ctx, _editable_estimate(ctx, line.estimate_id))


def estimate_saved(ctx: Ctx, est: Estimate, *_: Any) -> None:
    retotal(ctx, est)


def _copy(ctx: Ctx, row: Any, **changes: Any) -> Any:
    skip = {"id", "created_at", "updated_at", "version"}
    values = {c.name: getattr(row, c.name) for c in type(row).__table__.columns if c.name not in skip}
    new = type(row)(**(values | changes))
    new.id = uuid.uuid4()
    ctx.db.add(new)
    return new


def revise(ctx: Ctx, est: Estimate) -> Estimate:
    if est.status not in ("submitted", "approved", "rejected"):
        raise Conflict(f"A {est.status} estimate cannot be revised", code="invalid_state")
    if ctx.db.scalar(select(Estimate.id).where(Estimate.previous_id == est.id, Estimate.deleted_at.is_(None))):
        raise Conflict("A newer revision already exists", code="invalid_state")
    new = _copy(ctx, est, revision=est.revision + 1, previous_id=est.id, status="draft", created_by_id=ctx.user.id)
    ctx.db.flush()
    for line in ctx.db.scalars(select(EstimateLine).where(
            EstimateLine.estimate_id == est.id, EstimateLine.deleted_at.is_(None))).all():
        line_copy = _copy(ctx, line, estimate_id=new.id)
        ctx.db.flush()
        for m in ctx.db.scalars(select(Measurement).where(Measurement.estimate_line_id == line.id)).all():
            _copy(ctx, m, estimate_line_id=line_copy.id)
    ctx.db.flush()
    record(ctx, "created", new, {"revised_from": [None, est.revision]})
    return new


def approve(ctx: Ctx, est: Estimate, _data: dict) -> None:
    if est.previous_id and (old := ctx.db.get(Estimate, est.previous_id)) and old.status == "approved":
        old.status = "superseded"
        ctx.db.flush()
        record(ctx, "superseded", old)


def compare(ctx: Ctx, a: Estimate, b: Estimate) -> dict[str, Any]:
    """Line-by-line comparison matched on code; the amount change is split into quantity and rate effects."""
    if a.currency != b.currency:
        raise Invalid("Only estimates in the same currency can be compared")

    def by_code(est: Estimate) -> dict[str, EstimateLine]:
        return {line.code: line for line in ctx.db.scalars(select(EstimateLine).where(
            EstimateLine.estimate_id == est.id, EstimateLine.deleted_at.is_(None)).order_by(EstimateLine.position))}

    left, right = by_code(a), by_code(b)
    rows = []
    for code in [*left, *(c for c in right if c not in left)]:
        x, y = left.get(code), right.get(code)
        line = y or x
        assert line
        change = (y.amount if y else ZERO) - (x.amount if x else ZERO)
        quantity_effect = round_money((y.gross_quantity - x.gross_quantity) * x.unit_rate, a.currency,
                                      ctx.org.rounding) if x and y else None
        rows.append({
            "code": code, "description": line.description, "unit": line.unit,
            "state": "added" if not x else "removed" if not y else "changed" if change else "same",
            "from_quantity": x and x.gross_quantity, "to_quantity": y and y.gross_quantity,
            "from_rate": x and x.unit_rate, "to_rate": y and y.unit_rate,
            "from_amount": x and x.amount, "to_amount": y and y.amount, "change": change,
            "quantity_effect": quantity_effect,
            "rate_effect": change - quantity_effect if quantity_effect is not None else None})
    return {"currency": a.currency, "from_total": a.total, "to_total": b.total, "change": b.total - a.total,
            "rows": rows}


def to_budget(ctx: Ctx, est: Estimate, group_by: str) -> Budget:
    """Create the project budget from an approved estimate, one line per section (or per item)."""
    assert ctx.project
    if est.status != "approved":
        raise Conflict("Approve the estimate first", code="invalid_state")
    if est.currency != ctx.project.currency:
        raise Invalid("The estimate and the project must use the same currency")
    if ctx.db.scalar(select(Budget.id).where(Budget.project_id == ctx.project_id, Budget.deleted_at.is_(None))):
        raise Conflict("This project already has a budget", code="exists")
    budget = Budget(id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id,
                    created_by_id=ctx.user.id, name=est.name, estimate_id=est.id, status="draft")
    ctx.db.add(budget)
    ctx.db.flush()
    groups: dict[str, dict[str, Any]] = {}
    for line in ctx.db.scalars(select(EstimateLine).where(
            EstimateLine.estimate_id == est.id, EstimateLine.deleted_at.is_(None))
            .order_by(EstimateLine.position, EstimateLine.code)):
        key = line.code if group_by == "item" else (line.section or "")
        g = groups.setdefault(key, {"name": line.description[:200] if group_by == "item"
                                    else line.section or est.name, "amount": ZERO, "wbs": line.work_item_id})
        g["amount"] += line.amount
        if g["wbs"] != line.work_item_id:
            g["wbs"] = None
    rows = [(key if group_by == "item" else f"{n:02d}", g["name"], "other", g["amount"], g["wbs"])
            for n, (key, g) in enumerate(groups.items(), 1)]
    rows += [(code, name, cat, amount, None) for code, name, cat, amount in (
        ("OH", "Overheads", "overhead", est.overhead_amount), ("CT", "Contingency", "contingency",
                                                              est.contingency_amount),
        ("TX", "Taxes", "other", est.tax_amount)) if amount]
    ctx.db.add_all(BudgetLine(
        organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id, budget_id=budget.id,
        position=n, code=code, name=name, category=cat, original_amount=amount, work_item_id=wbs)
        for n, (code, name, cat, amount, wbs) in enumerate(rows))
    ctx.db.flush()
    record(ctx, "created", budget, {"from_estimate": [None, f"{est.number} r{est.revision}"]})
    return budget


