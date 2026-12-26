"""Schedules from Microsoft Project (XML) and Primavera P6 (XER), and export as Microsoft Project XML.

Both readers return the rows that the CSV import also produces, plus a list of warnings. A warning names every point in
which the imported plan differs from the file. Nothing is dropped without one. See docs/INTEROPERABILITY.md.
"""

import datetime as dt
import math
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import IO, Any
from xml.etree import ElementTree as ET  # building only; parsing goes through defusedxml

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

from ..core.errors import Invalid

MAX_BYTES = 200 * 1024 * 1024
MAX_ACTIVITIES = 50_000
NS = "http://schemas.microsoft.com/project"

# The interface translates these. {{n}} is the number of activities concerned.
WARNINGS = {
    "summary_link": "{{n}} links start or end at a summary task. Link the activities inside it instead",
    "skipped_link": "{{n}} links point to something that was not imported",
    "duplicate_link": "{{n}} links repeat another link between the same two activities",
    "rounded_duration": "{{n}} durations were rounded up to whole working days",
    "rounded_lag": "{{n}} lags were rounded to whole working days",
    "elapsed": "{{n}} durations or lags run on calendar days in the file and count as working days here",
    "constraint": "{{n}} date constraints have no equivalent here and were left out",
    "constraint_softened": "{{n}} fixed dates became an earliest start or a deadline",
    "inactive": "{{n}} inactive tasks were left out",
    "effort": "{{n}} level-of-effort or summary activities were left out, because their dates follow other work",
    "external": "{{n}} tasks belong to another project and were left out",
    "renamed_code": "{{n}} activities had no usable code and received one",
    "shortened": "{{n}} names were shortened to 200 characters",
    "progress": "{{n}} activities arrive with progress that nobody approved here",
    "calendar": "The file uses other working days than this organization. Dates will differ",
    "holidays": "The file has {{n}} calendar exceptions. Enter them as holidays if they apply",
    "encoding": "The file does not state its character set. Check names with accents or non-Latin letters",
}


@dataclass
class Plan:
    source: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    wbs: list[dict[str, Any]] = field(default_factory=list)  # parents before children
    data_date: dt.date | None = None
    notes: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def warn(self, kind: str, example: str = "") -> None:
        self.notes[kind].append(example)

    def warnings(self) -> list[dict[str, Any]]:
        return [{"code": k, "message": WARNINGS[k], "params": {"n": len(v)}, "examples": [x for x in v if x][:5]}
                for k, v in self.notes.items()]


def read(file: IO[bytes], name: str) -> Plan:
    file.seek(0, 2)
    if file.tell() > MAX_BYTES:
        raise Invalid("The schedule file is larger than 200 MB", code="file_too_large")
    file.seek(0)
    plan = _primavera(file) if name.lower().endswith(".xer") else _msproject(file)
    if not plan.rows:
        raise Invalid("The file has no activities")
    if len(plan.rows) > MAX_ACTIVITIES:
        raise Invalid(f"The file has {len(plan.rows)} activities. One import holds {MAX_ACTIVITIES}.")
    return plan


def _codes(plan: Plan) -> Callable[[str, str, str], str]:
    used: set[str] = set()

    def unique(wanted: str, fallback: str, name: str) -> str:
        code = wanted.strip()
        if not code or len(code) > 40 or code in used or ";" in code:
            code = fallback
            while code in used:
                code += "-2"
            plan.warn("renamed_code", name)
        used.add(code)
        return code
    return unique


def _title(plan: Plan, name: str, code: str) -> str:
    name = re.sub(r"\s+", " ", name).strip() or code
    if len(name) > 200:
        plan.warn("shortened", code)
    return name[:200]


def _days(plan: Plan, minutes: Decimal, per_day: Decimal, code: str) -> int:
    exact = minutes / per_day
    if exact != int(exact):
        plan.warn("rounded_duration", code)
    return min(5000, math.ceil(exact))


def _links(plan: Plan, rows: dict[str, dict[str, Any]], links: list[tuple[str, str, str, Decimal]],
           summaries: set[str]) -> None:
    """``links`` holds successor, predecessor, kind and lag in days, by the ids of the file."""
    seen = set()
    for succ, pred, kind, lag in links:
        label = rows[succ]["code"] if succ in rows else rows[pred]["code"] if pred in rows else ""
        if succ in summaries or pred in summaries:
            plan.warn("summary_link", label)
        elif succ not in rows or pred not in rows or succ == pred:
            plan.warn("skipped_link", label)
        elif (succ, pred, kind) in seen:
            plan.warn("duplicate_link", label)
        else:
            seen.add((succ, pred, kind))
            days = int(lag.to_integral_value())
            if days != lag:
                plan.warn("rounded_lag", label)
            rows[succ]["links"].append((rows[pred]["code"], kind, max(-1000, min(1000, days))))


# --- Microsoft Project ---------------------------------------------------------------------------------------

_KINDS = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}
_ELAPSED = {"4", "6", "8", "10", "12", "20", "36", "38", "40", "42", "44", "52"}
_PERCENT = {"19", "20", "51", "52"}


def _minutes(text: str | None) -> Decimal:
    m = re.fullmatch(r"PT(\d+)H(\d+)M([\d.]+)S", text or "")
    return Decimal(m[1]) * 60 + Decimal(m[2]) + Decimal(m[3]) / 60 if m else Decimal(0)


def _date(text: str | None) -> dt.date | None:
    try:
        day = dt.date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None
    return day if 1950 < day.year < 2200 else None  # both programs write far-away dates for "none"


def _msproject(file: IO[bytes]) -> Plan:
    plan = Plan("msproject")
    unique = _codes(plan)
    head: dict[str, str] = {}
    rows: dict[str, dict[str, Any]] = {}
    links: list[tuple[str, str, str, Decimal]] = []
    lags: list[tuple[int, str, str, Decimal]] = []  # percentage lags wait until every duration is known
    summaries: set[str] = set()
    levels: list[str] = []  # WBS code at every outline level above the current task
    left_out: set[str] = set()
    try:
        path: list[str] = []
        root = None
        for event, node in iterparse(file, events=("start", "end"), forbid_dtd=True):
            tag = node.tag.rpartition("}")[2]
            if event == "start":
                if root is None:
                    root = node
                    if tag != "Project":
                        raise Invalid("This is not a Microsoft Project XML file", code="file_type")
                path.append(tag)
                continue
            path.pop()
            if len(path) == 1 and not len(node):
                head[tag] = (node.text or "").strip()
            if path == ["Project", "Calendars"] and tag == "Calendar":
                _mscalendar(node, head)
            if path == ["Project", "Tasks"] and tag == "Task":
                get = {c.tag.rpartition("}")[2]: (c.text or "").strip() for c in node if not len(c)}
                _mstask(plan, node, get, Decimal(head.get("MinutesPerDay") or 480) or Decimal(480), rows, links, lags,
                        summaries, levels, left_out, unique)
                node.clear()
                if len(rows) > MAX_ACTIVITIES:
                    break
    except ET.ParseError:
        raise Invalid("The XML in this file is damaged", code="file_type") from None
    except DefusedXmlException:
        raise Invalid("The file contains XML definitions that are not accepted", code="file_type") from None
    for at, _succ, pred, share in lags:
        old = links[at]
        links[at] = (*old[:3], share * rows[pred]["duration_days"] / 100 if pred in rows else Decimal(0))
    _links(plan, rows, links, summaries)
    used = {r["wbs_code"] for r in rows.values()}
    parents = {w["code"]: w["parent"] for w in plan.wbs}
    for code in list(used):  # keep the ancestors of every element in use
        while code := parents.get(code):
            used.add(code)
    plan.wbs = [w for w in plan.wbs if w["code"] in used]
    plan.rows = list(rows.values())
    plan.data_date = _date(head.get("StatusDate"))
    plan.notes["_weekend"] = [head.get("_weekend", "")]
    if (n := int(head.get("_holidays", 0))) > 0:
        plan.notes["holidays"] = [""] * n
    return plan


def _mscalendar(node: Any, head: dict[str, str]) -> None:
    text = {c.tag.rpartition("}")[2]: (c.text or "").strip() for c in node.iter()}
    uid = next((c.text for c in node if c.tag.endswith("}UID") or c.tag == "UID"), None)
    if head.get("CalendarUID") not in (None, uid) or not text:
        return
    off = []
    for day in node.iter():
        if day.tag.rpartition("}")[2] == "WeekDay":
            get = {c.tag.rpartition("}")[2]: (c.text or "").strip() for c in day}
            if get.get("DayType", "0") in "1234567" and get.get("DayWorking") == "0":
                off.append((int(get["DayType"]) + 5) % 7)  # 1 is Sunday there; Monday is 0 here
    head["_weekend"] = ",".join(map(str, sorted(off)))
    head["_holidays"] = str(sum(1 for e in node.iter() if e.tag.rpartition("}")[2] == "Exception"))


def _mstask(plan: Plan, node: Any, get: dict[str, str], per_day: Decimal, rows: dict[str, dict[str, Any]],
            links: list[tuple[str, str, str, Decimal]], lags: list[tuple[int, str, str, Decimal]], summaries: set[str],
            levels: list[str], left_out: set[str], unique: Callable[[str, str, str], str]) -> None:
    uid, name = get.get("UID", ""), get.get("Name", "")
    if get.get("IsNull") == "1" or uid == "0" or not uid:
        if uid:
            summaries.add(uid)
        return
    level = int(get.get("OutlineLevel") or 1)
    wbs = get.get("WBS") or get.get("OutlineNumber") or uid
    if get.get("Active") == "0" or get.get("ExternalTask") == "1":
        plan.warn("inactive" if get.get("Active") == "0" else "external", name)
        left_out.add(uid)
        return
    del levels[level - 1:]
    parent = levels[-1] if levels else None
    if get.get("Summary") == "1":
        summaries.add(uid)
        code = wbs[:60]
        levels += [code] * (level - len(levels))
        plan.wbs.append({"code": code, "name": _title(plan, name, code), "parent": parent})
        return
    code = unique(wbs, f"T{uid}", name)
    milestone = get.get("Milestone") == "1" and _minutes(get.get("Duration")) == 0
    if get.get("DurationFormat") in _ELAPSED:
        plan.warn("elapsed", code)
        per_day = Decimal(1440)
    row: dict[str, Any] = {
        "row": len(rows) + 1, "code": code, "name": _title(plan, name, code), "is_milestone": milestone, "links": [],
        "duration_days": 0 if milestone else _days(plan, _minutes(get.get("Duration")), per_day, code),
        "wbs_code": parent, "deadline": _date(get.get("Deadline")), "notes": get.get("Notes", "")[:5000] or None,
        "actual_start": _date(get.get("ActualStart")), "actual_finish": _date(get.get("ActualFinish")),
        "percent": Decimal(get.get("PercentComplete") or 0)}
    when = _date(get.get("ConstraintDate"))
    match get.get("ConstraintType", "0"):
        case "4" if when:
            row["not_before"] = when
        case "2" if when:
            row["not_before"] = when
            plan.warn("constraint_softened", code)
        case "3" | "7" if when:
            row["deadline"] = min(filter(None, (row["deadline"], when)))
            plan.warn("constraint_softened", code)
        case "0" | "4":
            pass
        case _:
            plan.warn("constraint", code)
    if row["actual_start"] and not row["actual_finish"] and get.get("RemainingDuration"):
        row["remaining_days"] = min(5000, math.ceil(_minutes(get["RemainingDuration"]) / per_day))
    if row["percent"] or row["actual_start"]:
        plan.warn("progress", code)
    rows[uid] = row
    for link in node:
        if link.tag.rpartition("}")[2] != "PredecessorLink":
            continue
        of = {c.tag.rpartition("}")[2]: (c.text or "").strip() for c in link}
        lag, unit = Decimal(of.get("LinkLag") or 0), of.get("LagFormat", "7")
        if of.get("CrossProject") == "1":
            plan.warn("skipped_link", code)
            continue
        if lag and unit in _PERCENT:
            lags.append((len(links), uid, of.get("PredecessorUID", ""), lag))
        elif lag and unit in _ELAPSED:
            plan.warn("elapsed", code)
        days = lag / 10 / (1440 if unit in _ELAPSED else per_day)
        links.append((uid, of.get("PredecessorUID", ""), _KINDS.get(of.get("Type", "1"), "FS"), days))


# --- Primavera P6 --------------------------------------------------------------------------------------------


def _primavera(file: IO[bytes]) -> Plan:
    plan = Plan("primavera")
    raw = file.read()
    if not raw.startswith(b"ERMHDR"):
        raise Invalid("This is not a Primavera XER file", code="file_type")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
        plan.warn("encoding")
    tables: dict[str, list[dict[str, str]]] = defaultdict(list)
    wanted = {"PROJECT", "CALENDAR", "PROJWBS", "TASK", "TASKPRED"}
    table, columns = "", []
    for line in text.splitlines():
        mark, _, rest = line.partition("\t")
        if mark == "%T":
            table = rest.strip()
        elif mark == "%F":
            columns = rest.split("\t")
        elif mark == "%R" and table in wanted:
            tables[table].append(dict(zip(columns, rest.split("\t"), strict=False)))
    projects = tables["PROJECT"]
    chosen = [p for p in projects if p.get("export_flag") == "Y"] or projects
    if len(chosen) != 1:
        raise Invalid(f"The file has {len(chosen)} projects. Export one project at a time.")
    project = chosen[0]["proj_id"]
    plan.data_date = _date(chosen[0].get("last_recalc_date"))
    hours = {c["clndr_id"]: _decimal(c.get("day_hr_cnt")) or Decimal(8) for c in tables["CALENDAR"]}
    default = chosen[0].get("clndr_id", "")

    nodes = {n["wbs_id"]: n for n in tables["PROJWBS"] if n.get("proj_id") == project}

    def full(wbs_id: str | None) -> list[str]:
        out: list[str] = []
        while wbs_id in nodes and nodes[wbs_id].get("proj_node_flag") != "Y" and len(out) < 40:
            out.insert(0, nodes[wbs_id].get("wbs_short_name", "").strip() or wbs_id)
            wbs_id = nodes[wbs_id].get("parent_wbs_id")
        return out

    unique = _codes(plan)
    rows: dict[str, dict[str, Any]] = {}
    summaries: set[str] = set()
    needed: set[str] = set()
    for t in tables["TASK"]:
        if t.get("proj_id") != project:
            continue
        key, kind, name = t["task_id"], t.get("task_type", ""), t.get("task_name", "")
        if kind in ("TT_LOE", "TT_WBS"):
            plan.warn("effort", t.get("task_code", name))
            summaries.add(key)
            continue
        code = unique(t.get("task_code", ""), f"T{key}", name)
        milestone = kind in ("TT_Mile", "TT_FinMile")
        per_day = hours.get(t.get("clndr_id", ""), hours.get(default, Decimal(8)))
        duration = _decimal(t.get("target_drtn_hr_cnt"))
        status = t.get("status_code")
        wbs = ".".join(full(t.get("wbs_id")))
        if wbs and t.get("wbs_id"):
            needed.add(t["wbs_id"])
        row: dict[str, Any] = {
            "row": len(rows) + 1, "code": code, "name": _title(plan, name, code), "is_milestone": milestone,
            "links": [], "duration_days": 0 if milestone else _days(plan, duration, per_day, code),
            "wbs_code": wbs[:60] or None, "deadline": None,
            "actual_start": _date(t.get("act_start_date")), "actual_finish": _date(t.get("act_end_date")),
            "percent": Decimal(0)}
        left = _decimal(t.get("remain_drtn_hr_cnt"))
        if status == "TK_Complete":
            row["percent"] = Decimal(100)
        elif status == "TK_Active":
            row["remaining_days"] = min(5000, math.ceil(left / per_day))
            if t.get("complete_pct_type") == "CP_Phys":
                row["percent"] = min(Decimal(100), _decimal(t.get("phys_complete_pct")))
            elif duration:
                row["percent"] = round(max(Decimal(0), min(Decimal(1), 1 - left / duration)) * 100, 2)
        for kind_, when in ((t.get("cstr_type"), _date(t.get("cstr_date"))), (t.get("cstr_type2"), _date(t.get("cstr_date2")))):
            if not kind_:
                continue
            if kind_ == "CS_MSOA" and when:
                row["not_before"] = when
            elif kind_ == "CS_MEOB" and when:
                row["deadline"] = when
            elif kind_ in ("CS_MSO", "CS_MANDSTART") and when:
                row["not_before"] = when
                plan.warn("constraint_softened", code)
            elif kind_ in ("CS_MEO", "CS_MANDFIN") and when:
                row["deadline"] = when
                plan.warn("constraint_softened", code)
            else:
                plan.warn("constraint", code)
        if row["percent"] or row["actual_start"]:
            plan.warn("progress", code)
        rows[key] = row
    links = [(p["task_id"], p["pred_task_id"], p.get("pred_type", "PR_FS")[-2:],
              _decimal(p.get("lag_hr_cnt")) / hours.get(default, Decimal(8)))
             for p in tables["TASKPRED"] if p.get("proj_id", project) == project]
    if any(k not in ("FS", "SS", "FF", "SF") for _, _, k, _ in links):
        raise Invalid("The file has a dependency of an unknown type")
    _links(plan, rows, links, summaries)
    done: set[str] = set()
    for wbs_id in needed:
        chain: list[str] = []
        while wbs_id in nodes and nodes[wbs_id].get("proj_node_flag") != "Y" and len(chain) < 40:
            chain.insert(0, wbs_id)
            wbs_id = nodes[wbs_id].get("parent_wbs_id", "")
        parent = None
        for node in chain:
            code = ".".join(full(node))[:60]
            if code not in done:
                done.add(code)
                plan.wbs.append({"code": code, "parent": parent, "name": _title(plan, nodes[node].get("wbs_name", ""), code)})
            parent = code
    plan.rows = list(rows.values())
    return plan


def _decimal(text: str | None) -> Decimal:
    try:
        value = Decimal((text or "0").strip().replace(",", "."))
    except InvalidOperation:
        return Decimal(0)
    return value if value.is_finite() else Decimal(0)


# --- export --------------------------------------------------------------------------------------------------

_HOURS = 8


def to_msproject(name: str, start: dt.date, data_date: dt.date | None, weekend: list[int], holidays: list[dt.date],
                 currency: str, activities: list[Any], dependencies: list[Any], wbs: list[Any]) -> bytes:
    """Microsoft Project XML, which Primavera P6 and most other planning programs can open as well.

    Dates are written as this system calculated them. The other program may recalculate with its own rules.
    """
    root = ET.Element("Project", xmlns=NS)

    def put(parent: ET.Element, tag: str, value: Any) -> None:
        if value is not None:
            ET.SubElement(parent, tag).text = _clean(str(value))
    for tag, value in (("SaveVersion", 14), ("Name", name), ("Title", name), ("ScheduleFromStart", 1),
                       ("StartDate", f"{start}T08:00:00"), ("CurrencyCode", currency), ("CalendarUID", 1),
                       ("DefaultStartTime", "08:00:00"), ("DefaultFinishTime", "17:00:00"), ("MinutesPerDay", 480),
                       ("MinutesPerWeek", 480 * (7 - len(weekend))), ("DaysPerMonth", 20),
                       ("StatusDate", f"{data_date}T17:00:00" if data_date else None), ("NewTasksAreManual", 0)):
        put(root, tag, value)
    calendar = ET.SubElement(ET.SubElement(root, "Calendars"), "Calendar")
    for tag, value in (("UID", 1), ("Name", "Standard"), ("IsBaseCalendar", 1), ("BaseCalendarUID", -1)):
        put(calendar, tag, value)
    week = ET.SubElement(calendar, "WeekDays")
    for day in range(1, 8):
        node = ET.SubElement(week, "WeekDay")
        works = (day + 5) % 7 not in weekend
        put(node, "DayType", day)
        put(node, "DayWorking", int(works))
        if works:
            times = ET.SubElement(node, "WorkingTimes")
            for a, b in (("08:00:00", "12:00:00"), ("13:00:00", "17:00:00")):
                slot = ET.SubElement(times, "WorkingTime")
                put(slot, "FromTime", a)
                put(slot, "ToTime", b)
    if holidays:
        box = ET.SubElement(calendar, "Exceptions")
        for free in sorted(holidays):
            node = ET.SubElement(box, "Exception")
            put(node, "EnteredByOccurrences", 0)
            period = ET.SubElement(node, "TimePeriod")
            put(period, "FromDate", f"{free}T00:00:00")
            put(period, "ToDate", f"{free}T23:59:00")
            for tag, value in (("Occurrences", 1), ("Name", str(free)), ("Type", 1), ("DayWorking", 0)):
                put(node, tag, value)

    tasks = ET.SubElement(root, "Tasks")
    before: dict[Any, list[Any]] = defaultdict(list)
    for d in dependencies:
        before[d.successor_id].append(d)
    by_parent: dict[Any, list[Any]] = defaultdict(list)
    by_item: dict[Any, list[Any]] = defaultdict(list)
    for w in sorted(wbs, key=lambda w: w.code):
        by_parent[w.parent_id].append(w)
    for a in activities:
        by_item[a.work_item_id].append(a)
    uids = {a.id: n for n, a in enumerate(activities, 1)}
    counter = len(uids)
    position = 0

    def holds(item: Any) -> bool:
        return bool(by_item[item.id]) or any(holds(c) for c in by_parent[item.id])

    def dates(item: Any) -> list[tuple[dt.date, dt.date]]:
        return [(_start(a), _finish(a)) for a in by_item[item.id]] + [d for c in by_parent[item.id] for d in dates(c)]

    def task(uid: int, title: str, code: str, level: int, outline: str, first: dt.date, last: dt.date,
             **extra: Any) -> ET.Element:
        nonlocal position
        position += 1
        node = ET.SubElement(tasks, "Task")
        for tag, value in {"UID": uid, "ID": position, "Name": title, "Active": 1, "Manual": 0, "Type": 1, "IsNull": 0,
                           "WBS": code, "OutlineNumber": outline, "OutlineLevel": level, "Priority": 500,
                           "Start": f"{first}T08:00:00", "Finish": f"{last}T17:00:00", **extra}.items():
            put(node, tag, value)
        return node

    def write(parent: Any, level: int, prefix: str) -> None:
        nonlocal counter
        n = 0
        for a in by_item[parent]:
            n += 1
            length = 0 if a.is_milestone else a.duration_days
            left = a.remaining_days if a.remaining_days is not None and not a.actual_finish else None
            node = task(uids[a.id], a.name, a.code, level, f"{prefix}{n}", _start(a), _finish(a),
                        Duration=f"PT{length * _HOURS}H0M0S", DurationFormat=7, Milestone=int(a.is_milestone), Summary=0,
                        Critical=int(a.is_critical), PercentComplete=int(a.percent_complete),
                        ActualStart=f"{a.actual_start}T08:00:00" if a.actual_start else None,
                        ActualFinish=f"{a.actual_finish}T17:00:00" if a.actual_finish else None,
                        RemainingDuration=f"PT{left * _HOURS}H0M0S" if left is not None else None,
                        ConstraintType=4 if a.not_before else 0, CalendarUID=-1,
                        ConstraintDate=f"{a.not_before}T08:00:00" if a.not_before else None,
                        Deadline=f"{a.deadline}T17:00:00" if a.deadline else None, Notes=a.notes)
            for d in before[a.id]:
                if d.predecessor_id in uids:
                    link = ET.SubElement(node, "PredecessorLink")
                    for tag, value in (("PredecessorUID", uids[d.predecessor_id]),
                                       ("Type", {v: k for k, v in _KINDS.items()}[d.kind]), ("CrossProject", 0),
                                       ("LinkLag", d.lag_days * _HOURS * 600), ("LagFormat", 7)):
                        put(link, tag, value)
        for w in by_parent[parent]:
            if not holds(w):
                continue
            n += 1
            counter += 1
            span = dates(w)
            task(counter, w.name, w.code, level, f"{prefix}{n}", min(x for x, _ in span), max(y for _, y in span),
                 Summary=1, Milestone=0)
            write(w.id, level + 1, f"{prefix}{n}.")
    write(None, 1, "")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _start(a: Any) -> dt.date:
    return a.actual_start or a.early_start or dt.date.today()


def _finish(a: Any) -> dt.date:
    return max(a.actual_finish or a.early_finish or _start(a), _start(a))


def _clean(text: str) -> str:
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)
