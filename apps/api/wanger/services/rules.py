"""Construction intelligence: explainable rules over live project records.

Nothing here is a statistical or machine-learning prediction. Every insight names its source records, the method,
the assumptions, how fresh the data is and what to do next. Texts are templates with parameters so clients can
translate them. docs/CONSTRUCTION_INTELLIGENCE.md lists each rule with its data, limits and tests.
"""

import datetime as dt
import itertools
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from typing import Any

from sqlalchemy import func, select

from .. import models as m
from ..core.context import Ctx
from ..core.money import ZERO
from ..core.resource import REGISTRY, label_of, lines_of
from . import cashflow, finance, schedule, suppliers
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


def ref_of(*objs: Any) -> list[dict[str, Any]]:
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
        # What had not arrived by the data date cannot be on site before the day after it.
        available = max(d.expected_date, min(f.project.data_date or d.expected_date, f.today)) + dt.timedelta(days=1)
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
            ref_of(d, po, *hit.values()), ["The activity cannot start before its material is on site."],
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
                    ref_of(po, a), data_as_of=_fresh(po, a))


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
                ref_of(line), impact_amount=-row["variance"], data_as_of=f.cost["as_of"])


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
            ref_of(*critical), ["Remaining durations are as entered or prorated from approved progress."],
            impact_days=max(days, 1), data_as_of=_fresh(*f.loaded[0]))


@rule("planning.read")
def stale_schedule(f: Facts) -> Iterator[Insight]:
    if not f.activities or f.project.status != "active":
        return
    if all(a.actual_finish for a in f.activities.values()):
        return
    age = (f.today - f.project.data_date).days if f.project.data_date else None
    if age is None or age > LOOKAHEAD_DAYS:
        yield Insight(
            "stale_schedule", "schedule", "medium",
            "The schedule has not been updated for {{days}} days" if age is not None
            else "The schedule has no data date, so remaining work is planned from the project start",
            {"days": age}, "Today's date compared with the project data date.",
            "Approve current progress and move the data date forward.", ref_of(f.project),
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
                ref_of(o, f.db.get(m.Contract, o.contract_id), a),
                impact_days=schedule.working_days_between(f.calendar, o.due_date, finish), data_as_of=_fresh(o, a))
        elif o.due_date < f.today:
            yield Insight(
                f"obligation_at_risk:{o.id}", "schedule", "high", "{{obligation}} was due on {{due}} and is still open",
                {"obligation": o.title, "due": o.due_date}, "Contractual due date compared with today.",
                "Record whether the obligation was met, missed or waived.",
                ref_of(o, f.db.get(m.Contract, o.contract_id)), data_as_of=_fresh(o))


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
                "Chase the assignee for an official answer.", ref_of(r, a), data_as_of=_fresh(r))
    for sub in f.live(m.Submittal, m.Submittal.status.in_(["draft", "submitted", "revise_and_resubmit"])):
        if a := f.starts_soon(sub.activity_id):
            yield Insight(
                f"pending_submittal:{sub.id}", "document", "high",
                "{{submittal}} is not approved and {{activity}} starts on {{start}}",
                {"submittal": sub.number, "activity": a.code, "start": a.early_start},
                "Submittals without an approval, linked to an activity starting in the next 14 days.",
                "Complete the review before work starts.", ref_of(sub, a), data_as_of=_fresh(sub))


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
                ref_of(d, f.activities.get(d.activity_id) if d.activity_id else None), confidence="indicative",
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
                "Add controls or stop the affected work until the hazard is controlled.", ref_of(h),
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
                ref_of(resource, *[f.activities.get(x.activity_id) for x in items]), data_as_of=_fresh(*items))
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
                "Renew the certificate or reassign the work.", ref_of(c, person), data_as_of=_fresh(c))


@rule("procurement.read", "cost.read")
def invoice_mismatch(f: Facts) -> Iterator[Insight]:
    matched = finance.matching_all(f.ctx, [po for po in f.orders.values() if po.status in ("issued", "closed")])
    for po_id, lines in matched.items():
        po, over = f.orders[po_id], [r for r in lines if r["status"] == "over_invoiced"]
        if over:
            yield Insight(
                f"invoice_mismatch:{po.id}", "budget", "high", "{{order}} is invoiced beyond what was received",
                {"order": po.number}, "Approved invoice value compared with accepted quantity at the order price.",
                "Check the delivery records with the supplier before paying.", ref_of(po),
                impact_amount=sum((r["invoiced"] - r["received"] for r in over), ZERO), data_as_of=_fresh(po))


@rule("contracts.read")
def pending_changes(f: Facts) -> Iterator[Insight]:
    for co in f.live(m.ChangeOrder, m.ChangeOrder.status == "submitted"):
        yield Insight(
            f"pending_change:{co.id}", "budget", "medium", "{{change}} is waiting for a decision",
            {"change": f"{co.number} {co.title}"}, "Submitted change orders, with their stated cost and time effect.",
            "Review the impact report, then approve or reject the change.", ref_of(co),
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
            "Ask the site manager to submit the missing reports.", ref_of(f.project), confidence="calculated")


@rule("planning.read")
def behind_plan(f: Facts) -> Iterator[Insight]:
    """Work that started but has used up far more of its time than its approved progress shows."""
    if f.project.status != "active":
        return
    as_of = min(f.project.data_date or f.today, f.today)
    for a in f.activities.values():
        if not a.actual_start or a.actual_finish or a.duration_days < 5 or a.actual_start >= as_of:
            continue
        elapsed = f.calendar.finish_offset(as_of) - f.calendar.start_offset(a.actual_start)
        expected = min(Decimal(100), Decimal(elapsed * 100) / a.duration_days)
        gap = expected - a.percent_complete
        if gap >= 25:
            yield Insight(
                f"behind_plan:{a.id}", "schedule", "high" if a.is_critical else "medium",
                "{{activity}} is {{done}}% complete, but {{expected}}% of its planned time has passed",
                {"activity": f"{a.code} {a.name}", "done": f"{a.percent_complete:.0f}", "expected": f"{expected:.0f}"},
                "Working days since the actual start as a share of the planned duration, compared with approved progress.",
                "Find out what is holding the work up, and enter a realistic remaining duration.",
                ref_of(a), ["Progress is spread evenly over the activity."], "indicative", data_as_of=_fresh(a))


@rule("planning.read")
def implausible_progress(f: Facts) -> Iterator[Insight]:
    """Two approved reports that imply work at more than three times the planned speed."""
    reports: dict[uuid.UUID, list[m.ProgressReport]] = defaultdict(list)
    for p in f.live(m.ProgressReport, m.ProgressReport.status == "approved"):
        reports[p.activity_id].append(p)
    for activity_id, items in reports.items():
        a = f.activities.get(activity_id)
        if not a or a.is_milestone or a.duration_days < 5 or a.progress_method == "milestone":
            continue
        items.sort(key=lambda p: (p.as_of, p.created_at))
        for before, after in itertools.pairwise(items):
            step = (after.percent_complete or ZERO) - (before.percent_complete or ZERO)
            days = max(1, schedule.working_days_between(f.calendar, before.as_of, after.as_of))
            planned = Decimal(100 * days) / a.duration_days
            if step >= 30 and step > 3 * planned:
                yield Insight(
                    f"implausible_progress:{after.id}", "quality", "medium",
                    "{{activity}} went up {{step}} points in {{days}} working days, more than three times the plan",
                    {"activity": f"{a.code} {a.name}", "step": f"{step:.0f}", "days": days},
                    "Difference between two consecutive approved progress reports, compared with the planned rate.",
                    "Check the measurement or the evidence before relying on this progress.",
                    ref_of(after, before, a), confidence="indicative", data_as_of=_fresh(after))
                break


@rule("planning.read")
def progress_without_evidence(f: Facts) -> Iterator[Insight]:
    """Approved progress of the last 30 days that nobody can check."""
    recent = f.live(m.ProgressReport, m.ProgressReport.status == "approved", m.ProgressReport.percent_complete > 0,
                    m.ProgressReport.as_of >= f.today - dt.timedelta(days=30))
    bare = {p.id: p for p in recent if not p.inspection_id and not p.daily_report_id}
    if bare:
        for found in f.db.scalars(select(m.Attachment.entity_id).where(
                m.Attachment.entity_type == "progress_reports", m.Attachment.entity_id.in_(bare),
                m.Attachment.deleted_at.is_(None))):
            bare.pop(found, None)
        for link in f.db.execute(select(m.RecordLink.source_id, m.RecordLink.target_id).where(
                m.RecordLink.deleted_at.is_(None),
                m.RecordLink.source_id.in_(bare) | m.RecordLink.target_id.in_(bare))):
            bare.pop(link[0], None)
            bare.pop(link[1], None)
    if bare:
        yield Insight(
            "progress_without_evidence", "document", "medium" if len(bare) * 2 >= len(recent) else "low",
            "{{count}} of {{total}} approved progress reports of the last 30 days have no evidence",
            {"count": len(bare), "total": len(recent)},
            "Approved reports with no photo, file, inspection, daily report or linked record.",
            "Attach a photo or link an inspection, and ask for it before approving the next report.",
            ref_of(*[f.activities.get(p.activity_id) for p in list(bare.values())[:8]]), data_as_of=_fresh(*bare.values()))


@rule("planning.read")
def unlinked_activities(f: Facts) -> Iterator[Insight]:
    """Activities the schedule cannot move: nothing drives them and they drive nothing."""
    linked = {i for d in f.loaded[1] for i in (d.predecessor_id, d.successor_id)}
    loose = [a for a in f.activities.values() if a.id not in linked and not a.actual_finish]
    if len(f.activities) >= 5 and len(loose) * 10 > len(f.activities):
        yield Insight(
            "unlinked_activities", "schedule", "medium",
            "{{count}} of {{total}} activities have no dependencies, so delays do not reach them",
            {"count": len(loose), "total": len(f.activities)},
            "Unfinished activities without a predecessor or successor, when they are more than a tenth of the schedule.",
            "Link each of them to the work it depends on and the work that waits for it.",
            ref_of(*sorted(loose, key=lambda a: a.code)[:8]), data_as_of=_fresh(*loose))


@rule("planning.read")
def near_critical(f: Facts) -> Iterator[Insight]:
    """Many paths almost as long as the critical one: a small delay anywhere moves the finish."""
    left = [a for a in f.activities.values() if not a.actual_finish and not a.is_milestone]
    close = [a for a in left if 0 < f.result.rows[a.id].total_float <= 3]
    if len(close) >= 3 and len(close) * 4 >= len(left):
        yield Insight(
            "near_critical", "schedule", "medium",
            "{{count}} activities are within {{days}} working days of delaying the finish",
            {"count": len(close), "days": 3},
            "Unfinished activities with one to three days of total float, when they are a quarter or more of the work left.",
            "Protect these activities as well as the critical path.",
            ref_of(*sorted(close, key=lambda a: a.code)[:8]), data_as_of=_fresh(*close))


@rule("planning.read", "cost.read")
def cost_ahead_of_progress(f: Facts) -> Iterator[Insight]:
    """Budget lines tied to a part of the WBS whose cost share runs well ahead of its physical progress."""
    lines = {b.id: b for b in f.live(m.BudgetLine, m.BudgetLine.work_item_id.is_not(None))}
    if not lines:
        return
    children: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
    for item in f.live(m.WorkItem):
        children[item.parent_id].append(item.id)
    by_item: dict[uuid.UUID | None, list[m.Activity]] = defaultdict(list)
    for a in f.activities.values():
        by_item[a.work_item_id].append(a)
    for row in f.cost["rows"]:
        line = lines.get(row["id"])
        if not line or row["revised"] <= 0:
            continue
        queue, acts = [line.work_item_id], []
        while queue:
            current = queue.pop()
            acts += by_item[current]
            queue += children[current]
        weight = sum(a.duration_days for a in acts)
        if not weight:
            continue
        progress = sum((a.percent_complete * a.duration_days for a in acts), ZERO) / weight
        spent = row["actual"] / row["revised"] * 100
        if spent >= 20 and spent - progress >= 20:
            projected = row["actual"] / progress * 100 if progress > 0 else None
            yield Insight(
                f"cost_ahead:{line.id}", "budget", "high" if spent - progress >= 40 else "medium",
                "{{spent}}% of {{line}} is spent, but its work is {{done}}% complete",
                {"line": f"{line.code} {line.name}", "spent": f"{spent:.0f}", "done": f"{progress:.0f}"},
                "Actual cost as a share of the revised budget, compared with duration-weighted progress of the linked work.",
                "Check for early purchases. If there are none, update the estimate to complete.",
                ref_of(line, *acts[:6]),
                ["Cost and progress are assumed to run in step. Materials bought early break this assumption."],
                "indicative", impact_amount=max(ZERO, finance.rnd(f.ctx, projected, f.project.currency) - row["revised"])
                if projected is not None else None, data_as_of=f.cost["as_of"])


@rule("cost.read")
def cash_shortfall(f: Facts) -> Iterator[Insight]:
    """Months in which the project will have paid out more than it has received."""
    flow = cashflow.project_cash_flow(f.ctx, f.cost, f.result.finish if f.ctx.can("planning.read") else None)
    if not any(flow["totals"][k] for k in ("received", "due_in", "planned_in")):
        return  # income is not recorded here, so a shortfall would only repeat the budget
    first = next((r for r in flow["months"] if r["is_future"] and r["cumulative"] < 0), None)
    low = flow["lowest"]
    if first and low["amount"] < min(ZERO, flow["position"]):
        soon = first["month"] <= f.today + dt.timedelta(days=60)
        yield Insight(
            "cash_shortfall", "budget", "high" if soon else "medium",
            "Payments run ahead of income from {{month}}. The lowest point is in {{lowest}}",
            {"month": f"{first['month']:%Y-%m}", "lowest": f"{low['month']:%Y-%m}"},
            "Recorded payments, approved invoices, open orders and contracts, and the remaining forecast, added up by month.",
            "Bill completed work, agree payment dates, or arrange finance before that month.",
            ref_of(f.project), flow["assumptions"][:3], "indicative", impact_amount=-low["amount"],
            data_as_of=f.cost["as_of"])


@rule("contracts.read", "cost.read")
def contract_growth(f: Facts) -> Iterator[Insight]:
    """Contracts billed beyond their value, or growing through variations."""
    for con in f.live(m.Contract, m.Contract.status == "active"):
        s = finance.contract_statement(f.ctx, con)
        possible = s["approved_changes"] + s["pending_changes"]
        if s["billed"] > s["revised"]:
            yield Insight(
                f"contract_overbilled:{con.id}", "budget", "critical", "{{contract}} is billed beyond its value",
                {"contract": f"{con.number} {con.title}"},
                "Net approved invoices compared with the contract value plus approved changes, in the contract currency.",
                "Stop further approvals until a change order covers the difference.", ref_of(con),
                impact_amount=s["billed"] - s["revised"], data_as_of=_fresh(con))
        elif con.value and possible * 10 >= con.value:
            share = possible / con.value * 100
            yield Insight(
                f"contract_growth:{con.id}", "budget", "high" if share >= 20 else "medium",
                "Changes add {{percent}}% to {{contract}}",
                {"contract": f"{con.number} {con.title}", "percent": f"{share:.0f}"},
                "Approved and submitted change orders as a share of the original contract value.",
                "Look for a common cause before approving more changes.", ref_of(con),
                ["Submitted changes are counted as if they were approved."] if s["pending_changes"] else [],
                impact_amount=possible, data_as_of=_fresh(con))


@rule("planning.read", "procurement.read")
def often_late_supplier(f: Facts) -> Iterator[Insight]:
    """Deliveries that look in time, from a supplier whose record says otherwise."""
    coming = [d for d in f.live(m.Delivery, m.Delivery.status.in_(["scheduled", "in_transit"]))
              if d.purchase_order_id in f.orders]
    if not coming:
        return
    record = {r["supplier_id"]: r for r in suppliers.supplier_performance(f.ctx)
              if r["on_time_percent"] is not None and r["dated"] >= 3 and r["on_time_percent"] < 70}
    for d in coming:
        po = f.orders[d.purchase_order_id]
        r = record.get(po.supplier_id)
        if not r:
            continue
        late = round(r["average_days_late"])
        waiting = {i.activity_id for i in f.order_lines[po.id] if i.activity_id in f.activities}
        exposed = [f.activities[i] for i in waiting if not f.activities[i].actual_start
                   and d.expected_date < f.result.rows[i].early_start <= d.expected_date + dt.timedelta(days=late)]
        if exposed:
            first = min(exposed, key=lambda a: f.result.rows[a.id].early_start)
            yield Insight(
                f"often_late_supplier:{d.id}", "procurement", "high" if any(a.is_critical for a in exposed) else "medium",
                "{{supplier}} is usually {{days}} days late, and {{activity}} has less slack than that",
                {"supplier": r["name"], "days": late, "activity": first.code},
                "Average delay of this supplier's dated receipts, applied to the expected date of this delivery.",
                "Confirm the delivery date in writing, or order earlier.",
                ref_of(d, po, *exposed), ["The supplier performs as before. At least three dated receipts are needed."],
                "indicative", data_as_of=_fresh(d, po))


def insights(ctx: Ctx, today: dt.date | None = None, facts: Facts | None = None) -> list[Insight]:
    facts = facts or Facts(ctx, today or finance.today(ctx))
    found = [i for needs, fn in RULES if all(map(ctx.can, needs)) for i in fn(facts)]
    return sorted(found, key=lambda i: (SEVERITIES.index(i.severity), -(i.impact_days or 0)))
