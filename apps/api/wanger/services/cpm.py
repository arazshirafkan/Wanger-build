"""Critical path method over a working calendar. Pure functions: no database, no clock.

Time is measured in working-day offsets. An activity occupies ``[start, finish)``, so a 3-day activity starting on
offset 0 has finish 3 and its last working day is offset 2. See docs/SCHEDULING_ENGINE.md.
"""

import bisect
import datetime as dt
import math
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..core.errors import Invalid

DAY = dt.timedelta(days=1)
MAX_DAYS = 200 * 366


class Calendar:
    def __init__(self, weekend: Collection[int], holidays: Collection[dt.date], origin: dt.date):
        if len(set(weekend)) >= 7:
            raise Invalid("The working calendar has no working days")
        self.weekend, self.holidays = set(weekend), set(holidays)
        self.days: list[dt.date] = []
        self._next = origin

    def is_working(self, day: dt.date) -> bool:
        return day.weekday() not in self.weekend and day not in self.holidays

    def _extend(self, *, count: int = 0, until: dt.date | None = None) -> None:
        while len(self.days) <= count or (until and self._next <= until):
            if self.is_working(self._next):
                self.days.append(self._next)
            self._next += DAY
            if len(self.days) > MAX_DAYS or self._next.year > 2300:
                raise Invalid("The schedule extends beyond a reasonable date range")

    def date(self, offset: int) -> dt.date:
        self._extend(count=max(offset, 0))
        return self.days[max(offset, 0)]

    def start_offset(self, day: dt.date) -> int:
        """First working day on or after ``day``."""
        self._extend(until=day)
        return bisect.bisect_left(self.days, day)

    def finish_offset(self, day: dt.date) -> int:
        """Exclusive finish for work that ends on ``day``."""
        self._extend(until=day)
        return bisect.bisect_right(self.days, day)


@dataclass
class Act:
    id: Any
    code: str
    duration: int
    percent: Decimal = Decimal(0)
    not_before: dt.date | None = None
    deadline: dt.date | None = None
    actual_start: dt.date | None = None
    actual_finish: dt.date | None = None
    remaining: int | None = None


@dataclass
class Dep:
    pred: Any
    succ: Any
    kind: str = "FS"
    lag: int = 0


@dataclass
class Row:
    start: int
    finish: int
    late_start: int = 0
    late_finish: int = 0
    total_float: int = 0
    free_float: int = 0
    critical: bool = False
    driver: Any = None  # predecessor that fixes the start, if any
    done: bool = False
    early_start: dt.date = dt.date.min
    early_finish: dt.date = dt.date.min
    late_start_date: dt.date = dt.date.min
    late_finish_date: dt.date = dt.date.min


@dataclass
class Result:
    rows: dict[Any, Row]
    order: list[Any]
    finish: dt.date | None
    finish_offset: int
    warnings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def critical_path(self) -> list[Any]:
        return sorted((i for i in self.order if self.rows[i].critical), key=lambda i: self.rows[i].start)


def _order(acts: dict[Any, Act], succs: dict[Any, list[Dep]], deps: Iterable[Dep]) -> list[Any]:
    waiting = dict.fromkeys(acts, 0)
    for d in deps:
        waiting[d.succ] += 1
    ready = [i for i in acts if not waiting[i]]
    order: list[Any] = []
    while ready:
        node = ready.pop()
        order.append(node)
        for d in succs[node]:
            waiting[d.succ] -= 1
            if not waiting[d.succ]:
                ready.append(d.succ)
    if len(order) < len(acts):
        raise Invalid("These activities depend on each other in a loop", code="circular_dependency",
                      details={"cycle": _cycle(acts, succs, {i for i in acts if waiting[i] > 0})})
    return order


def _cycle(acts: dict[Any, Act], succs: dict[Any, list[Dep]], stuck: set[Any]) -> list[str]:
    # Every stuck node has a stuck predecessor, so walking backwards must revisit a node.
    preds = {d.succ: d.pred for i in stuck for d in succs[i] if d.succ in stuck}
    seen: list[Any] = []
    node = next(iter(preds))
    while node not in seen:
        seen.append(node)
        node = preds[node]
    loop = seen[seen.index(node):]
    return [acts[i].code for i in reversed(loop)] + [acts[loop[-1]].code]


def compute(activities: Iterable[Act], dependencies: Iterable[Dep], calendar: Calendar, project_start: dt.date,
            data_date: dt.date | None = None) -> Result:
    # Positions instead of ids inside the calculation: hashing an int is much cheaper than hashing a UUID.
    given = list(activities)
    at = {a.id: n for n, a in enumerate(given)}
    acts = dict(enumerate(given))
    deps = [Dep(at[d.pred], at[d.succ], d.kind, d.lag) for d in dependencies if d.pred in at and d.succ in at]
    if not acts:
        return Result({}, [], None, 0)
    preds: dict[Any, list[Dep]] = defaultdict(list)
    succs: dict[Any, list[Dep]] = defaultdict(list)
    for d in deps:
        preds[d.succ].append(d)
        succs[d.pred].append(d)
    order = _order(acts, succs, deps)
    floor = calendar.start_offset(project_start)
    now = max(floor, calendar.start_offset(data_date)) if data_date else floor
    rows: dict[Any, Row] = {}
    warnings: list[dict[str, Any]] = []

    for i in order:
        a = acts[i]
        if a.actual_finish:
            finish = calendar.finish_offset(a.actual_finish)
            start = min(calendar.start_offset(a.actual_start or a.actual_finish), finish)
            rows[i] = Row(start, finish, done=True)
            if any(not rows[d.pred].done for d in preds[i] if d.kind == "FS"):
                warnings.append({"code": "out_of_sequence", "activity": a.code})
            continue
        started = a.actual_start is not None
        left = a.duration
        if started:
            left = a.remaining if a.remaining is not None else math.ceil(a.duration * (100 - a.percent) / 100)
        earliest, driver = now, None
        if a.not_before and not started:
            earliest = max(earliest, calendar.start_offset(a.not_before))
        for d in preds[i]:
            p = rows[d.pred]
            bound = (p.finish if d.kind in ("FS", "FF") else p.start) + d.lag - (left if d.kind in ("FF", "SF") else 0)
            if bound > earliest or (bound == earliest and driver is None):
                earliest, driver = bound, d.pred
        start = calendar.start_offset(a.actual_start) if a.actual_start else earliest
        rows[i] = Row(start, max(earliest + left, start), driver=driver)

    end = max(r.finish for r in rows.values())
    for i in reversed(order):
        a, r = acts[i], rows[i]
        span = r.finish - r.start
        if r.done:
            r.late_start, r.late_finish = r.start, r.finish
            continue
        latest, free = end, end - r.finish
        open_successors = [d for d in succs[i] if not rows[d.succ].done]
        for d in open_successors:
            n = rows[d.succ]
            to_start, from_start = d.kind in ("FS", "SS"), d.kind in ("SS", "SF")
            latest = min(latest, (n.late_start if to_start else n.late_finish) - d.lag + (span if from_start else 0))
            free = min(free, (n.start if to_start else n.finish) - d.lag - (r.start if from_start else r.finish))
        if a.deadline:
            limit = calendar.finish_offset(a.deadline)
            latest = min(latest, limit)
            if r.finish > limit:
                warnings.append({"code": "deadline_missed", "activity": a.code, "days": r.finish - limit})
        r.late_finish, r.late_start = latest, latest - span
        r.total_float, r.free_float = latest - r.finish, max(free, 0)
        r.critical = r.total_float <= 0

    # One first and one last activity are normal in any network; more than one usually means a missing link.
    open_starts = sum(not preds[i] for i in rows)
    open_ends = sum(not succs[i] for i in rows)
    for i, r in rows.items():
        a = acts[i]
        if a.actual_start and not a.actual_finish and data_date is None:
            warnings.append({"code": "no_data_date", "activity": a.code})
        if len(acts) > 1 and not r.done:
            if not preds[i] and open_starts > 1:
                warnings.append({"code": "no_predecessor", "activity": a.code})
            if not succs[i] and open_ends > 1:
                warnings.append({"code": "no_successor", "activity": a.code})
        point = r.finish == r.start
        # A milestone driven by finished work is reached at the end of the previous working day.
        shift = -1 if point and r.start > floor and any(d.kind in ("FS", "FF") for d in preds[i]) else 0
        r.early_start = a.actual_start or calendar.date(r.start + shift)
        r.early_finish = a.actual_finish or calendar.date(r.start + shift if point else r.finish - 1)
        r.late_start_date = calendar.date(r.late_start + shift)
        r.late_finish_date = calendar.date(r.late_finish + shift if point else r.late_finish - 1)
    for r in rows.values():
        r.driver = None if r.driver is None else given[r.driver].id
    return Result({a.id: rows[n] for n, a in acts.items()}, [given[n].id for n in order], max(r.early_finish for r in rows.values()), end, warnings)
