"""Schedule import and export: planners' notation, all-or-nothing, and a lossless round trip."""

import csv
import io

import pytest

from .conftest import World

GOOD = """code,name,duration_days,milestone,predecessors,not_before,wbs_code
A-10,Dig,5,,,,1
A20,Pour,3,,A-10,,1
BFF,Cure,4,,A20 SS+1; A-10 FF,2026-04-01,
M1,Done,,yes,A20; BFF FS-1,,
"""


def upload(who, text, expect=201, name="plan.csv"):
    return who.p("POST", "/schedule/import", expect=expect, files={"file": (name, text.encode())})


@pytest.mark.parametrize("language", ["en", "fa"])
def test_import_links_and_round_trip(language):
    w = World()
    pm = w.owner
    pm.new("work_items", code="1", name="Ground")
    r = upload(pm, GOOD)
    assert (r["imported"], r["dependencies"], r["warnings"]) == (4, 5, [])
    view = pm.p("GET", "/schedule")
    code = {a["id"]: a["code"] for a in view["activities"]}
    links = {(code[d["predecessor_id"]], code[d["successor_id"]], d["kind"], d["lag_days"]) for d in view["dependencies"]}
    assert links == {("A-10", "A20", "FS", 0), ("A20", "BFF", "SS", 1), ("A-10", "BFF", "FF", 0),
                     ("A20", "M1", "FS", 0), ("BFF", "M1", "FS", -1)}
    assert next(a for a in view["activities"] if a["code"] == "M1")["is_milestone"]
    text = pm.p("GET", "/schedule/export?format=csv").text.lstrip("\ufeff")
    assert {r["Code"]: r["WBS code"] for r in csv.DictReader(io.StringIO(text))}["A20"] == "1"

    copy = World()  # what one project exports, another imports unchanged
    copy.owner.new("work_items", code="1", name="Ground")
    upload(copy.owner, pm.p("GET", f"/schedule/export?format=csv&language={language}").text.lstrip("\ufeff"))
    again = copy.owner.p("GET", "/schedule/export?format=csv").text.lstrip("\ufeff")
    keep = ("Code", "Name", "Duration days", "Predecessors", "WBS code", "Start", "Finish", "Total float")
    a, b = ([{k: r[k] for k in keep} for r in csv.DictReader(io.StringIO(x))] for x in (text, again))
    assert a == b
    assert pm.o("GET", "/audit")["items"][0]["action"] == "imported"


@pytest.mark.parametrize(("text", "row", "message"), [
    ("code,name,predecessors\nA,Dig,Z9", 2, "'Z9' is not an activity"),
    ("code,name,duration_days\nA,Dig,2.5", 2, "not a whole number"),
    ("code,name\nA,Dig\nA,Again", 3, "used twice"),
    ("code,name,not_before\nA,Dig,03/04/2026", 2, "not a date like"),
    ("code,name,wbs_code\nA,Dig,7", 2, "not in the work breakdown"),
    ("code,name,predecessors\nA,Dig,A", 2, "the row itself"),
])
def test_problems_are_reported_and_nothing_is_stored(text, row, message):
    pm = World().owner
    error = upload(pm, text, 422)["error"]
    assert error["details"]["rows"][0]["row"] == row and message in error["details"]["rows"][0]["message"]
    assert pm.p("GET", "/activities")["total"] == 0


def test_loops_existing_codes_and_rights():
    w = World()
    pm = w.owner
    assert upload(pm, "code,name,predecessors\nA,a,B\nB,b,A", 422)["error"]["code"] == "circular_dependency"
    assert pm.p("GET", "/activities")["total"] == 0
    upload(pm, "code,name\nA,a")
    assert "already exists" in upload(pm, "code,name\nA,a", 422)["error"]["details"]["rows"][0]["message"]
    upload(w.join("viewer"), "code,name\nC,c", 403)


def test_a_long_file_is_imported_completely_or_not_at_all(monkeypatch):
    """Rows after the 5,000th used to be dropped while the import reported success."""
    w = World()
    text = "code,name,duration_days\n" + "\n".join(f"L{n},Row {n},1" for n in range(5200))
    assert upload(w.owner, text)["imported"] == 5200
    assert w.owner.p("GET", "/activities?page_size=1")["total"] == 5200
    monkeypatch.setattr("wanger.services.exports.MAX_ROWS", 3)
    refused = upload(World().owner, "code,name,duration_days\n" + "\n".join(f"X{n},Row,1" for n in range(4)), expect=422)
    assert refused["error"]["code"] == "too_many_rows"
