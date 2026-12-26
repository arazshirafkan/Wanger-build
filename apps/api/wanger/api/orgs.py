import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any
from zoneinfo import available_timezones

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select, update

from .. import models as m
from ..core.config import get_settings
from ..core.context import Ctx, project_context, role_permissions, visible_project_ids
from ..core.db import set_tenant
from ..core.entitlements import PLANS, limit, require_capacity
from ..core.errors import Conflict, Forbidden, Invalid, NotFound
from ..core.money import CURRENCIES, exponent
from ..core.permissions import ALL, AREAS, BUILTIN_ROLES
from ..core.resource import REGISTRY, describe, label_ids, record
from ..core.security import encrypt, new_token
from ..core.units import UNITS, convert
from ..services import finance, intelligence
from ..services.messages import compose
from ..services.outbound import check_target, queue_email
from .deps import Db, OrgCtx, SessionUser, reply

router = APIRouter()
_IN = ConfigDict(extra="forbid", str_strip_whitespace=True)
Day = Annotated[int, Field(ge=0, le=6)]


class OrgProfile(BaseModel):
    """Regional profile. Nothing is assumed: unset values stay unset until someone chooses them."""

    model_config = _IN
    name: str | None = Field(None, min_length=1, max_length=160)
    country: str | None = Field(None, pattern="^[A-Z]{2}$")
    region: str | None = Field(None, max_length=120)
    language: str | None = Field(None, max_length=12)
    timezone: str | None = None
    currency: str | None = None
    secondary_currencies: list[str] | None = Field(None, max_length=20)
    measurement_system: str | None = Field(None, pattern="^(metric|imperial)$")
    calendar: str | None = Field(None, pattern="^(gregory|persian|islamic-umalqura|buddhist)$")
    date_format: str | None = Field(None, pattern="^(short|medium|long|iso)$")
    number_locale: str | None = Field(None, max_length=20)
    quantity_decimals: int | None = Field(None, ge=0, le=6)
    rounding: str | None = Field(None, pattern="^(half_up|half_even)$")
    weekend_days: list[Day] | None = Field(None, max_length=6)
    hours_per_day: Decimal | None = Field(None, ge=1, le=24, decimal_places=2)
    engineering_standards: str | None = Field(None, max_length=20000)
    separation_of_duties: bool | None = None
    require_mfa: bool | None = None
    external_ai: bool | None = None
    data_retention_days: int | None = Field(None, ge=30, le=36500)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        if v is not None and v not in available_timezones():
            raise ValueError("is not a known time zone")
        return v

    @field_validator("currency", "secondary_currencies")
    @classmethod
    def _cur(cls, v: Any) -> Any:
        for c in [v] if isinstance(v, str) else v or []:
            if c not in CURRENCIES:
                raise ValueError("must be ISO 4217 currency codes")
        return v

    @field_validator("weekend_days")
    @classmethod
    def _week(cls, v: list[int] | None) -> list[int] | None:
        return sorted(set(v)) if v is not None else None


class OrgCreate(OrgProfile):
    name: str = Field(min_length=1, max_length=160)


class OrgUpdate(OrgProfile):
    version: int


class Invite(BaseModel):
    model_config = _IN
    email: EmailStr
    role_id: uuid.UUID


class MemberUpdate(BaseModel):
    model_config = _IN
    role_id: uuid.UUID | None = None
    job_title: str | None = Field(None, max_length=120)
    is_active: bool | None = None


class RoleIn(BaseModel):
    model_config = _IN
    name: str = Field(min_length=1, max_length=80)
    permissions: list[str]


class TokenIn(BaseModel):
    model_config = _IN
    name: str = Field(min_length=1, max_length=120)
    read_only: bool = True
    expires_in_days: int | None = Field(90, ge=1, le=3650)


class WebhookIn(BaseModel):
    model_config = _IN
    url: str = Field(max_length=500)
    description: str | None = Field(None, max_length=200)
    events: list[Annotated[str, Field(max_length=60)]] = Field(min_length=1, max_length=40)


def audit_row(ctx: Ctx, action: str, obj: Any, label: str | None, changes: dict[str, Any] | None = None) -> None:
    """Administration is recorded like any other change, but is not announced to webhooks."""
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, actor_id=ctx.user.id, action=action, label=label,
                          entity_type=obj.__tablename__, entity_id=obj.id, changes=changes or {},
                          request_id=ctx.request_id))


def org_out(ctx: Ctx) -> dict[str, Any]:
    o = ctx.org
    fields = ["id", "version", "plan", *OrgProfile.model_fields]
    return {f: getattr(o, f) for f in fields} | {
        "permissions": sorted(ctx.permissions),
        "limits": {k: limit(o.plan, k) for k in ("projects", "members")}}


@router.post("/orgs", status_code=201, tags=["Organization"])
def create_org(body: OrgCreate, user: SessionUser, db: Db):
    org = m.Organization(id=uuid.uuid4(), plan=get_settings().default_plan
                         if get_settings().default_plan in PLANS else "open",
                         **body.model_dump(exclude_none=True))
    set_tenant(db, org.id)
    db.add(org)
    db.flush()
    owner = None
    for key, (name, permissions) in BUILTIN_ROLES.items():
        role = m.Role(id=uuid.uuid4(), organization_id=org.id, key=key, name=name, builtin=True)
        db.add(role)
        db.flush()
        db.add_all(m.RolePermission(organization_id=org.id, role_id=role.id, permission=p)
                   for p in sorted(permissions))
        owner = owner or role
    assert owner
    db.add(m.Membership(organization_id=org.id, user_id=user.id, role_id=owner.id, created_by_id=user.id))
    db.flush()
    db.refresh(org)
    ctx = Ctx(db=db, user=user, org=org, permissions=ALL)
    db.add(m.AuditLog(organization_id=org.id, actor_id=user.id, action="created", entity_type="organizations",
                      entity_id=org.id, label=org.name, changes={}))
    db.commit()
    return reply(org_out(ctx), 201)


@router.get("/orgs/{org_id}", tags=["Organization"])
def get_org_profile(ctx: OrgCtx):
    return reply(org_out(ctx))


@router.patch("/orgs/{org_id}", tags=["Organization"])
def update_org(body: OrgUpdate, ctx: OrgCtx):
    ctx.require("org.settings")
    if body.version != ctx.org.version:
        raise Conflict("These settings were changed by someone else. Reload and try again.", code="version_conflict")
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    if data.get("require_mfa") and not ctx.user.totp_enabled_at:
        raise Invalid("Turn on two-step verification for your own account first", details={"field": "require_mfa"})
    nullable = {"country", "region", "currency", "number_locale", "engineering_standards", "data_retention_days"}
    changes = {}
    for name, value in data.items():
        if value is None and name not in nullable:
            raise Invalid(f"{name} cannot be empty")
        old = getattr(ctx.org, name)
        if old != value:
            changes[name] = [str(old), str(value)]
            setattr(ctx.org, name, value)
    ctx.db.flush()
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, actor_id=ctx.user.id, action="updated", label=ctx.org.name,
                          entity_type="organizations", entity_id=ctx.org.id, changes=changes))
    ctx.db.commit()
    return reply(org_out(ctx))


@router.get("/orgs/{org_id}/meta", tags=["Organization"])
def meta(ctx: OrgCtx):
    """Field rules, workflow and reference data that clients use to build forms."""
    return reply({
        "resources": {n: describe(r) for n, r in REGISTRY.items()}, "permission_areas": AREAS,
        "currencies": [{"code": c, "decimals": exponent(c)} for c in sorted(CURRENCIES)],
        "units": [{"code": u.code, "name": u.name, "dimension": u.dimension, "system": u.system}
                  for u in UNITS.values()]})


@router.get("/reference/timezones", tags=["Organization"])
def timezones():
    return sorted(z for z in available_timezones() if "/" in z or z == "UTC")


@router.get("/reference/convert", tags=["Organization"])
def convert_unit(value: Decimal, source: str, target: str):
    result, method = convert(value, source, target)
    return reply({"value": value, "source": source, "result": result, "target": target, "method": method})


# --- members, invitations, roles -----------------------------------------------------------------------------


def _owner_role(ctx: Ctx) -> uuid.UUID:
    role = ctx.db.scalar(select(m.Role.id).where(m.Role.organization_id == ctx.org.id, m.Role.key == "owner"))
    assert role
    return role


def _is_owner(ctx: Ctx) -> bool:
    return ctx.db.scalar(select(m.Membership.id).where(
        m.Membership.organization_id == ctx.org.id, m.Membership.user_id == ctx.user.id, m.Membership.is_active,
        m.Membership.role_id == _owner_role(ctx))) is not None


def _grantable(ctx: Ctx, role_id: uuid.UUID) -> m.Role:
    """Nobody can hand out more than they hold, and only owners can make owners."""
    role = ctx.db.scalar(select(m.Role).where(m.Role.id == role_id, m.Role.organization_id == ctx.org.id,
                                              m.Role.deleted_at.is_(None)))
    if role is None:
        raise Invalid("Choose a role from this organization", details={"field": "role_id"})
    if role.key == "owner" and not _is_owner(ctx):
        raise Forbidden("Only an owner can assign the owner role")
    if not role_permissions(ctx.db, role.id) <= ctx.permissions:
        raise Forbidden("You cannot assign a role with more permissions than your own")
    return role


@router.get("/orgs/{org_id}/members", tags=["Members"])
def members(ctx: OrgCtx):
    rows = ctx.db.execute(
        select(m.Membership, m.User, m.Role).join(m.User, m.User.id == m.Membership.user_id)
        .join(m.Role, m.Role.id == m.Membership.role_id)
        .where(m.Membership.organization_id == ctx.org.id, m.Membership.deleted_at.is_(None))
        .order_by(m.User.name)).all()
    return reply([{"id": x.id, "user_id": u.id, "name": u.name, "email": u.email, "role_id": r.id, "role": r.name,
                   "role_key": r.key, "job_title": x.job_title, "is_active": x.is_active,
                   "mfa_enabled": u.totp_enabled_at is not None if ctx.can("org.members") else None}
                  for x, u, r in rows])


@router.patch("/orgs/{org_id}/members/{member_id}", tags=["Members"])
def update_member(member_id: uuid.UUID, body: MemberUpdate, ctx: OrgCtx):
    ctx.require("org.members")
    owner_role = _owner_role(ctx)
    # Lock all owner rows so two simultaneous changes cannot remove the last owner.
    owners = {x.id for x in ctx.db.scalars(select(m.Membership).where(
        m.Membership.organization_id == ctx.org.id, m.Membership.role_id == owner_role, m.Membership.is_active,
        m.Membership.deleted_at.is_(None)).with_for_update(key_share=True))}
    member = ctx.db.scalar(select(m.Membership).where(
        m.Membership.id == member_id, m.Membership.organization_id == ctx.org.id, m.Membership.deleted_at.is_(None)))
    if member is None:
        raise NotFound("Member")
    data = body.model_dump(exclude_unset=True)
    if member.role_id == owner_role and not _is_owner(ctx):
        raise Forbidden("Only an owner can change another owner")
    if not role_permissions(ctx.db, member.role_id) <= ctx.permissions:
        raise Forbidden("You cannot change someone with more permissions than your own")
    if data.get("role_id"):
        _grantable(ctx, data["role_id"])
    losing = data.get("is_active") is False or (data.get("role_id") and data["role_id"] != owner_role)
    if member.id in owners and losing and len(owners) == 1:
        raise Conflict("The organization needs at least one owner", code="last_owner")
    changes = {}
    for name, value in data.items():
        if value is None and name != "job_title":
            continue
        changes[name] = [str(getattr(member, name)), str(value)]
        setattr(member, name, value)
    if data.get("is_active") is False:  # otherwise the tokens would work again if the person is reactivated
        ended = ctx.db.scalars(update(m.ApiToken).where(
            m.ApiToken.organization_id == ctx.org.id, m.ApiToken.user_id == member.user_id,
            m.ApiToken.revoked_at.is_(None)).values(revoked_at=dt.datetime.now(dt.UTC)).returning(m.ApiToken.id)).all()
        changes["api_tokens_revoked"] = ["0", str(len(ended))]
    ctx.db.flush()
    person = ctx.db.get(m.User, member.user_id)
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, actor_id=ctx.user.id, action="updated",
                          entity_type="memberships", entity_id=member.id, label=person and person.name,
                          changes=changes))
    ctx.db.commit()
    return reply({"ok": True})


@router.get("/orgs/{org_id}/invitations", tags=["Members"])
def invitations(ctx: OrgCtx):
    ctx.require("org.members")
    rows = ctx.db.execute(select(m.Invitation, m.Role.name).join(m.Role, m.Role.id == m.Invitation.role_id).where(
        m.Invitation.organization_id == ctx.org.id, m.Invitation.accepted_at.is_(None),
        m.Invitation.revoked_at.is_(None), m.Invitation.expires_at > dt.datetime.now(dt.UTC))
        .order_by(m.Invitation.created_at.desc())).all()
    return reply([{"id": i.id, "email": i.email, "role": r, "expires_at": i.expires_at} for i, r in rows])


@router.post("/orgs/{org_id}/invitations", status_code=201, tags=["Members"])
def invite(body: Invite, ctx: OrgCtx):
    ctx.require("org.members")
    role, email, now = _grantable(ctx, body.role_id), body.email.lower(), dt.datetime.now(dt.UTC)
    active = select(func.count()).select_from(m.Membership).where(
        m.Membership.organization_id == ctx.org.id, m.Membership.is_active, m.Membership.deleted_at.is_(None))
    require_capacity(ctx.org.plan, "members", ctx.db.scalar(active) or 0)
    if ctx.db.scalar(active.join(m.User, m.User.id == m.Membership.user_id).where(m.User.email == email)):
        raise Conflict("That person is already a member", code="exists")
    ctx.db.execute(update(m.Invitation).where(
        m.Invitation.organization_id == ctx.org.id, m.Invitation.email == email,
        m.Invitation.accepted_at.is_(None), m.Invitation.revoked_at.is_(None)).values(revoked_at=now))
    token, hashed = new_token()
    row = m.Invitation(id=uuid.uuid4(), organization_id=ctx.org.id, created_by_id=ctx.user.id, email=email,
                       role_id=role.id, token_hash=hashed, expires_at=now + dt.timedelta(days=7))
    ctx.db.add(row)
    link = f"{get_settings().public_url}/invitation#{token}"
    known = ctx.db.scalar(select(m.User.locale).where(m.User.email == email))
    queue_email(ctx.db, email, *compose("invitation", known or ctx.org.language, actor=ctx.user.name,
                                        organization=ctx.org.name, role=role.name, link=link))
    ctx.db.flush()
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, actor_id=ctx.user.id, action="invited",
                          entity_type="invitations", entity_id=row.id, label=email, changes={"role": [None, role.name]}))
    ctx.db.commit()
    # The link is returned once so it can be shared directly when e-mail is not configured.
    return reply({"id": row.id, "email": email, "link": link, "email_configured": bool(get_settings().smtp_host)}, 201)


@router.delete("/orgs/{org_id}/invitations/{invitation_id}", status_code=204, tags=["Members"])
def revoke_invitation(invitation_id: uuid.UUID, ctx: OrgCtx):
    ctx.require("org.members")
    row = ctx.db.scalar(select(m.Invitation).where(m.Invitation.id == invitation_id,
                                                   m.Invitation.organization_id == ctx.org.id))
    if row is None:
        raise NotFound("Invitation")
    row.revoked_at = dt.datetime.now(dt.UTC)
    audit_row(ctx, "revoked", row, row.email)
    ctx.db.commit()


@router.get("/orgs/{org_id}/roles", tags=["Members"])
def roles(ctx: OrgCtx):
    permissions: dict[uuid.UUID, list[str]] = {}
    for role_id, p in ctx.db.execute(select(m.RolePermission.role_id, m.RolePermission.permission).where(
            m.RolePermission.organization_id == ctx.org.id).order_by(m.RolePermission.permission)):
        permissions.setdefault(role_id, []).append(p)
    order = list(BUILTIN_ROLES)
    rows = ctx.db.scalars(select(m.Role).where(m.Role.organization_id == ctx.org.id, m.Role.deleted_at.is_(None)))
    return reply([{"id": r.id, "key": r.key, "name": r.name, "builtin": r.builtin,
                   "permissions": permissions.get(r.id, [])} for r in sorted(
        rows, key=lambda r: (order.index(r.key) if r.key in order else 99, r.name))])


def _set_permissions(ctx: Ctx, role: m.Role, wanted: list[str]) -> None:
    chosen = set(wanted)
    if chosen - ALL:
        raise Invalid(f"Unknown permissions: {', '.join(sorted(chosen - ALL))}")
    # Acting on an area without being able to see it would only produce confusing errors.
    chosen |= {f"{p.split('.')[0]}.read" for p in chosen if f"{p.split('.')[0]}.read" in ALL}
    if not chosen <= ctx.permissions:
        raise Forbidden("You cannot grant permissions you do not have")
    ctx.db.execute(m.RolePermission.__table__.delete().where(m.RolePermission.role_id == role.id))  # type: ignore[attr-defined]
    ctx.db.add_all(m.RolePermission(organization_id=ctx.org.id, role_id=role.id, permission=p) for p in chosen)


@router.post("/orgs/{org_id}/roles", status_code=201, tags=["Members"])
def create_role(body: RoleIn, ctx: OrgCtx):
    ctx.require("org.members")
    role = m.Role(id=uuid.uuid4(), organization_id=ctx.org.id, key=f"custom_{uuid.uuid4().hex[:8]}", name=body.name,
                  builtin=False, created_by_id=ctx.user.id)
    ctx.db.add(role)
    ctx.db.flush()
    _set_permissions(ctx, role, body.permissions)
    audit_row(ctx, "created", role, role.name, {"permissions": [None, ", ".join(sorted(body.permissions))]})
    ctx.db.commit()
    return reply({"id": role.id}, 201)


@router.put("/orgs/{org_id}/roles/{role_id}", tags=["Members"])
def update_role(role_id: uuid.UUID, body: RoleIn, ctx: OrgCtx):
    ctx.require("org.members")
    role = ctx.db.scalar(select(m.Role).where(m.Role.id == role_id, m.Role.organization_id == ctx.org.id,
                                              m.Role.deleted_at.is_(None)))
    if role is None:
        raise NotFound("Role")
    if role.builtin:
        raise Conflict("Built-in roles cannot be changed. Create a custom role instead.", code="locked")
    if not role_permissions(ctx.db, role.id) <= ctx.permissions:
        raise Forbidden("You cannot change a role with more permissions than your own")
    before = ", ".join(sorted(role_permissions(ctx.db, role.id)))
    role.name = body.name
    _set_permissions(ctx, role, body.permissions)
    audit_row(ctx, "updated", role, role.name, {"permissions": [before, ", ".join(sorted(body.permissions))]})
    ctx.db.commit()
    return reply({"id": role.id})


# --- portfolio, my work, notifications, audit ----------------------------------------------------------------


@router.get("/orgs/{org_id}/portfolio", tags=["Intelligence"])
def portfolio(ctx: OrgCtx, page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=50)] = 25,
              status: str | None = None):
    ctx.require("project.read")
    query = select(m.Project).where(m.Project.id.in_(visible_project_ids(ctx)), m.Project.is_template.is_(False))
    query = query.where(m.Project.status == status) if status else query.where(m.Project.status != "archived")
    total = ctx.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    projects = ctx.db.scalars(query.order_by(m.Project.name).offset((page - 1) * page_size).limit(page_size)).all()
    return reply({"items": [intelligence.portfolio_row(project_context(ctx, p.id)) for p in projects],
                  "total": total, "page": page, "page_size": page_size})


ASSIGNED = {"tasks": ("assignee_id", ("todo", "in_progress", "blocked")), "rfis": ("assignee_id", ("open",)),
            "submittals": ("reviewer_id", ("submitted",)), "defects": ("assignee_id", ("open",)),
            "corrective_actions": ("assignee_id", ("open",)), "inspections": ("inspector_id", ("planned",)),
            "handover_items": ("responsible_id", ("pending", "rejected")),
            "site_observations": ("assignee_id", ("open",))}


@router.get("/orgs/{org_id}/my-work", tags=["Intelligence"])
def my_work(ctx: OrgCtx):
    """Open records assigned to me in projects I can open, soonest due date first."""
    out, visible = [], visible_project_ids(ctx)
    for name, (column, states) in ASSIGNED.items():
        res = REGISTRY[name]
        model = res.model
        due = next((c for c in ("due_date", "planned_on") if c in res.columns), None)
        for obj in ctx.db.scalars(select(model).where(
                getattr(model, column) == ctx.user.id, model.status.in_(states), model.deleted_at.is_(None),
                model.project_id.in_(visible)).limit(50)):
            out.append({"type": name, "id": obj.id, "project_id": obj.project_id, "status": obj.status,
                        "label": " · ".join(filter(None, [getattr(obj, "number", None), getattr(obj, res.title)])),
                        "due": getattr(obj, due) if due else None})
    names = label_ids(ctx, "projects", {r["project_id"] for r in out})
    for r in out:
        r["project"] = names.get(str(r["project_id"]))
    return reply(sorted(out, key=lambda r: (r["due"] is None, r["due"] or dt.date.max))[:100])


@router.get("/orgs/{org_id}/supplier-performance", tags=["Procurement"])
def supplier_performance(ctx: OrgCtx, supplier_id: uuid.UUID | None = None):
    return reply(intelligence.supplier_performance(ctx, supplier_id))


@router.get("/orgs/{org_id}/exchange", tags=["Cost"])
def exchange(ctx: OrgCtx, amount: Decimal, source: str, target: str, on: dt.date | None = None):
    """Convert with the recorded rate in force on a date, naming the rate and its source."""
    rate, origin = finance.exchange_rate(ctx, source, target, on or finance.today(ctx))
    return reply({"amount": amount, "rate": rate, "result": finance.rnd(ctx, amount * rate, target),
                  "currency": target, "rate_source": origin})


@router.get("/orgs/{org_id}/notifications", tags=["Notifications"])
def notifications(ctx: OrgCtx, unread: bool = False, page: Annotated[int, Query(ge=1)] = 1):
    mine = (m.Notification.organization_id == ctx.org.id) & (m.Notification.user_id == ctx.user.id)
    query = select(m.Notification).where(mine)
    if unread:
        query = query.where(m.Notification.read_at.is_(None))
    rows = ctx.db.scalars(query.order_by(m.Notification.created_at.desc()).offset((page - 1) * 30).limit(30)).all()
    count = ctx.db.scalar(select(func.count()).select_from(m.Notification).where(
        mine, m.Notification.read_at.is_(None)))
    return reply({"unread": count, "items": [
        {k: getattr(n, k) for k in ("id", "kind", "project_id", "entity_type", "entity_id", "data", "read_at",
                                    "created_at")} for n in rows]})


@router.post("/orgs/{org_id}/notifications/read", status_code=204, tags=["Notifications"])
def read_notifications(ctx: OrgCtx, notification_id: uuid.UUID | None = None):
    stmt = update(m.Notification).where(
        m.Notification.organization_id == ctx.org.id, m.Notification.user_id == ctx.user.id,
        m.Notification.read_at.is_(None))
    if notification_id:
        stmt = stmt.where(m.Notification.id == notification_id)
    ctx.db.execute(stmt.values(read_at=dt.datetime.now(dt.UTC)))
    ctx.db.commit()


def history_rows(ctx: Ctx, query: Any, page: int, size: int = 50) -> dict[str, Any]:
    rows = ctx.db.execute(query.add_columns(m.User.name).outerjoin(m.User, m.User.id == m.AuditLog.actor_id)
                          .order_by(m.AuditLog.created_at.desc(), m.AuditLog.id)
                          .offset((page - 1) * size).limit(size + 1)).all()
    return {"page": page, "has_more": len(rows) > size, "items": [
        {k: getattr(a, k) for k in ("id", "created_at", "action", "entity_type", "entity_id", "label", "changes",
                                    "project_id")} | {"actor": name} for a, name in rows[:size]]}


@router.get("/orgs/{org_id}/audit", tags=["Audit"])
def audit(ctx: OrgCtx, page: Annotated[int, Query(ge=1)] = 1, entity_type: str | None = None,
          actor_id: uuid.UUID | None = None, q: str | None = None):
    ctx.require("org.audit")
    query = select(m.AuditLog).where(m.AuditLog.organization_id == ctx.org.id)
    if entity_type:
        query = query.where(m.AuditLog.entity_type == entity_type)
    if actor_id:
        query = query.where(m.AuditLog.actor_id == actor_id)
    if q:
        query = query.where(or_(m.AuditLog.label.icontains(q, autoescape=True), m.AuditLog.action == q))
    return reply(history_rows(ctx, query, page))


# --- integrations --------------------------------------------------------------------------------------------


@router.get("/orgs/{org_id}/api-tokens", tags=["Integrations"])
def api_tokens(ctx: OrgCtx, user: SessionUser):
    ctx.require("org.integrations")
    rows = ctx.db.scalars(select(m.ApiToken).where(
        m.ApiToken.organization_id == ctx.org.id, m.ApiToken.revoked_at.is_(None))
        .order_by(m.ApiToken.created_at.desc()))
    return reply([{k: getattr(t, k) for k in ("id", "name", "prefix", "read_only", "expires_at", "last_used_at",
                                              "created_at")} for t in rows])


@router.post("/orgs/{org_id}/api-tokens", status_code=201, tags=["Integrations"])
def create_api_token(body: TokenIn, ctx: OrgCtx, user: SessionUser):
    ctx.require("org.integrations")
    token, hashed = new_token("wb_")
    row = m.ApiToken(
        id=uuid.uuid4(), organization_id=ctx.org.id, created_by_id=user.id, user_id=user.id, name=body.name,
        prefix=token[:9], token_hash=hashed, read_only=body.read_only,
        expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=body.expires_in_days)
        if body.expires_in_days else None)
    ctx.db.add(row)
    ctx.db.flush()
    ctx.db.add(m.AuditLog(organization_id=ctx.org.id, actor_id=user.id, action="created", entity_type="api_tokens",
                          entity_id=row.id, label=row.name, changes={}))
    ctx.db.commit()
    return reply({"id": row.id, "token": token}, 201)


@router.delete("/orgs/{org_id}/api-tokens/{token_id}", status_code=204, tags=["Integrations"])
def revoke_api_token(token_id: uuid.UUID, ctx: OrgCtx, user: SessionUser):
    ctx.require("org.integrations")
    row = ctx.db.scalar(select(m.ApiToken).where(m.ApiToken.id == token_id,
                                                 m.ApiToken.organization_id == ctx.org.id))
    if row is None:
        raise NotFound("API token")
    row.revoked_at = dt.datetime.now(dt.UTC)
    audit_row(ctx, "revoked", row, row.name)
    ctx.db.commit()


@router.get("/orgs/{org_id}/webhooks", tags=["Integrations"])
def webhooks(ctx: OrgCtx):
    ctx.require("org.integrations")
    out = []
    for h in ctx.db.scalars(select(m.Webhook).where(m.Webhook.organization_id == ctx.org.id,
                                                    m.Webhook.deleted_at.is_(None))):
        last = ctx.db.scalars(select(m.WebhookDelivery).where(m.WebhookDelivery.webhook_id == h.id)
                              .order_by(m.WebhookDelivery.created_at.desc()).limit(10)).all()
        out.append({"id": h.id, "url": h.url, "description": h.description, "events": h.events,
                    "is_active": h.is_active, "deliveries": [
                        {k: getattr(d, k) for k in ("id", "event", "status", "attempts", "response_status",
                                                    "last_error", "created_at")} for d in last]})
    return reply(out)


@router.post("/orgs/{org_id}/webhooks", status_code=201, tags=["Integrations"])
def create_webhook(body: WebhookIn, ctx: OrgCtx, user: SessionUser):
    ctx.require("org.integrations")
    check_target(body.url)
    for event in body.events:
        if event != "*" and event.split(".")[0] not in REGISTRY:
            raise Invalid(f"Unknown event {event!r}")
    secret, _ = new_token("whsec_")
    hook = m.Webhook(id=uuid.uuid4(), organization_id=ctx.org.id, created_by_id=user.id, url=body.url,
                     description=body.description, events=body.events, secret_encrypted=encrypt(secret), is_active=True)
    ctx.db.add(hook)
    ctx.db.flush()
    record(ctx, "created", hook)
    ctx.db.commit()
    return reply({"id": hook.id, "secret": secret}, 201)


@router.delete("/orgs/{org_id}/webhooks/{webhook_id}", status_code=204, tags=["Integrations"])
def delete_webhook(webhook_id: uuid.UUID, ctx: OrgCtx, user: SessionUser):
    ctx.require("org.integrations")
    hook = ctx.db.scalar(select(m.Webhook).where(m.Webhook.id == webhook_id, m.Webhook.deleted_at.is_(None)))
    if hook is None:
        raise NotFound("Webhook")
    hook.deleted_at = dt.datetime.now(dt.UTC)
    audit_row(ctx, "deleted", hook, hook.url[:300])
    ctx.db.commit()


@router.get("/orgs/{org_id}/integrations", tags=["Integrations"])
def integration_status(ctx: OrgCtx, request: Request):
    """What is configured on this installation, stated factually."""
    s = get_settings()
    return reply({"email": bool(s.smtp_host), "storage": s.storage_backend, "antivirus": bool(s.antivirus_host), "ai_provider": s.ai_provider,
                  "openapi": str(request.app.url_path_for("openapi"))})
