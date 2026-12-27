"""Cash position by month: what was paid and received, and what recorded facts say is still to come.

Nothing here is a market forecast. Every future amount comes from an approved invoice, an open order or contract, or
the remaining cost forecast, and the assumption that places it in a month is returned with the figures.
"""

import datetime as dt
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ..core.context import Ctx
from ..core.errors import Invalid
from ..core.money import ZERO
from ..models import Activity, Contract, Delivery, Invoice, Payment, PurchaseOrder
from . import finance

COLUMNS = ("received", "paid", "due_in", "due_out", "planned_in", "planned_out")


def _month(day: dt.date) -> dt.date:
    return day.replace(day=1)


def _months(first: dt.date, last: dt.date) -> list[dt.date]:
    out, at = [], _month(first)
    while at <= _month(last):
        out.append(at)
        at = (at + dt.timedelta(days=32)).replace(day=1)
    return out


def _spread(ctx: Ctx, amount: Decimal, months: list[dt.date], currency: str) -> dict[dt.date, Decimal]:
    """Equal parts; the last month takes the rounding difference, so the parts always add up."""
    part = finance.rnd(ctx, amount / len(months), currency)
    return dict.fromkeys(months[:-1], part) | {months[-1]: amount - part * (len(months) - 1)}


def project_cash_flow(ctx: Ctx, report: dict[str, Any] | None = None, finish: dt.date | None = None) -> dict[str, Any]:
    assert ctx.project
    today, currency = finance.today(ctx), ctx.project.currency
    table: dict[dt.date, dict[str, Decimal]] = defaultdict(lambda: dict.fromkeys(COLUMNS, ZERO))
    rates: dict[tuple[str, dt.date], Decimal | None] = {}
    missing: set[str] = set()

    def convert(amount: Decimal, source: str, on: dt.date) -> Decimal:
        if source == currency:
            return amount
        if (source, on) not in rates:
            try:
                rates[source, on] = finance.exchange_rate(ctx, source, currency, on)[0]
            except Invalid:
                rates[source, on] = None
        rate = rates[source, on]
        if rate is None:
            missing.add(source)
            return ZERO
        return finance.rnd(ctx, amount * rate, currency)

    # Added up by the database: a project can have tens of thousands of invoices and payments.
    for direction, money, on, amount in ctx.db.execute(
            select(Invoice.direction, Invoice.currency, Payment.paid_on, func.sum(Payment.amount))
            .join(Invoice, Invoice.id == Payment.invoice_id)
            .where(Payment.project_id == ctx.project_id, Payment.status == "recorded", Payment.deleted_at.is_(None))
            .group_by(Invoice.direction, Invoice.currency, Payment.paid_on)):
        table[_month(on)]["paid" if direction == "payable" else "received"] += convert(amount, money, on)

    held_in = held_out = ZERO
    billed: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    still_held = Invoice.retention_amount - Invoice.retention_released
    when = func.greatest(Invoice.due_date, today)  # ignores a missing due date
    for direction, money, contract_id, on, due, held, net in ctx.db.execute(
            select(Invoice.direction, Invoice.currency, Invoice.contract_id, when,
                   func.sum(Invoice.total - still_held - Invoice.paid_amount), func.sum(still_held), func.sum(Invoice.subtotal))
            .where(Invoice.project_id == ctx.project_id, Invoice.status == "approved", Invoice.deleted_at.is_(None))
            .group_by(Invoice.direction, Invoice.currency, Invoice.contract_id, when)):
        incoming = direction == "receivable"
        if due:
            table[_month(on)]["due_in" if incoming else "due_out"] += convert(due, money, today)
        amount = convert(held, money, today)
        held_in, held_out = (held_in + amount, held_out) if incoming else (held_in, held_out + amount)
        if incoming and contract_id:
            billed[contract_id] += net

    report = report or finance.cost_report(ctx)
    finish = finish or ctx.db.scalar(select(func.max(Activity.early_finish)).where(
        Activity.project_id == ctx.project_id, Activity.deleted_at.is_(None)))
    end = max(filter(None, (finish, ctx.project.target_finish, today)))

    commitments: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (_line, source), amount in finance.open_commitments(ctx).items():
        commitments[source] += amount
    orders = {o.id: o for o in ctx.db.scalars(select(PurchaseOrder).where(PurchaseOrder.id.in_(commitments)))}
    contracts = {c.id: c for c in ctx.db.scalars(select(Contract).where(
        Contract.project_id == ctx.project_id, Contract.deleted_at.is_(None)))}
    expected: dict[uuid.UUID, dt.date] = dict(ctx.db.execute(
        select(Delivery.purchase_order_id, func.max(Delivery.expected_date)).where(
            Delivery.purchase_order_id.in_(orders), Delivery.status.in_(("scheduled", "in_transit")))
        .group_by(Delivery.purchase_order_id)).tuples().all())
    for source, amount in commitments.items():
        if source in orders:
            day = max(expected.get(source) or orders[source].promised_date or today, today)
            table[_month(day)]["planned_out"] += amount
        else:
            until = max(contracts[source].end_date or end, today) if source in contracts else end
            for month, part in _spread(ctx, amount, _months(today, until), currency).items():
                table[month]["planned_out"] += part

    rest = sum((max(ZERO, r["forecast"] - r["actual"] - r["open_commitment"]) for r in report["rows"]), ZERO)
    if rest:
        for month, part in _spread(ctx, rest, _months(today, end), currency).items():
            table[month]["planned_out"] += part
    for contract in contracts.values():
        left = contract.value + contract.approved_changes - billed[contract.id]
        if contract.kind == "main" and contract.status == "active" and left > 0:
            until = max(contract.end_date or end, today)
            for month, part in _spread(ctx, convert(left, contract.currency, today), _months(today, until),
                                       currency).items():
                table[month]["planned_in"] += part

    rows: list[dict[str, Any]] = []
    position, now = ZERO, _month(today)
    for month in _months(min(table), max(table)) if table else []:
        row = table[month]
        net = row["received"] + row["due_in"] + row["planned_in"] - row["paid"] - row["due_out"] - row["planned_out"]
        position += net
        rows.append({"month": month, **row, "net": net, "cumulative": position, "is_future": month >= now})
    ahead = [r for r in rows if r["is_future"]]
    lowest = min(ahead, key=lambda r: (r["cumulative"], r["month"]), default=None)
    return {
        "currency": currency, "as_of": today, "months": rows,
        "totals": {c: sum((r[c] for r in rows), ZERO) for c in COLUMNS},
        "position": sum((r["received"] - r["paid"] for r in rows), ZERO),
        "lowest": {"month": lowest["month"], "amount": lowest["cumulative"]} if lowest else None,
        "retention_held": {"payable": held_out, "receivable": held_in},
        "currencies_without_rate": sorted(missing),
        "assumptions": [
            "Approved invoices are paid on their due date. Overdue ones, and those without a due date, count as due now.",
            "Open orders are paid in the month of the expected delivery. Without a date they count as due now.",
            "Open contracts, the remaining cost forecast and unbilled main-contract value are spread evenly over the "
            "months that are left.",
            "Retention is shown separately, because its release date is not known. Loans, overheads and tax returns are "
            "not included."]}
