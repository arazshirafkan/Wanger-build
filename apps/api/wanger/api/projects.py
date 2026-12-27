"""Project endpoints that are more than a register: schedule, cost, files, intelligence, AI and sync."""

import datetime as dt
import io
import re
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from decimal import Decimal
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, or_, select

from .. import models as m
from ..core.context import Ctx
from ..core.errors import Conflict, Forbidden, Invalid, NotFound
from ..core.money import ZERO, round_money
from ..core.resource import (
    REGISTRY,
    Resource,
    _editable,
    create,
    fetch,
    label_ids,
    label_of,
    lines_of,
    notify,
    record,
    resolve,
)
from ..core.resource import _approvers as approvers
from ..core.storage import INLINE, get_storage, receive
from ..services import (
    ai,
    bcf,
    cashflow,
    estimating,
    exports,
    files,
    finance,
    graph,
    intelligence,
    labels,
    planfiles,
    schedule,
    sync,
)
from ..services.labels import label, tr
from .deps import OrgCtx, ProjectCtx, reply
from .orgs import history_rows

router = APIRouter(prefix="/orgs/{org_id}/projects/{project_id}")
_IN = ConfigDict(extra="forbid", str_strip_whitespace=True)
Format = Literal["csv", "xlsx", "pdf"]
Language = Annotated[Literal["en", "fa"] | None, Query(description="Defaults to the language of your account")]


def reader(ctx: Ctx, language: str | None) -> str:
    return language or (ctx.user.locale if ctx.user.locale in labels.LANGUAGES else "en")


def download(content: bytes, name: str, kind: str) -> Response:
    return Response(content, media_type=exports.TYPES[kind], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{name}.{kind}')}"})


# --- project -------------------------------------------------------------------------------------------------


class Duplicate(BaseModel):
    model_config = _IN
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    start_date: dt.date


@router.get("/access", tags=["Projects"])
def access(ctx: ProjectCtx):
    """The caller's permissions inside this project."""
    return reply({"permissions": sorted(ctx.permissions)})


@router.get("/overview", tags=["Intelligence"])
def overview(ctx: ProjectCtx):
    ctx.require("project.read")
    return reply(intelligence.overview(ctx))


@router.post("/duplicate", status_code=201, tags=["Projects"])
def duplicate(body: Duplicate, ctx: ProjectCtx):
    """Copy structure (phases, WBS, activities, logic) without actuals, costs or people."""
    ctx.require("project.create")
    old = ctx.project
    assert old
    shift = body.start_date - old.start_date
    new = create(ctx, REGISTRY["projects"], {
        "code": body.code, "name": body.name, "start_date": body.start_date, "currency": old.currency,
        "target_finish": old.target_finish + shift if old.target_finish else None, "project_type": old.project_type,
        "description": old.description, "priority": old.priority, "tags": old.tags, "timezone": old.timezone,
        "client_name": old.client_name, "location": old.location})
    ids: dict[uuid.UUID, uuid.UUID] = {}

    def moved(day: dt.date | None) -> dt.date | None:
        return day + shift if day else None

    def copy(row: Any, **values: Any) -> None:
        skip = {"id", "created_at", "updated_at", "version", "status"}
        data = {c.name: getattr(row, c.name) for c in row.__table__.columns if c.name not in skip}
        for col in row.__table__.columns:
            if col.info.get("ref") in ("work_items", "project_phases", "activities") and data[col.name]:
                data[col.name] = ids[data[col.name]]
        clone = type(row)(**(data | {"project_id": new.id, "created_by_id": ctx.user.id} | values))
        clone.id = ids[row.id] = uuid.uuid4()
        ctx.db.add(clone)

    def rows(model: Any) -> list[Any]:
        return list(ctx.db.scalars(select(model).where(model.project_id == old.id, model.deleted_at.is_(None))))

    for phase in rows(m.ProjectPhase):
        copy(phase, start_date=moved(phase.start_date), end_date=moved(phase.end_date))
    ctx.db.flush()
    waiting = rows(m.WorkItem)
    while waiting:  # parents before children
        ready = [w for w in waiting if w.parent_id is None or w.parent_id in ids]
        for w in ready:
            copy(w)
            ctx.db.flush()
        waiting = [w for w in waiting if w.id not in ids]
        if not ready:
            break
    for a in rows(m.Activity):
        copy(a, actual_start=None, actual_finish=None, remaining_days=None, percent_complete=Decimal(0),
             responsible_id=None, not_before=moved(a.not_before), deadline=moved(a.deadline))
    ctx.db.flush()
    for d in rows(m.ActivityDependency):
        copy(d)
    ctx.db.flush()
    target = Ctx(db=ctx.db, user=ctx.user, org=ctx.org, permissions=ctx.permissions, project=new)
    schedule.recalculate(target)
    ctx.db.commit()
    return reply({"id": new.id}, 201)


@router.get("/team", tags=["Projects"])
def team(ctx: ProjectCtx):
    rows = ctx.db.execute(
        select(m.ProjectMembership, m.User.name, m.User.email, func.coalesce(m.Role.name, ""))
        .join(m.User, m.User.id == m.ProjectMembership.user_id)
        .outerjoin(m.Membership, (m.Membership.user_id == m.User.id) & (m.Membership.organization_id == ctx.org.id))
        .outerjoin(m.Role, m.Role.id == func.coalesce(m.ProjectMembership.role_id, m.Membership.role_id))
        .where(m.ProjectMembership.project_id == ctx.project_id, m.ProjectMembership.deleted_at.is_(None))
        .order_by(m.User.name)).all()
    return reply([{"id": p.id, "user_id": p.user_id, "name": n, "email": e, "role": r, "role_id": p.role_id,
                   "responsibility": p.responsibility} for p, n, e, r in rows])


class TeamMember(BaseModel):
    model_config = _IN
    user_id: uuid.UUID
    role_id: uuid.UUID | None = None
    responsibility: str | None = Field(None, max_length=200)


@router.put("/team", tags=["Projects"])
def set_team_member(body: TeamMember, ctx: ProjectCtx):
    ctx.require("project.write")
    from ..core.context import role_permissions
    if not ctx.db.scalar(select(m.Membership.id).where(
            m.Membership.organization_id == ctx.org.id, m.Membership.user_id == body.user_id,
            m.Membership.is_active, m.Membership.deleted_at.is_(None))):
        raise Invalid("Choose an active member of this organization", details={"field": "user_id"})
    if body.role_id:
        role = ctx.db.scalar(select(m.Role).where(m.Role.id == body.role_id, m.Role.organization_id == ctx.org.id,
                                                  m.Role.deleted_at.is_(None)))
        if role is None:
            raise Invalid("Choose a role from this organization", details={"field": "role_id"})
        granted = {p for p in role_permissions(ctx.db, role.id) if not p.startswith("org.")}
        if not granted <= ctx.permissions:
            raise Forbidden("You cannot assign a role with more permissions than your own")
    row = ctx.db.scalar(select(m.ProjectMembership).where(
        m.ProjectMembership.project_id == ctx.project_id, m.ProjectMembership.user_id == body.user_id,
        m.ProjectMembership.deleted_at.is_(None)))
    if row is None:
        row = m.ProjectMembership(id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id,
                                  user_id=body.user_id, created_by_id=ctx.user.id)
        ctx.db.add(row)
    row.role_id, row.responsibility = body.role_id, body.responsibility
    ctx.db.flush()
    person = ctx.db.get(m.User, body.user_id)
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, project_id=ctx.project_id, actor_id=ctx.user.id,
                          action="updated", entity_type="project_memberships", entity_id=row.id,
                          label=person and person.name, changes={"role_id": [None, str(body.role_id)]}))
    if ctx.project:
        notify(ctx, [body.user_id], "added_to_project", ctx.project)
    ctx.db.commit()
    return reply({"id": row.id})


@router.delete("/team/{member_id}", status_code=204, tags=["Projects"])
def remove_team_member(member_id: uuid.UUID, ctx: ProjectCtx):
    ctx.require("project.write")
    row = ctx.db.scalar(select(m.ProjectMembership).where(
        m.ProjectMembership.id == member_id, m.ProjectMembership.project_id == ctx.project_id,
        m.ProjectMembership.deleted_at.is_(None)))
    if row is None:
        raise NotFound("Team member")
    row.deleted_at = dt.datetime.now(dt.UTC)
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, project_id=ctx.project_id, actor_id=ctx.user.id,
                          action="deleted", entity_type="project_memberships", entity_id=row.id, changes={}))
    ctx.db.commit()


@router.get("/history", tags=["Audit"])
def history(ctx: ProjectCtx, page: Annotated[int, Query(ge=1)] = 1, entity_id: uuid.UUID | None = None):
    """Activity history, limited to record types the reader can open."""
    ctx.require("project.read")
    allowed = [n for n, r in REGISTRY.items() if ctx.can(f"{r.area}.read")] + ["project_memberships"]
    query = select(m.AuditLog).where(m.AuditLog.project_id == ctx.project_id, m.AuditLog.entity_type.in_(allowed))
    if entity_id:
        query = query.where(m.AuditLog.entity_id == entity_id)
    return reply(history_rows(ctx, query, page))


@router.get("/search", tags=["Projects"])
def search(ctx: ProjectCtx, q: Annotated[str, Query(min_length=2, max_length=100)]):
    """Global search over every register the reader can open."""
    pattern = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    out = []
    for res in REGISTRY.values():
        if not res.project_scoped or not ctx.can(f"{res.area}.read") or res.name in (
                "document_revisions", "comments", "activity_dependencies", "rfi_responses"):
            continue
        columns = [getattr(res.model, c) for c in res.search if res.columns[c].type.python_type is str]
        if not columns:
            continue
        for obj in ctx.db.scalars(select(res.model).where(
                res.model.project_id == ctx.project_id, res.model.deleted_at.is_(None),
                or_(*(c.ilike(pattern) for c in columns))).order_by(res.model.updated_at.desc()).limit(5)):
            out.append({"type": res.name, "id": obj.id, "label": label_of(obj), "status": getattr(obj, "status", None)})
    return reply(out[:40])


# --- schedule ------------------------------------------------------------------------------------------------


@router.get("/schedule", tags=["Schedule"])
def get_schedule(ctx: ProjectCtx):
    ctx.require("planning.read")
    return reply(schedule.view(ctx))


class DataDate(BaseModel):
    model_config = _IN
    data_date: dt.date | None


@router.put("/schedule/data-date", tags=["Schedule"])
def set_data_date(body: DataDate, ctx: ProjectCtx):
    ctx.require("planning.write")
    assert ctx.project
    old, ctx.project.data_date = ctx.project.data_date, body.data_date
    ctx.db.flush()
    record(ctx, "updated", ctx.project, {"data_date": [str(old), str(body.data_date)]})
    schedule.recalculate(ctx)
    ctx.db.commit()
    return reply(schedule.view(ctx))


@router.get("/schedule/export", tags=["Schedule"])
def export_schedule(ctx: ProjectCtx, format: Format = "csv", language: Language = None):
    """Uses the columns that the import accepts, followed by the calculated dates."""
    lang = reader(ctx, language)
    ctx.require("planning.read")
    assert ctx.project
    acts, deps = schedule.load(ctx)
    codes = {a.id: a.code for a in acts}
    before: dict[uuid.UUID, list[str]] = {}
    for d in deps:
        plain = d.kind == "FS" and not d.lag_days
        before.setdefault(d.successor_id, []).append(
            codes[d.predecessor_id] + ("" if plain else f" {d.kind}{d.lag_days:+d}" if d.lag_days else f" {d.kind}"))
    wbs = dict(ctx.db.execute(select(m.WorkItem.id, m.WorkItem.code).where(
        m.WorkItem.project_id == ctx.project_id)).tuples().all())
    header = [label(lang, c) for c in (*exports.SCHEDULE_COLUMNS, "start", "finish", "total_float", "is_critical",
                                       "percent_complete")]
    rows = [[a.code, a.name, a.duration_days, "yes" if a.is_milestone else "", "; ".join(sorted(before.get(a.id, []))),
             a.not_before, a.deadline, wbs.get(a.work_item_id) if a.work_item_id else None,
             a.actual_start or a.early_start, a.actual_finish or a.early_finish, a.total_float,
             "yes" if a.is_critical else "", a.percent_complete] for a in acts]
    body = exports.render(format, tr(lang, "Schedule"), f"{ctx.project.code} {ctx.project.name}", header, rows,
                          [18, 50, 16, 14, 34, 20, 20, 16, 20, 20, 14, 14, 14], language=lang)
    return download(body, f"{ctx.project.code}-schedule", format)


@router.get("/schedule/export/msproject", tags=["Schedule"])
def export_msproject(ctx: ProjectCtx):
    """Microsoft Project XML. Primavera P6 can import the same file."""
    ctx.require("planning.read")
    assert ctx.project
    acts, deps = schedule.load(ctx)
    items = list(ctx.db.scalars(select(m.WorkItem).where(
        m.WorkItem.project_id == ctx.project_id, m.WorkItem.deleted_at.is_(None))))
    free = list(ctx.db.scalars(select(m.Holiday.day).where(
        m.Holiday.organization_id == ctx.org.id, m.Holiday.deleted_at.is_(None))))
    body = planfiles.to_msproject(ctx.project.name, ctx.project.start_date, ctx.project.data_date, ctx.org.weekend_days,
                                  free, ctx.project.currency, acts, deps, items)
    return Response(body, media_type="application/xml", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{ctx.project.code}-schedule.xml')}"})


@router.post("/schedule/import", status_code=201, tags=["Schedule"])
def import_schedule(ctx: ProjectCtx, file: Annotated[UploadFile, File()], preview: Annotated[bool, Form()] = False):
    """CSV, Excel, Microsoft Project XML or Primavera XER. Adds activities, their links and missing WBS elements.

    All rows are imported, or none, and existing activities are never changed. ``preview`` runs every check and reports
    what would happen without saving anything.
    """
    ctx.require("planning.write")
    assert ctx.project
    name = file.filename or ""
    if name.lower().endswith((".xml", ".xer")):
        plan = planfiles.read(file.file, name)
    else:
        plan = planfiles.Plan("table", exports.read_schedule(file.file, name))
    rows = plan.rows
    weekend = plan.notes.pop("_weekend", [""])[0]
    if weekend and weekend != ",".join(map(str, sorted(ctx.org.weekend_days))):
        plan.warn("calendar")
    # The same lock as every schedule change, so that a concurrent edit cannot complete a loop.
    ctx.db.execute(select(m.Project.id).where(m.Project.id == ctx.project_id).with_for_update(key_share=True))
    ids = {a.code: a.id for a in schedule.load(ctx)[0]}
    wbs = {w.code: w.id for w in ctx.db.scalars(select(m.WorkItem).where(
        m.WorkItem.project_id == ctx.project_id, m.WorkItem.deleted_at.is_(None)))}
    now = dt.datetime.now(dt.UTC)
    own: dict[str, Any] = {"organization_id": ctx.org.id, "project_id": ctx.project_id, "created_by_id": ctx.user.id,
                           "created_at": now}
    new_items = [w for w in plan.wbs if w["code"] not in wbs]
    for w in new_items:
        wbs[w["code"]] = uuid.uuid4()
        ctx.db.add(m.WorkItem(id=wbs[w["code"]], code=w["code"], name=w["name"], parent_id=wbs.get(w["parent"]), **own))
        ctx.db.flush()
    errors = [{"row": r["row"], "message": f"code: {r['code']!r} already exists in this project"}
              for r in rows if r["code"] in ids]
    errors += [{"row": r["row"], "message": f"wbs_code: {r['wbs_code']!r} is not in the work breakdown"}
               for r in rows if r["wbs_code"] and r["wbs_code"] not in wbs]
    acts = REGISTRY["activities"].create_model
    fields = ("code", "name", "duration_days", "is_milestone", "not_before", "deadline", "actual_start", "actual_finish",
              "remaining_days", "notes")
    today = finance.today(ctx)
    new_acts: list[dict[str, Any]] = []
    new_links: list[dict[str, Any]] = []
    for r in rows:
        data = acts.model_validate({k: r[k] for k in fields if r.get(k) is not None}).model_dump(exclude_unset=True)
        start, end = data.get("actual_start"), data.get("actual_finish")
        if max(filter(None, (start, end)), default=today) > today or (start and end and end < start):
            errors.append({"row": r["row"], "message": f"{r['code']}: the actual dates are in the future or out of order"})
        done = Decimal(100) if end else min(r.get("percent") or ZERO, Decimal(100))
        ids.setdefault(r["code"], uuid.uuid4())
        new_acts.append({"id": ids[r["code"]], "work_item_id": wbs.get(r["wbs_code"]), "percent_complete": done, **own,
                         **dict.fromkeys(fields), "is_milestone": False, "duration_days": 1, **data})
    links = 0
    for r in rows:
        used = set()
        for code, kind, lag in r["links"]:
            if code not in ids:
                errors.append({"row": r["row"], "message": f"predecessors: {code!r} is not an activity"})
            elif code == r["code"] or (code, kind) in used:
                errors.append({"row": r["row"], "message": f"predecessors: {code!r} is repeated or the row itself"})
            else:
                used.add((code, kind))
                links += 1
                new_links.append({"id": uuid.uuid4(), "predecessor_id": ids[code], "successor_id": ids[r["code"]],
                                  "kind": kind, "lag_days": lag, **own})
    exports.refuse(errors)
    ctx.db.flush()
    # Every row has the same keys, so each list becomes a few large statements.
    if new_acts:
        ctx.db.execute(insert(m.Activity), new_acts)
    if new_links:
        ctx.db.execute(insert(m.ActivityDependency), new_links)
    result = schedule.recalculate(ctx)  # refuses loops, which undoes the import
    record(ctx, "imported", ctx.project, {"activities": [None, len(rows)], "dependencies": [None, links],
                                          "work_items": [None, len(new_items)], "source": [None, name[-120:]]})
    out = {"imported": len(rows), "dependencies": links, "work_items": len(new_items), "finish": result.finish,
           "file_data_date": plan.data_date, "warnings": plan.warnings(), "preview": preview}
    if preview:
        ctx.db.rollback()
        return reply(out, 200)
    ctx.db.commit()
    return reply(out, 201)


# --- model issues --------------------------------------------------------------------------------------------


@router.post("/model_issues/import", status_code=201, tags=["Model issue"])
def import_bcf(ctx: ProjectCtx, file: Annotated[UploadFile, File()]):
    """Issues from a BCF file. A known issue only receives new comments; other differences are listed, not applied."""
    ctx.require("collaboration.write")
    topics = bcf.read(file.file)
    known = {i.guid: i for i in ctx.db.scalars(select(m.ModelIssue).where(
        m.ModelIssue.project_id == ctx.project_id, m.ModelIssue.deleted_at.is_(None)).with_for_update(key_share=True))}
    created, commented, differs, no_picture = 0, 0, [], 0
    for t in topics:
        issue = known.get(t["guid"])
        if issue:
            old = {c["guid"] for c in issue.bcf.get("comments", [])} | {str(c) for c in ctx.db.scalars(
                select(m.Comment.id).where(m.Comment.entity_id == issue.id))}
            new = [c for c in t["bcf"]["comments"] if c["guid"] not in old]
            if new:
                issue.bcf = issue.bcf | {"comments": [*issue.bcf.get("comments", []), *new][-500:]}
                record(ctx, "imported", issue, {"comments": [None, len(new)]})
                commented += 1
            for name in ("status", "priority", "title", "due_date"):
                if getattr(issue, name) != t[name]:
                    differs.append({"number": issue.number, "field": name, "here": getattr(issue, name), "file": t[name]})
            continue
        issue = create(ctx, REGISTRY["model_issues"], {
            k: t[k] for k in ("title", "description", "kind", "priority", "due_date") if t[k] is not None},
            guid=t["guid"], bcf=t["bcf"], status=t["status"])
        known[t["guid"]] = issue
        created += 1
        if t["snapshot"]:
            try:
                stored = receive(io.BytesIO(t["snapshot"][1]), t["snapshot"][0], _file_prefix(ctx))
            except Invalid:
                no_picture += 1  # not an image we accept, or refused by the scanner; the issue itself is still useful
                continue
            stored.temp.close()
            ctx.db.add(m.Attachment(
                organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id, caption="BCF",
                entity_type="model_issues", entity_id=issue.id, file_name=stored.file_name, size_bytes=stored.size_bytes,
                content_type=stored.content_type, sha256=stored.sha256, storage_key=stored.storage_key))
    ctx.db.commit()
    return reply({"created": created, "commented": commented, "differences": differs[:200],
                  "pictures_refused": no_picture}, 201)


@router.get("/model_issues/export/bcf", tags=["Model issue"])
def export_bcf(ctx: ProjectCtx, status: str | None = None):
    """Every issue as BCF 2.1, with comments, the camera, the chosen elements and the first picture."""
    ctx.require("collaboration.read")
    assert ctx.project
    query = select(m.ModelIssue).where(m.ModelIssue.project_id == ctx.project_id, m.ModelIssue.deleted_at.is_(None))
    if status:
        query = query.where(m.ModelIssue.status.in_(status.split(",")))
    issues = list(ctx.db.scalars(query.order_by(m.ModelIssue.number).limit(bcf.MAX_TOPICS + 1)))
    if len(issues) > bcf.MAX_TOPICS:
        raise Invalid(f"More than {bcf.MAX_TOPICS} issues match. Narrow the filter.", code="too_many_rows")
    ids = [i.id for i in issues]
    said: dict[uuid.UUID, list[m.Comment]] = {}
    for c in ctx.db.scalars(select(m.Comment).where(
            m.Comment.entity_type == "model_issues", m.Comment.entity_id.in_(ids), m.Comment.deleted_at.is_(None))
            .order_by(m.Comment.created_at)):
        said.setdefault(c.entity_id, []).append(c)
    pictures: dict[uuid.UUID, m.Attachment] = {}
    for f in ctx.db.scalars(select(m.Attachment).where(
            m.Attachment.entity_type == "model_issues", m.Attachment.entity_id.in_(ids), m.Attachment.deleted_at.is_(None),
            m.Attachment.content_type.in_(("image/png", "image/jpeg")), m.Attachment.size_bytes < 10_000_000)
            .order_by(m.Attachment.created_at)):
        pictures.setdefault(f.entity_id, f)
    people = {i.created_by_id for i in issues} | {i.assignee_id for i in issues} | {
        c.created_by_id for x in said.values() for c in x}
    # Names, not e-mail addresses: the file leaves the organization.
    names: dict[uuid.UUID | None, str] = dict(ctx.db.execute(select(m.User.id, m.User.name).where(m.User.id.in_(people - {None}))).tuples().all())
    body = bcf.write([{
        "guid": i.guid, "bcf": i.bcf, "title": i.title, "kind": i.kind, "priority": i.priority, "status": i.status,
        "index": n, "due_date": i.due_date, "description": i.description, "author": names.get(i.created_by_id),
        "assignee": names.get(i.assignee_id), "created_at": i.created_at, "updated_at": i.updated_at or i.created_at,
        "comments": [*i.bcf.get("comments", []), *(
            {"guid": str(c.id), "author": names.get(c.created_by_id), "text": c.body,
             "date": f"{c.created_at.astimezone(dt.UTC):%Y-%m-%dT%H:%M:%SZ}"} for c in said.get(i.id, []))],
        "snapshot": b"".join(get_storage().open(pictures[i.id].storage_key)) if i.id in pictures else None,
    } for n, i in enumerate(issues, 1)])
    return Response(body, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{ctx.project.code}-issues.bcf')}"})


# --- estimating ----------------------------------------------------------------------------------------------


def _estimate(ctx: Ctx, estimate_id: uuid.UUID, lock: bool = False) -> m.Estimate:
    ctx.require("estimating.read")
    return fetch(ctx, REGISTRY["estimates"], estimate_id, lock=lock)


@router.post("/estimates/{estimate_id}/revise", status_code=201, tags=["Estimating"])
def revise_estimate(estimate_id: uuid.UUID, ctx: ProjectCtx):
    ctx.require("estimating.write")
    new = estimating.revise(ctx, _estimate(ctx, estimate_id, lock=True))
    ctx.db.commit()
    return reply({"id": new.id}, 201)


@router.get("/estimates/{estimate_id}/compare/{other_id}", tags=["Estimating"])
def compare_estimates(estimate_id: uuid.UUID, other_id: uuid.UUID, ctx: ProjectCtx):
    return reply(estimating.compare(ctx, _estimate(ctx, estimate_id), _estimate(ctx, other_id)))


class ToBudget(BaseModel):
    model_config = _IN
    group_by: Literal["section", "item"] = "section"


@router.post("/estimates/{estimate_id}/budget", status_code=201, tags=["Estimating"])
def estimate_to_budget(estimate_id: uuid.UUID, body: ToBudget, ctx: ProjectCtx):
    ctx.require("cost.write")
    budget = estimating.to_budget(ctx, _estimate(ctx, estimate_id, lock=True), body.group_by)
    ctx.db.commit()
    return reply({"id": budget.id}, 201)


@router.post("/estimates/{estimate_id}/import", status_code=201, tags=["Estimating"])
def import_boq(estimate_id: uuid.UUID, ctx: ProjectCtx, file: Annotated[UploadFile, File()]):
    """All rows are imported, or none."""
    ctx.require("estimating.write")
    est = _estimate(ctx, estimate_id, lock=True)
    rows = exports.read_boq(file.file, file.filename or "")
    base = ctx.db.scalar(select(func.coalesce(func.max(m.EstimateLine.position), -1)).where(
        m.EstimateLine.estimate_id == est.id, m.EstimateLine.deleted_at.is_(None)))
    now = dt.datetime.now(dt.UTC)
    if est.status != "draft":
        raise Conflict("Create a new revision to change this estimate", code="locked")
    for n, row in enumerate(rows, 1):
        data = REGISTRY["estimate_lines"].create_model.model_validate(
            {**{k: v for k, v in row.items() if k != "quantity"}, "entered_quantity": row.get("quantity"),
             "estimate_id": est.id}).model_dump(exclude_unset=True)
        line = m.EstimateLine(organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id,
                              created_at=now, position=(base or 0) + n, variables={}, **data)
        for col in ("waste_percent", "material_rate", "labour_rate", "equipment_rate", "other_rate"):
            if getattr(line, col) is None:
                setattr(line, col, ZERO)
        estimating.price_line(ctx, line, {"measurements": []}, True)
        ctx.db.add(line)
    ctx.db.flush()
    estimating.retotal(ctx, est)
    ctx.db.flush()
    record(ctx, "imported", est, {"rows": [None, len(rows)]})
    ctx.db.commit()
    return reply({"imported": len(rows)}, 201)


@router.get("/estimates/{estimate_id}/export", tags=["Estimating"])
def export_estimate(estimate_id: uuid.UUID, ctx: ProjectCtx, format: Format = "xlsx", language: Language = None):
    lang = reader(ctx, language)
    est = _estimate(ctx, estimate_id)
    assert ctx.project
    lines = ctx.db.scalars(select(m.EstimateLine).where(
        m.EstimateLine.estimate_id == est.id, m.EstimateLine.deleted_at.is_(None))
        .order_by(m.EstimateLine.position, m.EstimateLine.code)).all()
    header = [label(lang, c) for c in ("section", "code", "description", "unit", "net_quantity", "waste_percent",
                                       "gross_quantity", "unit_rate", "amount")]
    header[-1] += f" {est.currency}"
    rows: list[list[Any]] = [[x.section, x.code, x.description, x.unit, x.net_quantity, x.waste_percent,
                              x.gross_quantity, x.unit_rate, x.amount] for x in lines]
    notes = [f"{label(lang, name)}{f' {share.normalize():f}%' if share is not None else ''}: {value:,.2f} {est.currency}"
             for name, share, value in (
                 ("direct_cost", None, est.direct_cost), ("overhead", est.overhead_percent, est.overhead_amount),
                 ("contingency", est.contingency_percent, est.contingency_amount),
                 ("tax", est.tax_percent, est.tax_amount), ("total", None, est.total))]
    title = f"{est.number} r{est.revision} {est.name}"
    body = exports.render(format, title, f"{ctx.project.code} {ctx.project.name}. {label(lang, est.status)}", header, rows,
                          [28, 20, 84, 12, 24, 16, 24, 26, 32], notes, lang)
    return download(body, f"{ctx.project.code}-{est.number}-r{est.revision}", format)


class Preview(BaseModel):
    model_config = _IN
    formula: str = Field(max_length=500)
    variables: dict[str, Any] = Field(default_factory=dict)


@router.post("/formula", tags=["Estimating"])
def preview_formula(body: Preview, ctx: ProjectCtx):
    from ..core import expr
    ctx.require("estimating.read")
    names = expr.variables(body.formula)
    values = estimating.numeric_variables({k: v for k, v in body.variables.items() if v not in (None, "")})
    missing = [n for n in names if n not in values]
    return reply({"variables": names, "missing": missing,
                  "result": None if missing else expr.evaluate(body.formula, values).quantize(estimating.QUANTUM)})


# --- cost ----------------------------------------------------------------------------------------------------


@router.get("/cost-report", tags=["Cost"])
def cost_report(ctx: ProjectCtx):
    ctx.require("cost.read")
    return reply(finance.cost_report(ctx))


@router.get("/cost-report/export", tags=["Cost"])
def export_cost_report(ctx: ProjectCtx, format: Format = "xlsx", language: Language = None):
    ctx.require("cost.read")
    lang = reader(ctx, language)
    assert ctx.project
    report = finance.cost_report(ctx)
    cols = ["original", "approved_changes", "revised", "committed", "actual", "paid", "forecast", "variance"]
    header = [label(lang, c) for c in ("code", "name", *cols, "forecast_method")]
    rows = [[r["code"] or "-", r["name"] or tr(lang, "Not allocated"), *(r[c] for c in cols), label(lang, r["forecast_method"])]
            for r in report["rows"]]
    rows.append(["", tr(lang, "Total"), *(report["totals"][c] for c in cols), ""])
    body = exports.render(format, f"{tr(lang, 'Cost report')} {ctx.project.code}",
                          f"{ctx.project.name}. {tr(lang, 'All amounts in {{currency}}', currency=report['currency'])}", header, rows,
                          [16, 44, 26, 26, 26, 26, 26, 26, 26, 26, 24],
                          [f"{label(lang, k)}: {tr(lang, v)}" for k, v in report["method"].items()], lang)
    return download(body, f"{ctx.project.code}-cost-report", format)


@router.get("/cash-flow", tags=["Cost"])
def cash_flow(ctx: ProjectCtx):
    """Money in and out by month: recorded payments, then what invoices, orders, contracts and the forecast imply."""
    ctx.require("cost.read")
    return reply(cashflow.project_cash_flow(ctx))


@router.get("/cash-flow/export", tags=["Cost"])
def export_cash_flow(ctx: ProjectCtx, format: Format = "xlsx", language: Language = None):
    ctx.require("cost.read")
    lang = reader(ctx, language)
    assert ctx.project
    flow = cashflow.project_cash_flow(ctx)
    cols = [*cashflow.COLUMNS, "net", "cumulative"]
    header = [label(lang, c) for c in ("month", *cols)]
    rows = [[f"{r['month']:%Y-%m}", *(r[c] for c in cols)] for r in flow["months"]]
    body = exports.render(format, f"{tr(lang, 'Cash flow')} {ctx.project.code}",
                          f"{ctx.project.name}. {tr(lang, 'All amounts in {{currency}}', currency=flow['currency'])}", header, rows,
                          [16] + [28] * len(cols), [tr(lang, x) for x in flow["assumptions"]], lang)
    return download(body, f"{ctx.project.code}-cash-flow", format)


@router.get("/contracts/{contract_id}/statement", tags=["Contract"])
def contract_statement(contract_id: uuid.UUID, ctx: ProjectCtx):
    ctx.require("contracts.read")
    ctx.require("cost.read")
    return reply(finance.contract_statement(ctx, fetch(ctx, REGISTRY["contracts"], contract_id)))


@router.get("/ledger", tags=["Cost"])
def ledger(ctx: ProjectCtx, budget_line_id: str | None = None, source_id: uuid.UUID | None = None,
           kind: str | None = None, page: Annotated[int, Query(ge=1)] = 1):
    """The entries behind any figure in the cost report."""
    ctx.require("cost.read")
    e = m.LedgerEntry
    query = select(e).where(e.project_id == ctx.project_id)
    if budget_line_id == "none":
        query = query.where(e.budget_line_id.is_(None))
    elif budget_line_id:
        try:
            query = query.where(e.budget_line_id == uuid.UUID(budget_line_id))
        except ValueError:
            raise Invalid("budget_line_id is not valid") from None
    if source_id:
        query = query.where(e.source_id == source_id)
    if kind:
        query = query.where(e.kind == kind)
    total = ctx.db.scalar(select(func.count()).select_from(query.subquery()))
    rows = ctx.db.scalars(query.order_by(e.occurred_on.desc(), e.created_at.desc(), e.id)
                          .offset((page - 1) * 50).limit(50)).all()
    return reply({"total": total, "page": page, "page_size": 50, "items": [
        {k: getattr(r, k) for k in ("id", "kind", "occurred_on", "amount", "currency", "exchange_rate", "rate_source",
                                    "project_amount", "source_type", "source_id", "reverses_id", "description",
                                    "budget_line_id", "created_at")} for r in rows]})


@router.get("/purchase_orders/{po_id}/match", tags=["Procurement"])
def match_order(po_id: uuid.UUID, ctx: ProjectCtx):
    ctx.require("procurement.read")
    return reply(finance.matching(ctx, fetch(ctx, REGISTRY["purchase_orders"], po_id)))


@router.get("/purchase_orders/{po_id}/receivable", tags=["Site"])
def receivable_lines(po_id: uuid.UUID, ctx: ProjectCtx):
    """What is still to be received, without prices, for people on site."""
    ctx.require("site.read")
    po = fetch(ctx, REGISTRY["purchase_orders"], po_id)
    return reply([{"id": x.id, "description": x.description, "unit": x.unit, "ordered": x.quantity,
                   "held": x.accepted_quantity - x.returned_quantity,
                   "open": x.quantity - x.accepted_quantity + x.returned_quantity}
                  for x in lines_of(ctx, REGISTRY["purchase_orders"], "lines", [po.id])])


@router.get("/open-orders", tags=["Site"])
def open_orders(ctx: ProjectCtx):
    """Issued orders by number and supplier only, so site staff can receive goods without seeing prices."""
    ctx.require("site.read")
    rows = ctx.db.execute(select(m.PurchaseOrder, m.Supplier.name).join(
        m.Supplier, m.Supplier.id == m.PurchaseOrder.supplier_id).where(
        m.PurchaseOrder.project_id == ctx.project_id, m.PurchaseOrder.status == "issued",
        m.PurchaseOrder.deleted_at.is_(None)).order_by(m.PurchaseOrder.number)).all()
    return reply([{"id": p.id, "label": f"{p.number} · {p.title} · {name}"} for p, name in rows])


@router.get("/rfqs/{rfq_id}/comparison", tags=["Procurement"])
def compare_bids(rfq_id: uuid.UUID, ctx: ProjectCtx):
    """Quotations side by side in project currency. Shows facts; it does not pick a winner."""
    ctx.require("procurement.read")
    assert ctx.project
    rfq = fetch(ctx, REGISTRY["rfqs"], rfq_id)
    lines = lines_of(ctx, REGISTRY["rfqs"], "lines", [rfq.id])
    quotes = list(ctx.db.scalars(select(m.Quotation).where(
        m.Quotation.rfq_id == rfq.id, m.Quotation.deleted_at.is_(None)).order_by(m.Quotation.number)))
    prices: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {
        (x.quotation_id, x.rfq_line_id): x.unit_price
        for x in lines_of(ctx, REGISTRY["quotations"], "lines", [q.id for q in quotes])}
    names = label_ids(ctx, "suppliers", {q.supplier_id for q in quotes})
    today = finance.today(ctx)
    bids: list[dict[str, Any]] = []
    for q in quotes:
        rate, source = finance.exchange_rate(ctx, q.currency, ctx.project.currency, q.quoted_on)
        cells = {str(x.id): round_money(prices[q.id, x.id] * rate * x.quantity, ctx.project.currency,
                                        ctx.org.rounding) if (q.id, x.id) in prices else None for x in lines}
        bids.append({"id": q.id, "number": q.number, "supplier": names.get(str(q.supplier_id)), "status": q.status,
                     "lead_time_days": q.lead_time_days, "currency": q.currency, "total_quoted": q.total,
                     "rate_source": source, "cells": cells, "total": sum((v for v in cells.values() if v), ZERO),
                     "complete": all(v is not None for v in cells.values()),
                     "expired": bool(q.valid_until and q.valid_until < today)})
    complete = sorted((b for b in bids if b["complete"]), key=lambda b: b["total"])
    return reply({"currency": ctx.project.currency, "lines": [
        {"id": x.id, "description": x.description, "unit": x.unit, "quantity": x.quantity} for x in lines],
        "bids": bids, "lowest_complete": complete[0]["id"] if complete else None})


# --- files ---------------------------------------------------------------------------------------------------


def serve(row: Any, inline: bool) -> StreamingResponse:
    show = inline and row.content_type in INLINE
    return StreamingResponse(get_storage().open(row.storage_key), media_type=row.content_type, headers={
        "Content-Disposition": f"{'inline' if show else 'attachment'}; filename*=UTF-8''{quote(row.file_name)}",
        "Content-Length": str(row.size_bytes), "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; object-src 'self'"})


def _file_prefix(ctx: Ctx) -> str:
    return f"{ctx.org.id}/{ctx.project_id}"


@router.post("/documents/{document_id}/revisions", status_code=201, tags=["Documents"])
def upload_revision(document_id: uuid.UUID, ctx: ProjectCtx, file: Annotated[UploadFile, File()],
                    label: Annotated[str, Form(min_length=1, max_length=20)],
                    change_note: Annotated[str | None, Form(max_length=5000)] = None):
    ctx.require("documents.write")
    doc = fetch(ctx, REGISTRY["documents"], document_id, lock=True)
    if ctx.db.scalar(select(m.DocumentRevision.id).where(
            m.DocumentRevision.document_id == doc.id, m.DocumentRevision.label == label.strip(),
            m.DocumentRevision.deleted_at.is_(None))):
        raise Conflict(f"{doc.number} already has a revision {label}", code="exists")
    stored = receive(file.file, file.filename or "", _file_prefix(ctx))
    with stored.temp:
        body, metadata = files.extract(stored)
    rev = m.DocumentRevision(
        id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id,
        document_id=doc.id, label=label.strip(), change_note=change_note, status="in_review",
        file_name=stored.file_name, content_type=stored.content_type, size_bytes=stored.size_bytes,
        sha256=stored.sha256, storage_key=stored.storage_key, extracted_text=body, file_metadata=metadata)
    ctx.db.add(rev)
    doc.updated_at = dt.datetime.now(dt.UTC)
    ctx.db.flush()
    record(ctx, "created", rev, {"document": [None, doc.number], "file": [None, stored.file_name]})
    notify(ctx, approvers(ctx, "documents"), "approval_requested", rev, document_id=str(doc.id), document=doc.number)
    ctx.db.commit()
    return reply({"id": rev.id, "searchable": bool(body), "metadata": metadata}, 201)


@router.get("/document_revisions/{revision_id}/file", tags=["Documents"])
def revision_file(revision_id: uuid.UUID, ctx: ProjectCtx, inline: bool = False):
    ctx.require("documents.read")
    return serve(fetch(ctx, REGISTRY["document_revisions"], revision_id), inline)


MAX_PACKAGE = 2 * 1024**3


@router.get("/handover/package", tags=["Handover"])
def handover_package(ctx: ProjectCtx, language: Language = None):
    """One ZIP for the client: handover items, assets, a document index, and every approved current document."""
    lang = reader(ctx, language)
    ctx.require("handover.read")
    ctx.require("documents.read")
    assert ctx.project

    def rows(model: Any, order: Any) -> list[Any]:
        return list(ctx.db.scalars(select(model).where(
            model.project_id == ctx.project_id, model.deleted_at.is_(None)).order_by(order)))

    docs = rows(m.Document, m.Document.number)
    numbers = {d.id: d.number for d in docs}
    revisions = {r.id: r for r in ctx.db.scalars(select(m.DocumentRevision).where(
        m.DocumentRevision.id.in_([d.current_revision_id for d in docs if d.current_revision_id])))}
    if sum(r.size_bytes for r in revisions.values()) > MAX_PACKAGE:
        raise Invalid("The approved documents are larger than 2 GB together. Download them separately.")
    index: list[list[Any]] = []
    files: list[tuple[str, m.DocumentRevision]] = []
    for n, d in enumerate(docs, 1):
        r = revisions.get(d.current_revision_id)
        path = None
        if r:
            clean = re.sub(r"[^\w .-]+", "_", f"{d.number} rev {r.label}").strip(" .")
            path = f"documents/{n:04} {clean}.{r.file_name.rsplit('.', 1)[-1].lower()}"
            files.append((path, r))
        index.append([d.number, d.title, label(lang, d.kind), d.discipline, r.label if r else None,
                      path or tr(lang, "No approved revision"), r.sha256 if r else None])
    note = [f"{ctx.project.code} {ctx.project.name}. {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC"]

    def sheet(name: str, columns: str, data: list[list[Any]]) -> bytes:
        return exports.to_xlsx(label(lang, name), [label(lang, c) for c in columns.split()], data, note, lang)
    sheets = {
        "1-handover-items.xlsx": sheet("handover_items", "title category status due_date document_id notes", [
            [i.title, label(lang, i.category) if i.category else None, label(lang, i.status), i.due_date,
             numbers.get(i.document_id), i.notes] for i in rows(m.HandoverItem, m.HandoverItem.title)]),
        "2-assets.xlsx": sheet(
            "assets", "tag name location manufacturer model serial_number installed_on warranty_until manual_id maintenance",
            [[a.tag, a.name, a.location, a.manufacturer, a.model, a.serial_number, a.installed_on, a.warranty_until,
              numbers.get(a.manual_id), a.maintenance] for a in rows(m.Asset, m.Asset.tag)]),
        "3-documents.xlsx": sheet("documents", "number title kind discipline revision file sha256", index)}
    out = tempfile.TemporaryFile()  # noqa: SIM115 - closed when the response has been sent
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in sheets.items():
            archive.writestr(name, content)
        for path, r in files:
            with archive.open(path, "w", force_zip64=True) as target:
                for chunk in get_storage().open(r.storage_key):
                    target.write(chunk)
    size = out.tell()
    out.seek(0)

    def stream() -> Iterator[bytes]:
        with out:
            while chunk := out.read(1024 * 1024):
                yield chunk

    record(ctx, "exported", ctx.project, {"handover_package": [None, f"{len(files)} documents"]})
    ctx.db.commit()
    return StreamingResponse(stream(), media_type="application/zip", headers={
        "Content-Length": str(size),
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{ctx.project.code}-handover.zip')}"})


def _attachable(ctx: Ctx, entity_type: str, entity_id: uuid.UUID, action: str) -> tuple[Resource, Any]:
    obj = resolve(ctx, entity_type, entity_id)
    res = REGISTRY[entity_type]
    if action != "read":
        ctx.require(f"{res.area}.{action}")
        if not _editable(res, getattr(obj, "status", None)):
            raise Conflict(f"This record is {obj.status}, so its attachments are locked", code="locked")
    return res, obj


@router.get("/attachments", tags=["Documents"])
def attachments(ctx: ProjectCtx, entity_type: str, entity_id: uuid.UUID):
    _attachable(ctx, entity_type, entity_id, "read")
    rows = ctx.db.scalars(select(m.Attachment).where(
        m.Attachment.project_id == ctx.project_id, m.Attachment.entity_type == entity_type,
        m.Attachment.entity_id == entity_id, m.Attachment.deleted_at.is_(None)).order_by(m.Attachment.created_at))
    return reply([{k: getattr(a, k) for k in ("id", "caption", "file_name", "content_type", "size_bytes",
                                              "created_at", "created_by_id")} for a in rows])


@router.post("/attachments", status_code=201, tags=["Documents"])
def attach(ctx: ProjectCtx, file: Annotated[UploadFile, File()], entity_type: Annotated[str, Form()],
           entity_id: Annotated[uuid.UUID, Form()], id: Annotated[uuid.UUID | None, Form()] = None,
           caption: Annotated[str | None, Form(max_length=300)] = None):
    """``id`` may be generated on the device; repeating an upload with the same id is harmless."""
    existing = ctx.db.scalar(select(m.Attachment).where(m.Attachment.id == id)) if id else None
    if existing:
        if existing.created_by_id == ctx.user.id and existing.entity_id == entity_id:
            return reply({"id": existing.id, "replayed": True})
        raise Conflict("That id is already in use", code="duplicate_id")
    _, obj = _attachable(ctx, entity_type, entity_id, "write")
    stored = receive(file.file, file.filename or "", _file_prefix(ctx))
    stored.temp.close()
    row = m.Attachment(
        id=id or uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id, created_by_id=ctx.user.id,
        entity_type=entity_type, entity_id=entity_id, caption=caption, file_name=stored.file_name,
        content_type=stored.content_type, size_bytes=stored.size_bytes, sha256=stored.sha256,
        storage_key=stored.storage_key)
    ctx.db.add(row)
    ctx.db.flush()
    record(ctx, "file_attached", obj, {"file": [None, stored.file_name], "sha256": [None, stored.sha256]})
    ctx.db.commit()
    return reply({"id": row.id, "replayed": False}, 201)


def _attachment(ctx: Ctx, attachment_id: uuid.UUID, action: str) -> tuple[m.Attachment, Any]:
    row = ctx.db.scalar(select(m.Attachment).where(
        m.Attachment.id == attachment_id, m.Attachment.project_id == ctx.project_id,
        m.Attachment.deleted_at.is_(None)))
    if row is None:
        raise NotFound("File")
    return row, _attachable(ctx, row.entity_type, row.entity_id, action)[1]


@router.get("/attachments/{attachment_id}/file", tags=["Documents"])
def attachment_file(attachment_id: uuid.UUID, ctx: ProjectCtx, inline: bool = False):
    return serve(_attachment(ctx, attachment_id, "read")[0], inline)


@router.delete("/attachments/{attachment_id}", status_code=204, tags=["Documents"])
def remove_attachment(attachment_id: uuid.UUID, ctx: ProjectCtx):
    row, obj = _attachment(ctx, attachment_id, "write")
    row.deleted_at = dt.datetime.now(dt.UTC)
    ctx.db.flush()
    record(ctx, "file_removed", obj, {"file": [row.file_name, None]})
    ctx.db.commit()


# --- intelligence --------------------------------------------------------------------------------------------


@router.get("/insights", tags=["Intelligence"])
def insights(ctx: ProjectCtx):
    ctx.require("project.read")
    return reply(intelligence.insights(ctx))


class Impact(BaseModel):
    model_config = _IN
    kind: Literal["activity_delay", "delivery_delay", "change_order", "document_revision", "supplier_change",
                  "material_change"]
    record_id: uuid.UUID
    days: int | None = Field(None, ge=-1000, le=1000)
    new_date: dt.date | None = None


@router.post("/impact", tags=["Intelligence"])
def impact(body: Impact, ctx: ProjectCtx):
    """What-if analysis. Nothing is saved."""
    return reply(intelligence.change_impact(ctx, body.kind, body.record_id, body.days, body.new_date))


@router.get("/graph/{entity_type}/{entity_id}", tags=["Intelligence"])
def neighbours(entity_type: str, entity_id: uuid.UUID, ctx: ProjectCtx):
    return reply(graph.neighbours(ctx, entity_type, entity_id))


class Link(BaseModel):
    model_config = _IN
    source_type: str
    source_id: uuid.UUID
    target_type: str
    target_id: uuid.UUID
    relation: Literal["evidence", "causes", "relates_to", "supersedes"] = "relates_to"
    note: str | None = Field(None, max_length=300)


@router.post("/links", status_code=201, tags=["Intelligence"])
def add_link(body: Link, ctx: ProjectCtx):
    link = graph.add_link(ctx, body.model_dump())
    ctx.db.commit()
    return reply({"id": link.id}, 201)


@router.delete("/links/{link_id}", status_code=204, tags=["Intelligence"])
def remove_link(link_id: uuid.UUID, ctx: ProjectCtx):
    link = ctx.db.scalar(select(m.RecordLink).where(m.RecordLink.id == link_id, m.RecordLink.deleted_at.is_(None),
                                                    m.RecordLink.project_id == ctx.project_id))
    if link is None:
        raise NotFound("Link")
    _attachable(ctx, link.source_type, link.source_id, "write")
    link.deleted_at = dt.datetime.now(dt.UTC)
    ctx.db.commit()


# --- AI ------------------------------------------------------------------------------------------------------


class AIRequest(BaseModel):
    model_config = _IN
    question: str | None = Field(None, max_length=1000)
    record_id: uuid.UUID | None = None
    language: str = Field("en", pattern="^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


@router.post("/ai/{feature}", tags=["AI"])
def run_ai(feature: str, body: AIRequest, ctx: ProjectCtx):
    out = ai.run(ctx, feature, body.model_dump(exclude={"language"}, exclude_none=True), body.language)
    ctx.db.commit()
    return reply(out)


@router.get("/ai", tags=["AI"])
def ai_status(ctx: ProjectCtx):
    """Usage and the caller's own recent requests (answers may quote records others cannot open)."""
    ctx.require("ai.use")
    rows = ctx.db.scalars(select(m.AIInteraction).where(
        m.AIInteraction.project_id == ctx.project_id, m.AIInteraction.user_id == ctx.user.id)
        .order_by(m.AIInteraction.created_at.desc()).limit(20))
    return reply({"usage": ai.usage(ctx), "features": list(ai.FEATURES), "history": [
        {"id": r.id, "feature": r.feature, "question": r.question, "output": r.output, "provider": r.provider,
         "model": r.model, "fell_back": r.fell_back, "generated_by_model": r.provider != "local",
         "sources": r.citations.get("sources", []), "created_at": r.created_at} for r in rows]})


# --- offline synchronisation ---------------------------------------------------------------------------------


class SyncBatch(BaseModel):
    model_config = _IN
    operations: list[sync.Operation] = Field(min_length=1, max_length=100)


@router.post("/sync", tags=["Offline"])
def synchronise(body: SyncBatch, ctx: ProjectCtx):
    """Apply queued operations in order. Each has its own transaction and its own outcome."""
    return reply({"results": [sync.apply(ctx, op) for op in body.operations]})


org_router = APIRouter()


@org_router.get("/orgs/{org_id}/calculation-variables", tags=["Estimating"])
def formula_variables(ctx: OrgCtx, formula: Annotated[str, Query(max_length=500)]):
    from ..core import expr
    ctx.require("estimating.read")
    return expr.variables(formula)
