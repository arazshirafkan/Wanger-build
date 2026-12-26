"""Overview, portfolio and change impact: what the rules in ``rules.py`` and the engines say, put together."""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from .. import models as m
from ..core.context import Ctx
from ..core.errors import Invalid
from ..core.money import ZERO
from ..core.resource import REGISTRY, fetch, had_a_hand_in, label_of, lines_of
from . import finance, graph, schedule
from .cpm import Act
from .rules import Facts, Insight, insights, ref_of
from .suppliers import supplier_performance

__all__ = ["change_impact", "insights", "overview", "portfolio_row", "supplier_performance"]

# --- overview ------------------------------------------------------------------------------------------------


def _count(ctx: Ctx, model: Any, *where: Any) -> int:
    return ctx.db.scalar(select(func.count()).select_from(model).where(
        model.project_id == ctx.project_id, model.deleted_at.is_(None), *where)) or 0


APPROVAL_STATES = {"submitted", "reported", "reviewed", "in_review"}


def pending_approvals(ctx: Ctx, limit: int = 20) -> list[dict[str, Any]]:
    """Records waiting for a decision this user is allowed to make."""
    out = []
    for res in REGISTRY.values():
        states = {s for t in res.transitions.values() if t.is_decision for s in t.sources} & APPROVAL_STATES
        if not states or not res.project_scoped or not ctx.can(f"{res.area}.approve"):
            continue
        query = select(res.model).where(res.model.project_id == ctx.project_id, res.model.deleted_at.is_(None),
                                        res.model.status.in_(states)).order_by(res.model.updated_at).limit(limit)
        if ctx.org.separation_of_duties:
            query = query.where(res.model.created_by_id != ctx.user.id, ~had_a_hand_in(ctx.user.id, res.model.id))
        for obj in ctx.db.scalars(query):
            out.append({"type": res.name, "id": obj.id, "label": label_of(obj), "status": obj.status,
                        "since": obj.updated_at,
                        "parent_id": obj.document_id if res.name == "document_revisions" else None})
    return sorted(out, key=lambda r: r["since"])[:limit]


def health(found: list[Insight], ctx: Ctx) -> dict[str, str | None]:
    """Worst open insight per theme: critical = red, high = amber, otherwise green. No hidden weighting."""
    themes = {
        "schedule": ({"schedule", "document", "resource"}, "planning.read"),
        "cost": ({"budget"}, "cost.read"),
        "supply": ({"procurement", "material"}, "procurement.read"),
        "quality": ({"quality"}, "quality.read"), "safety": ({"safety"}, "safety.read")}
    out: dict[str, str | None] = {}
    for theme, (categories, permission) in themes.items():
        levels = {i.severity for i in found if i.category in categories}
        out[theme] = None if not ctx.can(permission) else \
            "red" if "critical" in levels else "amber" if "high" in levels else "green"
    return out


def overview(ctx: Ctx) -> dict[str, Any]:
    today = finance.today(ctx)
    facts = Facts(ctx, today)
    found = insights(ctx, facts=facts)
    out: dict[str, Any] = {"health": health(found, ctx), "insights": found[:6], "insight_count": len(found),
                           "approvals": pending_approvals(ctx)}
    if ctx.can("planning.read"):
        sched = schedule.view(ctx, facts.loaded, facts.result)
        acts = sched["activities"]
        weight = sum(a["duration_days"] for a in acts)
        out["schedule"] = sched["summary"] | {
            "percent_complete": sum((a["percent_complete"] * a["duration_days"] for a in acts), ZERO) / weight
            if weight else None}
        out["milestones"] = [
            {k: a[k] for k in ("id", "code", "name", "finish", "baseline_finish", "finish_variance_days",
                               "is_critical")}
            for a in sorted(acts, key=lambda a: a["finish"]) if a["is_milestone"] and not a["is_done"]][:6]
        out["tasks"] = {"open": _count(ctx, m.Task, m.Task.status.in_(["todo", "in_progress", "blocked"])),
                        "overdue": _count(ctx, m.Task, m.Task.status.in_(["todo", "in_progress", "blocked"]),
                                          m.Task.due_date < today)}
    if ctx.can("cost.read"):
        report = facts.cost
        out["cost"] = {k: report[k] for k in ("currency", "budget", "totals", "as_of")}
    counts = {}
    for name, model, states, perm in (
            ("rfis", m.Rfi, ["open"], "collaboration.read"), ("defects", m.Defect, ["open", "fixed"], "quality.read"),
            ("incidents", m.Incident, ["reported", "investigating"], "safety.read"),
            ("project_risks", m.ProjectRisk, ["open", "mitigating"], "risk.read"),
            ("non_conformances", m.NonConformance, ["open", "under_review"], "quality.read"),
            ("submittals", m.Submittal, ["submitted"], "collaboration.read")):
        if ctx.can(perm):
            counts[name] = _count(ctx, model, model.status.in_(states))
    out["open"] = counts
    if ctx.can("site.read"):
        reports = ctx.db.scalars(select(m.DailyReport).where(
            m.DailyReport.project_id == ctx.project_id, m.DailyReport.deleted_at.is_(None))
            .order_by(m.DailyReport.report_date.desc()).limit(14)).all()
        hours: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for w in lines_of(ctx, REGISTRY["daily_reports"], "workforce", [r.id for r in reports]):
            hours[w.daily_report_id] += w.headcount * w.hours
        out["site"] = [{"id": r.id, "number": r.number, "date": r.report_date, "status": r.status,
                        "labour_hours": hours[r.id], "weather": r.weather} for r in reversed(reports)]
    return out


def portfolio_row(ctx: Ctx) -> dict[str, Any]:
    assert ctx.project
    p, facts = ctx.project, Facts(ctx, finance.today(ctx))
    found = insights(ctx, facts=facts)
    row: dict[str, Any] = {
        "id": p.id, "code": p.code, "name": p.name, "status": p.status, "priority": p.priority,
        "location": p.location, "currency": p.currency, "target_finish": p.target_finish,
        "health": health(found, ctx), "critical": sum(i.severity == "critical" for i in found),
        "insights": len(found), "top_insight": found[0] if found else None}
    if ctx.can("planning.read"):
        loaded = facts.loaded
        finish = max((a.early_finish for a in loaded[0] if a.early_finish), default=None)
        weight = sum(a.duration_days for a in loaded[0])
        row |= {"forecast_finish": finish,
                "percent_complete": sum((a.percent_complete * a.duration_days for a in loaded[0]), ZERO) / weight
                if weight else None,
                "days_after_target": schedule.working_days_between(facts.calendar, p.target_finish, finish)
                if finish and p.target_finish else None}
    if ctx.can("cost.read"):
        row["cost"] = facts.cost["totals"]
    return row


# --- change impact -------------------------------------------------------------------------------------------


def _shift(facts: Facts, tweak: Callable[[Act], None]) -> dict[str, Any]:
    days, new = facts.finish_shift(tweak)
    moved = []
    for i, before in facts.result.rows.items():
        after = new.rows[i]
        if (before.early_start, before.early_finish) != (after.early_start, after.early_finish):
            a = facts.activities[i]
            moved.append({"id": i, "code": a.code, "name": a.name, "from_start": before.early_start,
                          "to_start": after.early_start, "from_finish": before.early_finish,
                          "to_finish": after.early_finish, "becomes_critical": after.critical and not before.critical})
    finishes = {i: r.early_finish for i, r in new.rows.items()}
    obligations = []
    if facts.ctx.can("contracts.read"):
        for o in facts.live(m.ContractObligation, m.ContractObligation.status == "open"):
            finish = finishes.get(o.activity_id)
            if finish and finish > o.due_date and facts.result.rows[o.activity_id].early_finish <= o.due_date:
                obligations.append({"id": o.id, "title": o.title, "due_date": o.due_date, "forecast": finish,
                                    "consequence": o.consequence})
    return {"finish_change_days": days, "from_finish": facts.result.finish, "to_finish": new.finish,
            "activities": sorted(moved, key=lambda r: r["to_start"]), "obligations": obligations}


def change_impact(ctx: Ctx, kind: str, record_id: uuid.UUID, days: int | None, new_date: dt.date | None
                  ) -> dict[str, Any]:
    """What-if report. Reads only: nothing is changed and nothing is approved."""
    f = Facts(ctx, finance.today(ctx))
    ctx.require("planning.read")
    model = {"activity_delay": m.Activity, "delivery_delay": m.Delivery, "change_order": m.ChangeOrder,
             "document_revision": m.Document, "supplier_change": m.Supplier, "material_change": m.Material}.get(kind)
    if model is None:
        raise Invalid("Unknown change type")
    res = REGISTRY[model.__tablename__]
    ctx.require(f"{res.area}.read")
    source = fetch(ctx, res, record_id)
    out: dict[str, Any] = {"kind": kind, "source": ref_of(source)[0], "schedule": None, "cost": None, "assumptions": []}
    approvals: list[str] = []
    if kind in ("activity_delay", "change_order"):
        target = record_id if kind == "activity_delay" else source.activity_id
        extra = days if days is not None else getattr(source, "schedule_impact_days", None)
        if kind == "activity_delay" and extra is None:
            raise Invalid("Enter the number of working days", details={"field": "days"})
        if target and extra:
            if f.activities[target].actual_finish:
                raise Invalid("That activity is already finished")

            def extend(act: Act) -> None:
                if act.id == target:
                    act.duration = max(0, act.duration + extra)
                    if act.remaining is not None:
                        act.remaining = max(0, act.remaining + extra)

            out["schedule"] = _shift(f, extend)
            out["assumptions"].append("The change is added to the activity's duration; logic links stay the same.")
    elif kind == "delivery_delay":
        if new_date is None:
            raise Invalid("Enter the new delivery date", details={"field": "new_date"})
        waiting = {line.activity_id for line in f.order_lines[source.purchase_order_id] if line.activity_id}
        ready = new_date + dt.timedelta(days=1)

        def hold(act: Act) -> None:
            if act.id in waiting and not act.actual_start:
                act.not_before = max(act.not_before or ready, ready)

        out["schedule"] = _shift(f, hold)
        out["assumptions"].append("Activities linked to the order cannot start before the day after delivery.")
    if kind == "change_order" and ctx.can("cost.read"):
        report = {r["id"]: r for r in f.cost["rows"]}
        rows = []
        rate, rate_source = finance.exchange_rate(ctx, source.currency, f.project.currency, f.today)
        for line in lines_of(ctx, res, "lines", [source.id]):
            r = report.get(line.budget_line_id)
            if r:
                amount = finance.rnd(ctx, line.amount * rate, f.project.currency)
                rows.append({"id": r["id"], "code": r["code"], "name": r["name"], "revised": r["revised"],
                             "change": amount, "new_revised": r["revised"] + amount, "forecast": r["forecast"]})
        out["cost"] = {"currency": f.project.currency, "rate_source": rate_source, "lines": rows,
                       "total": sum((r["change"] for r in rows), ZERO)}
        approvals.append("change_orders.approve")
        if source.contract_id:
            approvals.append("contracts.value_change")
    if out["schedule"] and out["schedule"]["obligations"]:
        approvals.append("contracts.notice")
    if kind == "document_revision":
        approvals.append("document_revisions.approve")
    out["related"] = graph.neighbours(ctx, res.name, record_id)["edges"]
    out["approvals"] = approvals
    out["calculated_at"] = dt.datetime.now(dt.UTC)
    return out
