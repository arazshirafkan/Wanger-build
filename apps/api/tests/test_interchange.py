"""Schedules from Microsoft Project and Primavera, and model issues as BCF.

tests/data holds files written by MPXJ, an independent implementation of both schedule formats.
"""

import io
import uuid
import zipfile
from pathlib import Path

import pytest

from wanger.services import planfiles

from .conftest import World

DATA = Path(__file__).parent / "data"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40


@pytest.fixture
def a():
    return World(start_date="2026-03-02").owner


def load(a, name, body=None, expect=201, **data):
    return a.p("POST", "/schedule/import", expect=expect, data=data,
               files={"file": (name, body if body is not None else (DATA / name).read_bytes())})


def network(a):
    view = a.p("GET", "/schedule")
    code = {x["id"]: x["name"] for x in view["activities"]}
    return ({x["name"]: x for x in view["activities"]},
            {(code[d["predecessor_id"]], code[d["successor_id"]], d["kind"], d["lag_days"]) for d in view["dependencies"]})


@pytest.mark.parametrize("name", ["mpxj-plan.xml", "mpxj-plan.xer"])
def test_schedule_written_by_another_program(a, name):
    trial = load(a, name, expect=200, preview="true")
    assert trial["preview"] and trial["imported"] == 4 and a.p("GET", "/activities")["total"] == 0
    r = load(a, name)
    assert (r["imported"], r["dependencies"], r["work_items"]) == (4, 4, 3)
    acts, links = network(a)
    assert links == {("Bore piles", "Pile caps", "FS", 2), ("Pile caps", "Columns", "SS", 3),
                     ("Columns", "Frame complete", "FS", 0), ("Pile caps", "Frame complete", "FF", -1)}
    assert (acts["Pile caps"]["duration_days"], acts["Columns"]["start"]) == (5, "2026-04-01")
    assert acts["Frame complete"]["is_milestone"] and acts["Bore piles"]["actual_start"] == "2026-03-02"
    items = {w["name"]: w for w in a.p("GET", "/work_items")["items"]}
    assert items["Piling"]["parent_id"] == items["Substructure"]["id"]
    assert "progress" in {w["code"] for w in r["warnings"]}
    load(a, name, expect=422)  # a second import would create everything twice


def ms(*tasks, head=""):
    ns = planfiles.NS
    return f'<Project xmlns="{ns}"><MinutesPerDay>480</MinutesPerDay>{head}<Tasks>{"".join(tasks)}</Tasks></Project>'.encode()


def task(uid, name, extra="", hours=8, level=1):
    return (f"<Task><UID>{uid}</UID><Name>{name}</Name><OutlineLevel>{level}</OutlineLevel><WBS>{uid}</WBS>"
            f"<Duration>PT{hours}H0M0S</Duration>{extra}</Task>")


def link(uid, kind=1, lag=0, unit=7):
    return (f"<PredecessorLink><PredecessorUID>{uid}</PredecessorUID><Type>{kind}</Type><LinkLag>{lag}</LinkLag>"
            f"<LagFormat>{unit}</LagFormat></PredecessorLink>")


def test_every_difference_from_the_file_is_reported(a):
    r = load(a, "x.xml", ms(
        task(1, "Phase", "<Summary>1</Summary>"), task(2, "Half days", hours=12, level=2),
        task(3, "After phase", link(1) + link(2, lag=50, unit=19) + link(99) + link(2), level=2),
        task(4, "Fixed", "<ConstraintType>2</ConstraintType><ConstraintDate>2026-04-01T08:00:00</ConstraintDate>"),
        task(5, "Late as possible", "<ConstraintType>1</ConstraintType>"), task(6, "Off", "<Active>0</Active>"),
        task(7, "Elapsed", "<DurationFormat>8</DurationFormat>", hours=48), task(8, "x" * 250)))
    found = {w["code"]: w["params"]["n"] for w in r["warnings"]}
    assert found == {"summary_link": 1, "rounded_duration": 1, "skipped_link": 1, "duplicate_link": 1,
                     "constraint_softened": 1, "constraint": 1, "inactive": 1, "elapsed": 1, "shortened": 1}
    assert r["imported"] == 6
    acts, links = network(a)
    assert acts["Half days"]["duration_days"] == 2 and acts["Elapsed"]["duration_days"] == 2
    assert links == {("Half days", "After phase", "FS", 1)}  # half of two days


def test_damaged_or_hostile_files_are_refused(a):
    bomb = b'<!DOCTYPE x [<!ENTITY a "aaaa">]><Project><Tasks/></Project>'
    for name, body in (("a.xml", b"<Project><Tasks>"), ("a.xml", b"<html/>"), ("a.xml", bomb), ("a.xer", b"hello"),
                       ("a.xml", ms()), ("a.xer", b"ERMHDR\t19\n%T\tPROJECT\n%F\tproj_id\n%R\t1\n%R\t2\n%E")):
        assert load(a, name, body, 422)["error"]["message"]
    loop = ms(task(1, "A", link(2)), task(2, "B", link(1)))
    assert load(a, "a.xml", loop, 422)["error"]["code"] == "circular_dependency"
    future = ms(task(1, "A", "<ActualStart>2190-01-01T08:00:00</ActualStart>"))
    load(a, "a.xml", future, 422)
    assert a.p("GET", "/activities")["total"] == 0 == a.p("GET", "/work_items")["total"]


def test_export_can_be_imported_again_without_loss(a):
    load(a, "mpxj-plan.xml")
    first = network(a)
    body = a.p("GET", "/schedule/export/msproject").content
    b = World(start_date="2026-03-02").owner
    load(b, "back.xml", body)
    second = network(b)
    assert first[1] == second[1]
    keep = ("code", "duration_days", "start", "finish", "total_float", "is_critical", "percent_complete", "actual_start")
    assert {n: [x[k] for k in keep] for n, x in first[0].items()} == {n: [x[k] for k in keep] for n, x in second[0].items()}


# --- BCF -----------------------------------------------------------------------------------------------------


def bcf(guid, title="Pipe hits beam", comments=(), status="Open", files=(), markup=None, version="2.1"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("bcf.version", f'<Version VersionId="{version}"/>')
        notes = "".join(f'<Comment Guid="{g}"><Date>2026-03-01T10:00:00Z</Date><Author>x</Author><Comment>{t}</Comment>'
                        "</Comment>" for g, t in comments)
        z.writestr(f"{guid}/markup.bcf", markup or (
            f'<Markup><Topic Guid="{guid}" TopicType="Clash" TopicStatus="{status}"><Title>{title}</Title>'
            "<Priority>Major</Priority><Labels>MEP</Labels><CreationDate>2026-03-01T09:00:00Z</CreationDate>"
            f"<CreationAuthor>modeller</CreationAuthor></Topic>{notes}<Viewpoints Guid=\"{uuid.uuid4()}\"><Viewpoint>v.bcfv"
            "</Viewpoint><Snapshot>s.png</Snapshot></Viewpoints></Markup>"))
        z.writestr(f"{guid}/v.bcfv", '<VisualizationInfo><Components><Selection><Component IfcGuid="0$abc"/></Selection>'
                   "</Components><PerspectiveCamera><CameraViewPoint><X>1.5</X><Y>2</Y><Z>3</Z></CameraViewPoint>"
                   "<CameraDirection><X>0</X><Y>1</Y><Z>0</Z></CameraDirection><CameraUpVector><X>0</X><Y>0</Y><Z>1</Z>"
                   "</CameraUpVector><FieldOfView>60</FieldOfView></PerspectiveCamera></VisualizationInfo>")
        for name, body in files or ((f"{guid}/s.png", PNG),):
            z.writestr(name, body)
    return out.getvalue()


def take(a, body, expect=201):
    return a.p("POST", "/model_issues/import", expect=expect, files={"file": ("x.bcf", body)})


def test_bcf_round_trip_between_two_projects(a):
    guid, said = str(uuid.uuid4()), str(uuid.uuid4())
    assert take(a, bcf(guid, comments=[(said, "Move it")]))["created"] == 1
    issue = a.p("GET", "/model_issues")["items"][0]
    assert (issue["guid"], issue["kind"], issue["priority"], issue["bcf"]["elements"]) == (guid, "clash", "high", ["0$abc"])
    assert len(a.p("GET", f"/attachments?entity_type=model_issues&entity_id={issue['id']}")) == 1
    a.p("POST", "/comments", {"entity_type": "model_issues", "entity_id": issue["id"], "body": "Moved 40 mm"}, 201)
    a.act("model_issues", issue["id"], "resolve")
    body = a.p("GET", "/model_issues/export/bcf").content
    assert b"@" not in b"".join(zipfile.ZipFile(io.BytesIO(body)).read(n) for n in zipfile.ZipFile(io.BytesIO(body)).namelist())
    other = World().owner
    take(other, body)
    copy = other.p("GET", "/model_issues")["items"][0]
    assert (copy["guid"], copy["status"], copy["title"]) == (guid, "resolved", issue["title"])
    assert [c["text"] for c in copy["bcf"]["comments"]] == ["Move it", "Moved 40 mm"]
    assert copy["bcf"]["camera"] == issue["bcf"]["camera"] and copy["bcf"]["author"] == "modeller"
    # The file comes back: nothing is created twice, and our own comment is recognised.
    assert take(a, body) == {"created": 0, "commented": 0, "differences": [], "pictures_refused": 0}


def test_bcf_never_overwrites_what_people_decided_here(a):
    guid = str(uuid.uuid4())
    take(a, bcf(guid))
    issue = a.p("GET", "/model_issues")["items"][0]
    a.act("model_issues", issue["id"], "close")
    r = take(a, bcf(guid, title="Renamed", comments=[(str(uuid.uuid4()), "New")]))
    assert r["commented"] == 1 and {d["field"] for d in r["differences"]} == {"status", "title"}
    now = a.get("model_issues", issue["id"])
    assert (now["status"], now["title"], len(now["bcf"]["comments"])) == ("closed", issue["title"], 1)


def test_bcf_version_3_and_bad_files(a):
    guid = str(uuid.uuid4())
    three = (f'<Markup><Topic Guid="{guid}" TopicType="Request" TopicStatus="In Progress"><Title>Three</Title><Labels>'
             f'<Label>A</Label></Labels><Comments><Comment Guid="{uuid.uuid4()}"><Comment>Hi</Comment></Comment></Comments>'
             '<Viewpoints><ViewPoint Guid="x"><Viewpoint>v.bcfv</Viewpoint></ViewPoint></Viewpoints></Topic></Markup>')
    take(a, bcf(guid, markup=three, version="3.0"))
    i = a.p("GET", "/model_issues")["items"][0]
    assert (i["status"], i["kind"], i["bcf"]["labels"], len(i["bcf"]["comments"])) == ("in_progress", "request", ["A"], 1)
    fake = take(a, bcf(str(uuid.uuid4()), files=[("x/s.png", b"no")]))
    assert fake["created"] == 1  # the picture it names is missing
    bad = str(uuid.uuid4())
    assert take(a, bcf(bad, files=[(f"{bad}/s.png", b"<script>")]))["pictures_refused"] == 1
    for body in (b"no zip", bcf(guid, version="1.0"), bcf(guid, markup="<Markup"), bcf(guid, markup="<Markup/>"),
                 bcf("not-a-guid")):
        take(a, body, 422)


def test_bcf_needs_the_right_to_collaborate(world):
    viewer = world.join("viewer")
    viewer.p("POST", "/model_issues/import", expect=403, files={"file": ("x.bcf", bcf(str(uuid.uuid4())))})
