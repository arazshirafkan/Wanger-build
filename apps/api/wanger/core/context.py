"""Request context: who is acting, in which organization and project, with which permissions."""

import uuid
from dataclasses import dataclass, field, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Membership, Organization, Project, ProjectMembership, RolePermission, User
from .errors import Forbidden, NotFound


@dataclass
class Ctx:
    db: Session
    user: User
    org: Organization
    permissions: frozenset[str]
    project: Project | None = None
    request_id: str | None = None
    read_only: bool = False
    cache: dict = field(default_factory=dict)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise Forbidden("You do not have permission to do this", details={"permission": permission})

    @property
    def project_id(self) -> uuid.UUID:
        if self.project is None:
            raise NotFound("Project")
        return self.project.id


def role_permissions(db: Session, role_id: uuid.UUID) -> frozenset[str]:
    return frozenset(db.scalars(select(RolePermission.permission).where(RolePermission.role_id == role_id)))


def org_context(db: Session, user: User, org_id: uuid.UUID, **kw) -> Ctx:
    row = db.execute(
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.organization_id == org_id, Membership.user_id == user.id,
               Membership.is_active, Membership.deleted_at.is_(None))
    ).first()
    if row is None:
        # Same answer for "does not exist" and "not yours", so ids cannot be probed.
        raise NotFound("Organization")
    membership, org = row
    if org.require_mfa and not user.totp_enabled_at:
        raise Forbidden("This organization requires two-step verification. Turn it on in your account settings.",
                        code="mfa_required")
    return Ctx(db=db, user=user, org=org, permissions=role_permissions(db, membership.role_id), **kw)


def project_context(ctx: Ctx, project_id: uuid.UUID) -> Ctx:
    project = ctx.db.scalar(
        select(Project).where(
            Project.id == project_id, Project.organization_id == ctx.org.id, Project.deleted_at.is_(None)
        )
    )
    if project is None:
        raise NotFound("Project")
    if ctx.can("project.access_all"):
        return replace(ctx, project=project)
    member = ctx.db.scalar(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == ctx.user.id,
            ProjectMembership.deleted_at.is_(None),
        )
    )
    if member is None:
        raise NotFound("Project")
    permissions = ctx.permissions
    if member.role_id:
        # A project role replaces project permissions; organization administration is never granted this way.
        permissions = frozenset(p for p in role_permissions(ctx.db, member.role_id) if not p.startswith("org.") or p == "org.read")
    return replace(ctx, project=project, permissions=permissions)


def visible_project_ids(ctx: Ctx):
    """Subquery of project ids the user may open."""
    query = select(Project.id).where(Project.organization_id == ctx.org.id, Project.deleted_at.is_(None))
    if not ctx.can("project.access_all"):
        query = query.where(
            Project.id.in_(
                select(ProjectMembership.project_id).where(
                    ProjectMembership.user_id == ctx.user.id, ProjectMembership.deleted_at.is_(None)
                )
            )
        )
    return query
