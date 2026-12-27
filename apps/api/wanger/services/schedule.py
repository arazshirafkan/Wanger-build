"""Schedule persistence, baselines and comparison on top of the CPM engine."""

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy import Table, bindparam, func, literal, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm.attributes import set_committed_value

from ..core.context import Ctx
from ..core.errors import Invalid
from ..models import Activity, ActivityDependency, BaselineActivity, Holiday, Project, ScheduleBaseline
from .cpm import Act, Calendar, Dep, Result, compute


def load(ctx: Ctx) -> tuple[list[Activity], list[ActivityDependency]]:
    """The whole network as plain, read-only rows with the attributes of the models.

    Building mapped objects took a third of the time of every schedule request with 10,000 activities.
    """
    ctx.db.flush()  # plain rows show the database, so what this request changed has to be there
    a, d = cast(Table, Activity.__table__), cast(Table, ActivityDependency.__table__)
    acts = ctx.db.execute(select(a, literal(a.name).label("__tablename__")).where(
        a.c.project_id == ctx.project_id, a.c.deleted_at.is_(None)).order_by(a.c.code))
    deps = ctx.db.execute(select(d.c.id, d.c.predecessor_id, d.c.successor_id, d.c.kind, d.c.lag_days).where(
        d.c.project_id == ctx.project_id, d.c.deleted_at.is_(None)))
    return cast(list[Activity], acts.all()), cast(list[ActivityDependency], deps.all())


def calendar_for(ctx: Ctx, acts: list[Activity]) -> Calendar:
    assert ctx.project
    holidays = set(ctx.db.scalars(select(Holiday.day).where(
        Holiday.organization_id == ctx.org.id, Holiday.deleted_at.is_(None))))
    origin = min([ctx.project.start_date, *(a.actual_start for a in acts if a.actual_start),
                  *(a.actual_finish for a in acts if a.actual_finish)])
    return Calendar(ctx.org.weekend_days, holidays, origin)


def calculate(ctx: Ctx, tweak: Callable[[Act], None] | None = None,
              loaded: tuple[list[Activity], list[ActivityDependency]] | None = None) -> Result:
    """Run the engine on stored data. ``tweak`` edits the in-memory copy for what-if questions."""
    assert ctx.project
    acts, deps = loaded or load(ctx)
    copies = [Act(a.id, a.code, 0 if a.is_milestone else a.duration_days, a.percent_complete, a.not_before,
                  a.deadline, a.actual_start, a.actual_finish, a.remaining_days) for a in acts]
    if tweak:
        for copy in copies:
            tweak(copy)
    return compute(copies, [Dep(d.predecessor_id, d.successor_id, d.kind, d.lag_days) for d in deps],
                   calendar_for(ctx, acts), ctx.project.start_date, ctx.project.data_date)


COMPUTED = ("early_start", "early_finish", "late_start", "late_finish", "total_float", "free_float", "is_critical")


def recalculate(ctx: Ctx) -> Result:
    """Recompute and store dates. Uses plain UPDATEs so users editing an activity do not get version conflicts."""
    # Serialise schedule writers per project: two edits that are each valid can form a loop together.
    ctx.db.execute(select(Project.id).where(Project.id == ctx.project_id).with_for_update(key_share=True))
    loaded = load(ctx)
    result = calculate(ctx, loaded=loaded)
    changed = []
    for a in loaded[0]:
        r = result.rows[a.id]
        new = dict(zip(COMPUTED, (r.early_start, r.early_finish, r.late_start_date, r.late_finish_date,
                                  r.total_float, r.free_float, r.critical), strict=True))
        if any(getattr(a, k) != v for k, v in new.items()):
            changed.append({"row_id": a.id, **new})
    if changed:
        # One statement with a column of values each: ten times faster than one UPDATE per activity.
        table = Activity.__table__
        columns = ("row_id", *COMPUTED)
        given = func.unnest(*(bindparam(k, [row[k] for row in changed], ARRAY(table.c["id" if k == "row_id" else k].type))
                              for k in columns)).table_valued(*columns).render_derived(name="given")
        ctx.db.connection().execute(update(table).where(table.c.id == given.c.row_id)  # type: ignore[arg-type]
                                    .values({k: given.c[k] for k in COMPUTED}))
        # Objects this request already holds would otherwise show the old dates.
        held: dict[Any, Activity] = {o.id: o for o in ctx.db.identity_map.values() if isinstance(o, Activity)}
        for new in changed:
            if o := held.get(new["row_id"]):
                for k in COMPUTED:
                    set_committed_value(o, k, new[k])
    return result


def set_baseline(ctx: Ctx, baseline: ScheduleBaseline) -> None:
    result = recalculate(ctx)
    if not result.rows:
        raise Invalid("Add activities before saving a baseline")
    for other in ctx.db.scalars(select(ScheduleBaseline).where(
            ScheduleBaseline.project_id == ctx.project_id, ScheduleBaseline.id != baseline.id,
            ScheduleBaseline.is_current)):
        other.is_current = False
    baseline.is_current = True
    baseline.project_finish = result.finish
    acts = {a.id: a for a in load(ctx)[0]}
    ctx.db.add_all(BaselineActivity(
        organization_id=ctx.org.id, baseline_id=baseline.id, activity_id=i, start=r.early_start,
        finish=r.early_finish, duration_days=acts[i].duration_days) for i, r in result.rows.items())


def current_baseline(ctx: Ctx) -> tuple[ScheduleBaseline | None, dict[uuid.UUID, BaselineActivity]]:
    base = ctx.db.scalar(select(ScheduleBaseline).where(
        ScheduleBaseline.project_id == ctx.project_id, ScheduleBaseline.is_current,
        ScheduleBaseline.deleted_at.is_(None)))
    if base is None:
        return None, {}
    return base, {b.activity_id: b for b in ctx.db.scalars(
        select(BaselineActivity).where(BaselineActivity.baseline_id == base.id))}


def working_days_between(cal: Calendar, a: dt.date, b: dt.date) -> int:
    """Signed working days from ``a`` to ``b`` (positive when b is later)."""
    return cal.finish_offset(b) - cal.finish_offset(a)


def view(ctx: Ctx, loaded: tuple[list[Activity], list[ActivityDependency]] | None = None,
         result: Result | None = None) -> dict[str, Any]:
    """Everything the Gantt needs in one response."""
    loaded = loaded or load(ctx)
    result = result or calculate(ctx, loaded=loaded)
    base, base_rows = current_baseline(ctx)
    cal = calendar_for(ctx, loaded[0])
    items = []
    for a in loaded[0]:
        r, b = result.rows[a.id], base_rows.get(a.id)
        items.append({
            "id": a.id, "code": a.code, "name": a.name, "work_item_id": a.work_item_id, "version": a.version,
            "is_milestone": a.is_milestone, "duration_days": a.duration_days, "percent_complete": a.percent_complete,
            "start": r.early_start, "finish": r.early_finish, "late_finish": r.late_finish_date,
            "total_float": r.total_float, "free_float": r.free_float, "is_critical": r.critical, "is_done": r.done,
            "actual_start": a.actual_start, "actual_finish": a.actual_finish, "driver_id": r.driver,
            "baseline_start": b.start if b else None, "baseline_finish": b.finish if b else None,
            "finish_variance_days": working_days_between(cal, b.finish, r.early_finish) if b else None,
        })
    assert ctx.project
    target = ctx.project.target_finish
    return {
        "activities": items,
        "dependencies": [{"id": d.id, "predecessor_id": d.predecessor_id, "successor_id": d.successor_id,
                          "kind": d.kind, "lag_days": d.lag_days} for d in loaded[1]],
        "summary": {
            "project_start": ctx.project.start_date, "data_date": ctx.project.data_date,
            "forecast_finish": result.finish, "target_finish": target,
            "days_after_target": working_days_between(cal, target, result.finish)
            if target and result.finish else None,
            "baseline_finish": base.project_finish if base else None, "baseline_name": base.name if base else None,
            "days_after_baseline": working_days_between(cal, base.project_finish, result.finish)
            if base and base.project_finish and result.finish else None,
            "critical_count": len(result.critical_path), "activity_count": len(items),
        },
        "warnings": result.warnings,
        "weekend_days": ctx.org.weekend_days, "holidays": sorted(cal.holidays),
    }
