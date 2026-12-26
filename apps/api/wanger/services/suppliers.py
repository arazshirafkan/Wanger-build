"""Supplier performance measured from posted goods receipts."""

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from .. import models as m
from ..core.context import Ctx, visible_project_ids
from ..core.money import ZERO


def supplier_performance(ctx: Ctx, supplier_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """On-time and acceptance rates from posted receipts across projects the reader can open."""
    ctx.require("procurement.read")
    query = (
        select(m.PurchaseOrder.supplier_id, m.GoodsReceipt.received_on, m.Delivery.promised_date,
               func.sum(m.GoodsReceiptLine.accepted_quantity), func.sum(m.GoodsReceiptLine.rejected_quantity))
        .join(m.GoodsReceipt, m.GoodsReceipt.purchase_order_id == m.PurchaseOrder.id)
        .join(m.GoodsReceiptLine, m.GoodsReceiptLine.goods_receipt_id == m.GoodsReceipt.id)
        .outerjoin(m.Delivery, m.Delivery.id == m.GoodsReceipt.delivery_id)
        .where(m.GoodsReceipt.status == "posted", m.GoodsReceipt.kind == "receipt",
               m.PurchaseOrder.project_id.in_(visible_project_ids(ctx)))
        .group_by(m.PurchaseOrder.supplier_id, m.GoodsReceipt.id, m.Delivery.promised_date))
    if supplier_id:
        query = query.where(m.PurchaseOrder.supplier_id == supplier_id)
    stats: dict[uuid.UUID, dict[str, Any]] = defaultdict(
        lambda: {"receipts": 0, "dated": 0, "on_time": 0, "late_days": 0, "accept_rates": []})
    for sid, received, promised, accepted, rejected in ctx.db.execute(query):
        row = stats[sid]
        row["receipts"] += 1
        if promised:
            row["dated"] += 1
            row["on_time"] += received <= promised
            row["late_days"] += max(0, (received - promised).days)
        if accepted + rejected:
            row["accept_rates"].append(accepted / (accepted + rejected))
    names = dict(ctx.db.execute(select(m.Supplier.id, m.Supplier.name).where(
        m.Supplier.id.in_(stats))).all())
    return [{
        "supplier_id": sid, "name": names.get(sid), "receipts": r["receipts"], "dated": r["dated"],
        "on_time_percent": Decimal(100 * r["on_time"]) / r["dated"] if r["dated"] else None,
        "average_days_late": Decimal(r["late_days"]) / r["dated"] if r["dated"] else None,
        # Averaged per receipt because units differ between materials.
        "accepted_percent": 100 * sum(r["accept_rates"], ZERO) / len(r["accept_rates"]) if r["accept_rates"] else None,
    } for sid, r in sorted(stats.items(), key=lambda kv: -kv[1]["receipts"])]
