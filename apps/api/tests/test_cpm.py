import datetime as dt
import random
import time
from decimal import Decimal as D

import pytest

from wanger.core.errors import Invalid
from wanger.services.cpm import Act, Calendar, Dep, compute

MON = dt.date(2026, 3, 2)


def d(day):
    return dt.date(2026, 3, day)


def run(acts, deps=(), weekend=(5, 6), holidays=(), start=MON, data_date=None):
    r = compute([Act(id=a[0], code=a[0], duration=a[1], **(a[2] if len(a) > 2 else {})) for a in acts],
                [Dep(*x) for x in deps], Calendar(weekend, holidays, start), start, data_date)
    return r, r.rows


def test_textbook_network():
    # A(3) -> B(4) -> D(2); A -> C(2) -> D. Critical path A-B-D, C floats 2 days.
    r, rows = run([("A", 3), ("B", 4), ("C", 2), ("D", 2)], [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")])
    assert r.critical_path == ["A", "B", "D"]
    assert (rows["C"].total_float, rows["C"].free_float) == (2, 2)
    assert (rows["A"].early_start, rows["A"].early_finish) == (d(2), d(4))
    assert rows["B"].early_start == d(5) and rows["B"].early_finish == d(10)  # spans a weekend
    assert r.finish == d(12)


@pytest.mark.parametrize("kind,lag,start,finish", [
    ("FS", 0, 9, 11), ("FS", 2, 11, 13), ("FS", -1, 6, 10), ("SS", 0, 2, 4), ("SS", 2, 4, 6),
    ("FF", 0, 4, 6), ("FF", 1, 5, 9), ("SF", 4, 3, 5),
])
def test_all_dependency_types(kind, lag, start, finish):
    # P lasts 5 working days (2-6 March), S lasts 3.
    _, rows = run([("P", 5), ("S", 3)], [("P", "S", kind, lag)])
    assert (rows["S"].early_start, rows["S"].early_finish) == (d(start), d(finish))


def test_working_calendar_is_configurable():
    _, rows = run([("A", 5)], weekend=(4,), holidays=[d(3)])  # Friday weekend, Tuesday holiday
    assert rows["A"].early_finish == d(8)
    with pytest.raises(Invalid):
        run([("A", 1)], weekend=range(7))


def test_circular_dependency_names_the_loop():
    with pytest.raises(Invalid) as e:
        run([("A", 1), ("B", 1), ("C", 1), ("X", 1)], [("A", "B"), ("B", "C"), ("C", "A"), ("X", "A")])
    assert e.value.code == "circular_dependency"
    cycle = e.value.details["cycle"]
    assert cycle[0] == cycle[-1] and set(cycle) == {"A", "B", "C"}


def test_milestone_falls_on_the_last_working_day():
    _, rows = run([("A", 5), ("M", 0), ("B", 1)], [("A", "M"), ("M", "B")])
    assert rows["M"].early_finish == d(6) and rows["B"].early_start == d(9)


def test_progress_and_data_date():
    r, rows = run([("A", 4, {"actual_start": d(2), "actual_finish": d(6)}),
                   ("B", 10, {"actual_start": d(9), "percent": D(30)}), ("C", 1)],
                  [("A", "B"), ("B", "C")], data_date=d(16))
    assert rows["A"].done and not rows["A"].critical
    assert rows["B"].early_finish == d(24)  # 7 of 10 days remain from 16 March
    assert rows["C"].early_start == d(25)
    assert r.critical_path == ["B", "C"]


def test_unstarted_work_never_sits_before_the_data_date():
    _, rows = run([("A", 1)], data_date=d(18))
    assert rows["A"].early_start == d(18)


def test_deadline_creates_negative_float():
    r, rows = run([("A", 5, {"deadline": d(4)})])
    assert rows["A"].total_float == -2 and rows["A"].critical
    assert {"code": "deadline_missed", "activity": "A", "days": 2} in r.warnings


def test_out_of_sequence_progress_is_reported():
    r, rows = run([("A", 5), ("B", 2, {"actual_start": d(2), "actual_finish": d(3)})], [("A", "B")])
    assert any(w["code"] == "out_of_sequence" for w in r.warnings)
    assert rows["A"].total_float == 0


def test_float_definition_holds_on_random_networks():
    """Delaying any activity by its total float keeps the finish; one day more moves it by one day."""
    rng = random.Random(7)
    for _ in range(25):
        n = 12
        durations = [rng.randint(0, 6) for _ in range(n)]
        deps = [(i, j, rng.choice(["FS", "SS", "FF"]), rng.randint(0, 2))
                for i in range(n) for j in range(i + 1, n) if rng.random() < 0.2]
        acts = [Act(i, str(i), x) for i, x in enumerate(durations)]
        links = [Dep(*x) for x in deps]
        cal = Calendar((5, 6), (), MON)
        base = compute(acts, links, cal, MON)
        for i in range(n):
            for extra in (0, 1):
                start = cal.date(base.rows[i].start + base.rows[i].total_float + extra)
                moved = [Act(a.id, a.code, a.duration, not_before=start if a.id == i else None) for a in acts]
                assert compute(moved, links, cal, MON).finish_offset - base.finish_offset == extra


def test_five_thousand_activities_are_fast():
    acts = [Act(i, str(i), 3) for i in range(5000)]
    deps = [Dep(i, i + 1 + (i * 7) % 20) for i in range(4970)]
    started = time.perf_counter()
    compute(acts, deps, Calendar((5, 6), (), MON), MON)
    assert time.perf_counter() - started < 2
