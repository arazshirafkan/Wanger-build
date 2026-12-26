import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped

from ..core.fields import (
    Base,
    Line,
    OrgRecord,
    ProjectRecord,
    choice,
    currency,
    date,
    flag,
    integer,
    long,
    num,
    pct,
    qty,
    ref,
    s,
    status,
    tags,
    ts,
    unit,
)


class Project(Base, OrgRecord):
    __tablename__ = "projects"
    __table_args__ = (
        Index("uq_projects_code", "organization_id", "code", unique=True, postgresql_where=text("deleted_at is null")),
    )
    code: Mapped[str] = s(40, req=True)
    name: Mapped[str] = s(200, req=True)
    description: Mapped[str | None] = long()
    # Free text: the product suggests common types but never restricts them.
    project_type: Mapped[str | None] = s(80)
    status: Mapped[str] = status("planning active on_hold completed archived")
    priority: Mapped[str] = choice("low normal high critical", "normal")
    client_name: Mapped[str | None] = s(200)
    location: Mapped[str | None] = s(300)
    latitude: Mapped[Decimal | None] = num(9, 6, lo=-90, hi=90)
    longitude: Mapped[Decimal | None] = num(9, 6, lo=-180, hi=180)
    timezone: Mapped[str | None] = s(64)
    currency: Mapped[str] = currency(req=True)
    start_date: Mapped[dt.date] = date(req=True)
    target_finish: Mapped[dt.date | None] = date()
    data_date: Mapped[dt.date | None] = date()
    is_template: Mapped[bool] = flag(False)
    tags: Mapped[list[str]] = tags()


class ProjectMembership(Base, ProjectRecord):
    __tablename__ = "project_memberships"
    __table_args__ = (
        Index("uq_project_memberships_user", "project_id", "user_id", unique=True,
              postgresql_where=text("deleted_at is null")),
    )
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    # When set, replaces the organization role inside this project.
    role_id: Mapped[uuid.UUID | None] = ref("roles")
    responsibility: Mapped[str | None] = s(200)


class ProjectPhase(Base, ProjectRecord):
    __tablename__ = "project_phases"
    name: Mapped[str] = s(160, req=True)
    sequence: Mapped[int] = integer(default=1, lo=0)
    start_date: Mapped[dt.date | None] = date()
    end_date: Mapped[dt.date | None] = date()
    status: Mapped[str] = status("planned active completed")


class Stakeholder(Base, ProjectRecord):
    __tablename__ = "stakeholders"
    name: Mapped[str] = s(160, req=True)
    organization_name: Mapped[str | None] = s(200)
    role: Mapped[str | None] = s(120)
    email: Mapped[str | None] = s(254, kind="email")
    phone: Mapped[str | None] = s(40)
    influence: Mapped[str] = choice("low medium high", "medium")
    notes: Mapped[str | None] = long()


class WorkItem(Base, ProjectRecord):
    """Work breakdown structure element or work package."""

    __tablename__ = "work_items"
    __table_args__ = (
        Index("uq_work_items_code", "project_id", "code", unique=True, postgresql_where=text("deleted_at is null")),
    )
    parent_id: Mapped[uuid.UUID | None] = ref("work_items")
    code: Mapped[str] = s(60, req=True)
    name: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("element work_package deliverable", "element")
    description: Mapped[str | None] = long()
    responsible_id: Mapped[uuid.UUID | None] = ref("users")
    weight: Mapped[Decimal] = num(9, 4, default=1, lo=0)
    status: Mapped[str] = status("draft approved closed")


class Activity(Base, ProjectRecord):
    """Scheduled activity. Early/late dates and float are written by the scheduling engine only."""

    __tablename__ = "activities"
    __table_args__ = (
        Index("uq_activities_code", "project_id", "code", unique=True, postgresql_where=text("deleted_at is null")),
    )
    code: Mapped[str] = s(40, req=True)
    name: Mapped[str] = s(200, req=True)
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    phase_id: Mapped[uuid.UUID | None] = ref("project_phases")
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    responsible_id: Mapped[uuid.UUID | None] = ref("users")
    is_milestone: Mapped[bool] = flag(False)
    duration_days: Mapped[int] = integer(default=1, lo=0, hi=5000)
    not_before: Mapped[dt.date | None] = date()
    deadline: Mapped[dt.date | None] = date()
    actual_start: Mapped[dt.date | None] = date()
    actual_finish: Mapped[dt.date | None] = date()
    remaining_days: Mapped[int | None] = integer(lo=0, hi=5000)
    progress_method: Mapped[str] = choice("percent quantity milestone", "percent")
    planned_quantity: Mapped[Decimal | None] = qty()
    unit: Mapped[str | None] = unit()
    percent_complete: Mapped[Decimal] = pct(default=0, ro=True, hi=100)
    early_start: Mapped[dt.date | None] = date(ro=True)
    early_finish: Mapped[dt.date | None] = date(ro=True)
    late_start: Mapped[dt.date | None] = date(ro=True)
    late_finish: Mapped[dt.date | None] = date(ro=True)
    total_float: Mapped[int | None] = integer(ro=True)
    free_float: Mapped[int | None] = integer(ro=True)
    is_critical: Mapped[bool] = flag(False, ro=True)
    notes: Mapped[str | None] = long()


class ActivityDependency(Base, ProjectRecord):
    __tablename__ = "activity_dependencies"
    __table_args__ = (
        Index("uq_activity_dependencies_pair", "predecessor_id", "successor_id", "kind", unique=True,
              postgresql_where=text("deleted_at is null")),
    )
    predecessor_id: Mapped[uuid.UUID] = ref("activities", req=True)
    successor_id: Mapped[uuid.UUID] = ref("activities", req=True)
    kind: Mapped[str] = choice("FS SS FF SF", "FS")
    lag_days: Mapped[int] = integer(default=0, lo=-1000, hi=1000)


class ScheduleBaseline(Base, ProjectRecord):
    __tablename__ = "schedule_baselines"
    name: Mapped[str] = s(160, req=True)
    reason: Mapped[str | None] = long()
    is_current: Mapped[bool] = flag(True, ro=True)
    project_finish: Mapped[dt.date | None] = date(ro=True)


class BaselineActivity(Base, Line):
    __tablename__ = "baseline_activities"
    __table_args__ = (UniqueConstraint("baseline_id", "activity_id"),)
    baseline_id: Mapped[uuid.UUID] = ref("schedule_baselines", req=True)
    activity_id: Mapped[uuid.UUID] = ref("activities", req=True)
    start: Mapped[dt.date] = date(req=True)
    finish: Mapped[dt.date] = date(req=True)
    duration_days: Mapped[int] = integer(req=True)


class ProgressReport(Base, ProjectRecord):
    """A claim about progress. Only an approved claim changes the activity."""

    __tablename__ = "progress_reports"
    activity_id: Mapped[uuid.UUID] = ref("activities", req=True)
    as_of: Mapped[dt.date] = date(req=True)
    percent_complete: Mapped[Decimal | None] = pct(hi=100)
    quantity_done: Mapped[Decimal | None] = qty()
    daily_report_id: Mapped[uuid.UUID | None] = ref("daily_reports")
    inspection_id: Mapped[uuid.UUID | None] = ref("inspections")
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("reported reviewed approved rejected")
    decided_at: Mapped[dt.datetime | None] = ts(ro=True)
    decided_by_id: Mapped[uuid.UUID | None] = ref("users", ro=True)
    decision_note: Mapped[str | None] = long(ro=True)


class Task(Base, ProjectRecord):
    """Action item: something a person has to do. Scheduled work is an Activity."""

    __tablename__ = "tasks"
    title: Mapped[str] = s(240, req=True)
    description: Mapped[str | None] = long()
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    priority: Mapped[str] = choice("low normal high critical", "normal")
    due_date: Mapped[dt.date | None] = date()
    status: Mapped[str] = status("todo in_progress blocked done cancelled")
    completed_at: Mapped[dt.datetime | None] = ts(ro=True)
