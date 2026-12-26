"""Construction intelligence: explainable rules over live project records.

Nothing here is a statistical or machine-learning prediction. Every insight names its source records, the method,
the assumptions, how fresh the data is and what to do next. Texts are templates with parameters so clients can
translate them.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from typing import Any

from sqlalchemy import func, select

from .. import models as m
from ..core.context import Ctx, visible_project_ids
from ..core.errors import Invalid
from ..core.money import ZERO
from ..core.resource import REGISTRY, fetch, had_a_hand_in, label_of, lines_of
from . import finance, graph, schedule
from .cpm import Act, Result

LOOKAHEAD_DAYS = 14
SEVERITIES = ("critical", "high", "medium", "low")


@dataclass
class Insight:
    key: str
    category: str
    severity: str
    title: str
    params: dict[str, Any]
    method: str
    action: str
    evidence: list[dict[str, Any]]
    assumptions: list[str] = field(default_factory=list)
    confidence: str = "calculated"  # calculated | indicative
    impact_days: int | None = None
    impact_amount: Decimal | None = None
    data_as_of: dt.datetime | None = None


def _ref(*objs: Any) -> list[dict[str, Any]]:
    return [{"type": o.__tablename__, "id": o.id, "label": label_of(o)} for o in objs if o is not None]


def _fresh(*objs: Any) -> dt.datetime | None:
    return max((o.updated_at for o in objs if o is not None), default=None)


class Facts:
    """Project data loaded once and shared by all rules."""

    def __init__(self, ctx: Ctx, today: dt.date):
        assert ctx.project
        self.ctx, self.db, self.project, self.today = ctx, ctx.db, ctx.project, today

    def live(self, model: Any, *where: Any) -> list[Any]:
        return list(self.db.scalars(select(model).where(
            model.project_id == self.project.id, model.deleted_at.is_(None), *where)))

    @cached_property
    def loaded(self):
        return schedule.load(self.ctx)

    @cached_property
    def activities(self) -> dict[uuid.UUID, m.Activity]:
        return {a.id: a for a in self.loaded[0]}

    @cached_property
    def result(self) -> Result:
        return schedule.calculate(self.ctx, loaded=self.loaded)

    @cached_property
    def calendar(self):
        return schedule.calendar_for(self.ctx, self.loaded[0])

    def finish_shift(self, tweak: Callable[[Act], None]) -> tuple[int, Result]:
        new = schedule.calculate(self.ctx, tweak, self.loaded)
        return new.finish_offset - self.result.finish_offset, new

    @cached_property
    def orders(self) -> dict[uuid.UUID, m.PurchaseOrder]:
        return {p.id: p for p in self.live(m.PurchaseOrder)}

    @cached_property
    def order_lines(self) -> dict[uuid.UUID, list[m.PurchaseOrderLine]]:
        out: dict[uuid.UUID, list[m.PurchaseOrderLine]] = defaultdict(list)
        for line in lines_of(self.ctx, REGISTRY["purchase_orders"], "lines", list(self.orders)):
            out[line.purchase_order_id].append(line)
        return out

    @cached_property
    def cost(self) -> dict[str, Any]:
        return finance.cost_report(self.ctx)

    def starts_soon(self, activity_id: uuid.UUID | None) -> m.Activity | None:
        a = self.activities.get(activity_id) if activity_id else None
        if a and not a.actual_start and a.early_start and \
                a.early_start <= self.today + dt.timedelta(days=LOOKAHEAD_DAYS):
            return a
        return None


Rule = Callable[[Facts], Iterator[Insight]]
RULES: list[tuple[tuple[str, ...], Rule]] = []


def rule(*permissions: str) -> Callable[[Rule], Rule]:
    def add(fn: Rule) -> Rule:
        RULES.append((permissions, fn))
        return fn
    return add


@rule("planning.read", "procurement.read")
def late_delivery(f: Facts) -> Iterator[Insight]:
    for d in f.live(m.Delivery, m.Delivery.status.in_(["scheduled", "in_transit"])):
        waiting = [f.activities[line.activity_id] for line in f.order_lines[d.purchase_order_id]
                   if line.activity_id in f.activities
                   and line.accepted_quantity - line.returned_quantity < line.quantity]
        available = d.expected_date + dt.timedelta(days=1)
        hit = {a.id: a for a in waiting if not a.actual_start and f.result.rows[a.id].early_start < available}
        if not hit:
            continue

        def hold(act: Act, hit=hit, available=available) -> None:
            if act.id in hit:
                act.not_before = max(act.not_before or available, available)

        days, _ = f.finish_shift(hold)
        po = f.orders.get(d.purchase_order_id)
        first = min(hit.values(), key=lambda a: f.result.rows[a.id].early_start)
        yield Insight(
            f"late_delivery:{d.id}", "procurement", "critical" if days > 0 else "medium",
            "{{delivery}} arrives after {{activity}} is due to start",
            {"delivery": d.number, "activity": first.code, "expected": d.expected_date,
             "needed": f.result.rows[first.id].early_start},
            "The schedule was recalculated with the waiting activities held until the day after the expected delivery.",
            "Expedite the delivery, or resequence the activities that wait for it.",
            _ref(d, po, *hit.values()), ["The activity cannot start before its material is on site."],
            impact_days=days, data_as_of=_fresh(d, po, *hit.values()))


@rule("planning.read", "procurement.read")
def material_not_arranged(f: Facts) -> Iterator[Insight]:
    scheduled = {d.purchase_order_id for d in f.live(m.Delivery, m.Delivery.status.in_(["scheduled", "in_transit"]))}
    for po in f.orders.values():
        if po.status in ("closed", "cancelled", "rejected") or po.id in scheduled:
            continue
        for line in f.order_lines[po.id]:
            short = line.quantity - line.accepted_quantity + line.returned_quantity
            a = f.starts_soon(line.activity_id)
            if short > 0 and a:
                yield Insight(
                    f"material_not_arranged:{line.id}", "material", "critical" if a.is_critical else "high",
                    "{{quantity}} {{unit}} of {{material}} has no delivery date, and {{activity}} starts on {{start}}",
                    {"quantity": f"{short.normalize():f}", "unit": line.unit, "material": line.description,
                     "activity": a.code, "start": a.early_start},
                    "Ordered quantity minus accepted quantity, for activities starting in the next 14 days with no "
                    "open delivery on the order.",
                    "Agree a delivery date with the supplier and record it.",
                    _ref(po, a), data_as_of=_fresh(po, a))


@rule("cost.read")
def over_budget(f: Facts) -> Iterator[Insight]:
    for row in f.cost["rows"]:
        if row["variance"] < 0:
            share = -row["variance"] / row["revised"] * 100 if row["revised"] else None
            line = f.db.get(m.BudgetLine, row["id"]) if row["id"] else None
            yield Insight(
                f"over_budget:{row['id']}", "budget",
                "critical" if share is None or share >= 10 else "high" if share >= 5 else "medium",
                "{{line}} is forecast to exceed its budget" if line else
                "Costs are recorded without a budget line",
                {"line": f"{row['code']} {row['name']}" if line else "", "percent": share and round(share, 1)},
                f.cost["method"][row["forecast_method"]] + ", compared with the revised budget.",
                "Review the commitments on this line, then raise a budget revision or a change order.",
                _ref(line), impact_amount=-row["variance"], data_as_of=f.cost["as_of"])


@rule("planning.read")
def finish_after_target(f: Facts) -> Iterator[Insight]:
    finish, target = f.result.finish, f.project.target_finish
    if finish and target and finish > target:
        days = schedule.working_days_between(f.calendar, target, finish)
        critical = [f.activities[i] for i in f.result.critical_path][:8]
        yield Insight(
            "finish_after_target", "schedule", "critical" if days > 10 else "high",
            "The forecast finish is {{finish}}, after the target of {{target}}", {"finish": finish, "target": target},
            "Critical path calculation on current activities, dependencies, progress and working calendar.",
            "Shorten or overlap work on the critical path, or agree a new target date.",
            _ref(*critical), ["Remaining durations are as entered or prorated from approved progress."],
            impact_days=max(days, 1), data_as_of=_fresh(*f.loaded[0]))


@rule("planning.read")
def stale_schedule(f: Facts) -> Iterator[Insight]:
    if not f.activities or f.project.status != "active":
        return
    if not any(a.actual_start or not a.actual_finish for a in f.activities.values()):
        return
    age = (f.today - f.project.data_date).days if f.project.data_date else None
    if age is None or age > LOOKAHEAD_DAYS:
        yield Insight(
            "stale_schedule", "schedule", "medium",
            "The schedule has not been updated for {{days}} days" if age is not None
            else "The schedule has no data date, so remaining work is planned from the project start",
            {"days": age}, "Today's date compared with the project data date.",
            "Approve current progress and move the data date forward.", _ref(f.project),
            data_as_of=f.project.updated_at)


@rule("planning.read", "contracts.read")
def obligation_at_risk(f: Facts) -> Iterator[Insight]:
    for o in f.live(m.ContractObligation, m.ContractObligation.status == "open"):
        a = f.activities.get(o.activity_id) if o.activity_id else None
        finish = f.result.rows[a.id].early_finish if a else None
        if finish and finish > o.due_date:
            yield Insight(
                f"obligation_at_risk:{o.id}", "schedule", "critical",
                "{{obligation}} is due {{due}}, but {{activity}} is forecast to finish {{finish}}",
                {"obligation": o.title, "due": o.due_date, "activity": a.code if a else "", "finish": finish},
                "Forecast finish of the linked activity compared with the contractual due date.",
                "Review the notice requirements in the contract and plan recovery.",
                _ref(o, f.db.get(m.Contract, o.contract_id), a),
                impact_days=schedule.working_days_between(f.calendar, o.due_date, finish), data_as_of=_fresh(o, a))
        elif not a and o.due_date < f.today:
            yield Insight(
                f"obligation_at_risk:{o.id}", "schedule", "high", "{{obligation}} was due on {{due}} and is still open",
                {"obligation": o.title, "due": o.due_date}, "Contractual due date compared with today.",
                "Record whether the obligation was met, missed or waived.",
                _ref(o, f.db.get(m.Contract, o.contract_id)), data_as_of=_fresh(o))


@rule("planning.read", "collaboration.read")
def unanswered_questions(f: Facts) -> Iterator[Insight]:
    for r in f.live(m.Rfi, m.Rfi.status == "open"):
        a, late = f.starts_soon(r.activity_id), bool(r.due_date and r.due_date < f.today)
        if a or late:
            yield Insight(
                f"unanswered_rfi:{r.id}", "document", "high" if a else "medium",
                "{{rfi}} is unanswered and {{activity}} starts on {{start}}" if a
                else "{{rfi}} has been overdue since {{due}}",
                {"rfi": r.number, "activity": a.code if a else "", "start": a and a.early_start, "due": r.due_date},
                "Open RFIs that are past due, or linked to an activity starting in the next 14 days.",
                "Chase the assignee for an official answer.", _ref(r, a), data_as_of=_fresh(r))
    for sub in f.live(m.Submittal, m.Submittal.status.in_(["draft", "submitted", "revise_and_resubmit"])):
        if a := f.starts_soon(sub.activity_id):
            yield Insight(
                f"pending_submittal:{sub.id}", "document", "high",
                "{{submittal}} is not approved and {{activity}} starts on {{start}}",
                {"submittal": sub.number, "activity": a.code, "start": a.early_start},
                "Submittals without an approval, linked to an activity starting in the next 14 days.",
                "Complete the review before work starts.", _ref(sub, a), data_as_of=_fresh(sub))


@rule("quality.read")
def open_quality_issues(f: Facts) -> Iterator[Insight]:
    for d in f.live(m.Defect, m.Defect.status == "open"):
        overdue = d.due_date and d.due_date < f.today
        if d.severity == "critical" or overdue:
            yield Insight(
                f"open_defect:{d.id}", "quality", "high" if d.severity == "critical" else "medium",
                "{{defect}} is open and may need rework", {"defect": f"{d.number} {d.title}"},
                "Open defects that are critical or past their due date. Cost and days are the entered estimates.",
                "Assign the repair and verify it.",
                _ref(d, f.activities.get(d.activity_id) if d.activity_id else None), confidence="indicative",
                impact_days=d.rework_days_estimate, impact_amount=d.rework_cost_estimate, data_as_of=_fresh(d))


@rule("safety.read")
def uncontrolled_hazards(f: Facts) -> Iterator[Insight]:
    hazards = f.live(m.Hazard, m.Hazard.status != "closed")
    latest: dict[uuid.UUID, Any] = {}
    for a in lines_of(f.ctx, REGISTRY["hazards"], "assessments", [h.id for h in hazards]):
        if a.hazard_id not in latest or a.assessed_on >= latest[a.hazard_id].assessed_on:
            latest[a.hazard_id] = a
    for h in hazards:
        a = latest.get(h.id)
        score = a.residual_likelihood * a.residual_severity if a else None
        if score is None or score >= 10:
            yield Insight(
                f"hazard:{h.id}", "safety", "critical" if score and score >= 15 else "high",
                "{{hazard}} has a residual risk of {{score}} out of 25" if score
                else "{{hazard}} has not been assessed", {"hazard": f"{h.number} {h.title}", "score": score},
                "Residual likelihood multiplied by residual severity in the latest assessment.",
                "Add controls or stop the affected work until the hazard is controlled.", _ref(h),
                data_as_of=_fresh(h))


@rule("workforce.read", "planning.read")
def resource_conflicts(f: Facts) -> Iterator[Insight]:
    rows = f.live(m.Assignment, m.Assignment.end_date >= f.today)
    groups: dict[uuid.UUID, list[m.Assignment]] = defaultdict(list)
    for r in rows:
        groups[r.person_id or r.equipment_id].append(r)
    for resource_id, items in groups.items():
        # Allocation can only peak on a day when some assignment starts.
        peak, day = max(((sum((x.allocation_percent for x in items if x.start_date <= s.start_date <= x.end_date),
                              ZERO), s.start_date) for s in items), key=lambda p: p[0])
        resource = f.db.get(m.Person, resource_id) or f.db.get(m.Equipment, resource_id)
        if peak > 100 and resource:
            yield Insight(
                f"over_allocated:{resource_id}", "resource", "medium",
                "{{resource}} is allocated {{percent}}% on {{day}}",
                {"resource": resource.name, "percent": f"{peak.normalize():f}", "day": day},
                "Sum of overlapping assignments in this project.", "Move or split one of the assignments.",
                _ref(resource, *[f.activities.get(x.activity_id) for x in items]), data_as_of=_fresh(*items))
    people = {r.person_id for r in rows if r.person_id}
    if people:
        for c in f.db.scalars(select(m.Certification).where(
                m.Certification.person_id.in_(people), m.Certification.deleted_at.is_(None),
                m.Certification.expires_on < f.today)):
            person = f.db.get(m.Person, c.person_id)
            yield Insight(
                f"expired_certificate:{c.id}", "resource", "high", "{{certificate}} for {{person}} expired on {{day}}",
                {"certificate": c.name, "person": person.name if person else "", "day": c.expires_on},
                "Certificate expiry dates of people assigned to current work.",
                "Renew the certificate or reassign the work.", _ref(c, person), data_as_of=_fresh(c))


@rule("procurement.read", "cost.read")
def invoice_mismatch(f: Facts) -> Iterator[Insight]:
    for po in f.orders.values():
        if po.status not in ("issued", "closed"):
            continue
        over = [r for r in finance.matching(f.ctx, po) if r["status"] == "over_invoiced"]
        if over:
            yield Insight(
                f"invoice_mismatch:{po.id}", "budget", "high", "{{order}} is invoiced beyond what was received",
                {"order": po.number}, "Approved invoice value compared with accepted quantity at the order price.",
                "Check the delivery records with the supplier before paying.", _ref(po),
                impact_amount=sum((r["invoiced"] - r["received"] for r in over), ZERO), data_as_of=_fresh(po))


@rule("contracts.read")
def pending_changes(f: Facts) -> Iterator[Insight]:
    for co in f.live(m.ChangeOrder, m.ChangeOrder.status == "submitted"):
        yield Insight(
            f"pending_change:{co.id}", "budget", "medium", "{{change}} is waiting for a decision",
            {"change": f"{co.number} {co.title}"}, "Submitted change orders, with their stated cost and time effect.",
            "Review the impact report, then approve or reject the change.", _ref(co),
            ["The amount is in the change order's currency and is not in the budget yet."], "indicative",
            co.schedule_impact_days or None, co.amount, _fresh(co))


@rule("site.read")
def missing_reports(f: Facts) -> Iterator[Insight]:
    if f.project.status != "active" or f.project.start_date > f.today:
        return
    last = f.db.scalar(select(func.max(m.DailyReport.report_date)).where(
        m.DailyReport.project_id == f.project.id, m.DailyReport.deleted_at.is_(None),
        m.DailyReport.status != "draft"))
    since = last or f.project.start_date
    gap = schedule.working_days_between(f.calendar, since, f.today)
    if gap > 3:
        yield Insight(
            "missing_reports", "document", "medium", "No daily report has been submitted for {{days}} working days",
            {"days": gap}, "Working days since the last submitted daily report.",
            "Ask the site manager to submit the missing reports.", _ref(f.project), confidence="calculated")


def insights(ctx: Ctx, today: dt.date | None = None, facts: Facts | None = None) -> list[Insight]:
    facts = facts or Facts(ctx, today or finance.today(ctx))
    found = [i for needs, fn in RULES if all(map(ctx.can, needs)) for i in fn(facts)]
    return sorted(found, key=lambda i: (SEVERITIES.index(i.severity), -(i.impact_days or 0)))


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
    out: dict[str, Any] = {"kind": kind, "source": _ref(source)[0], "schedule": None, "cost": None, "assumptions": []}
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
        "supplier_id": sid, "name": names.get(sid), "receipts": r["receipts"],
        "on_time_percent": Decimal(100 * r["on_time"]) / r["dated"] if r["dated"] else None,
        "average_days_late": Decimal(r["late_days"]) / r["dated"] if r["dated"] else None,
        # Averaged per receipt because units differ between materials.
        "accepted_percent": 100 * sum(r["accept_rates"], ZERO) / len(r["accept_rates"]) if r["accept_rates"] else None,
    } for sid, r in sorted(stats.items(), key=lambda kv: -kv[1]["receipts"])]
