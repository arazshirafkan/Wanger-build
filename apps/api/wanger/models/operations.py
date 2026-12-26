"""Site, workforce, documents, collaboration, quality, safety, handover and risk."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Index, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.fields import (
    Base,
    Line,
    OrgRecord,
    ProjectRecord,
    choice,
    currency,
    data,
    date,
    flag,
    integer,
    long,
    money,
    num,
    qty,
    ref,
    s,
    status,
    tags,
    ts,
    unit,
)

# --- site --------------------------------------------------------------------------------------------------


class DailyReport(Base, ProjectRecord):
    __tablename__ = "daily_reports"
    __table_args__ = (
        Index("uq_daily_reports_day", "project_id", "report_date", "shift", unique=True,
              postgresql_where=text("deleted_at is null")),
    )
    number: Mapped[str] = s(40, ro=True)
    report_date: Mapped[dt.date] = date(req=True)
    shift: Mapped[str] = choice("day night", "day")
    weather: Mapped[str | None] = choice("clear cloudy rain snow wind fog extreme_heat extreme_cold")
    temperature_c: Mapped[Decimal | None] = num(5, 1, lo=-90, hi=70)
    weather_hours_lost: Mapped[Decimal | None] = num(5, 2, lo=0, hi=24)
    summary: Mapped[str] = long(req=True)
    delays: Mapped[str | None] = long()
    visitors: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted approved rejected")


class WorkforceEntry(Base, Line):
    __tablename__ = "workforce_entries"
    daily_report_id: Mapped[uuid.UUID] = ref("daily_reports", req=True)
    trade: Mapped[str] = s(120, req=True)
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    headcount: Mapped[int] = integer(req=True, lo=0, hi=100000)
    hours: Mapped[Decimal] = num(7, 2, req=True, lo=0)


class EquipmentUsage(Base, Line):
    __tablename__ = "equipment_usage"
    daily_report_id: Mapped[uuid.UUID] = ref("daily_reports", req=True)
    equipment_id: Mapped[uuid.UUID] = ref("equipment", req=True)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    hours_used: Mapped[Decimal] = num(7, 2, default=0, lo=0)
    hours_idle: Mapped[Decimal] = num(7, 2, default=0, lo=0)


class MaterialConsumption(Base, Line):
    __tablename__ = "material_consumption"
    daily_report_id: Mapped[uuid.UUID] = ref("daily_reports", req=True)
    material_id: Mapped[uuid.UUID] = ref("materials", req=True)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    quantity: Mapped[Decimal] = qty(req=True)
    unit: Mapped[str] = unit(req=True)


class SiteObservation(Base, ProjectRecord):
    __tablename__ = "site_observations"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    category: Mapped[str] = choice("progress quality safety delay environment other", "progress")
    observed_at: Mapped[dt.datetime] = ts(req=True)
    location: Mapped[str | None] = s(200)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    description: Mapped[str | None] = long()
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    status: Mapped[str] = status("open resolved")


class Equipment(Base, OrgRecord):
    __tablename__ = "equipment"
    code: Mapped[str] = s(60, req=True)
    name: Mapped[str] = s(200, req=True)
    category: Mapped[str | None] = s(120)
    ownership: Mapped[str] = choice("owned rented subcontractor", "owned")
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    daily_rate: Mapped[Decimal | None] = money()
    currency: Mapped[str | None] = currency()
    inspection_due: Mapped[dt.date | None] = date()
    status: Mapped[str] = status("available maintenance retired")


# --- workforce ---------------------------------------------------------------------------------------------


class Person(Base, OrgRecord):
    __tablename__ = "people"
    name: Mapped[str] = s(160, req=True)
    employment: Mapped[str] = choice("employee contractor agency", "employee")
    trade: Mapped[str | None] = s(120)
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    user_id: Mapped[uuid.UUID | None] = ref("users")
    phone: Mapped[str | None] = s(40)
    email: Mapped[str | None] = s(254, kind="email")
    skills: Mapped[list[str]] = tags()
    is_active: Mapped[bool] = flag(True)


class Certification(Base, OrgRecord):
    """Certificates and training records."""

    __tablename__ = "certifications"
    person_id: Mapped[uuid.UUID] = ref("people", req=True)
    name: Mapped[str] = s(200, req=True)
    issuer: Mapped[str | None] = s(200)
    reference: Mapped[str | None] = s(120)
    issued_on: Mapped[dt.date | None] = date()
    expires_on: Mapped[dt.date | None] = date()


class Assignment(Base, ProjectRecord):
    __tablename__ = "assignments"
    activity_id: Mapped[uuid.UUID] = ref("activities", req=True)
    person_id: Mapped[uuid.UUID | None] = ref("people")
    equipment_id: Mapped[uuid.UUID | None] = ref("equipment")
    start_date: Mapped[dt.date] = date(req=True)
    end_date: Mapped[dt.date] = date(req=True)
    allocation_percent: Mapped[Decimal] = num(6, 2, default=100, lo=1, hi=100)
    notes: Mapped[str | None] = s(300)


class Timesheet(Base, ProjectRecord):
    __tablename__ = "timesheets"
    person_id: Mapped[uuid.UUID] = ref("people", req=True)
    work_date: Mapped[dt.date] = date(req=True)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    hours: Mapped[Decimal] = num(5, 2, req=True, lo=0, hi=24)
    overtime_hours: Mapped[Decimal] = num(5, 2, default=0, lo=0, hi=24)
    notes: Mapped[str | None] = s(300)
    status: Mapped[str] = status("draft submitted approved rejected")


# --- documents ---------------------------------------------------------------------------------------------


class Document(Base, ProjectRecord):
    """Register entry for a document, drawing or model. Files live in revisions."""

    __tablename__ = "documents"
    __table_args__ = (
        Index("uq_documents_number", "project_id", "number", unique=True, postgresql_where=text("deleted_at is null")),
    )
    number: Mapped[str] = s(80, req=True)
    title: Mapped[str] = s(240, req=True)
    kind: Mapped[str] = choice("document drawing model", "document")
    discipline: Mapped[str | None] = s(80)
    category: Mapped[str | None] = s(120)
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    contract_id: Mapped[uuid.UUID | None] = ref("contracts")
    description: Mapped[str | None] = long()
    expires_on: Mapped[dt.date | None] = date()
    tags: Mapped[list[str]] = tags()
    current_revision_id: Mapped[uuid.UUID | None] = ref("document_revisions", ro=True, cyclic=True)


class DocumentRevision(Base, ProjectRecord):
    __tablename__ = "document_revisions"
    __table_args__ = (
        Index("uq_document_revisions_label", "document_id", "label", unique=True,
              postgresql_where=text("deleted_at is null")),
        Index("ix_document_revisions_fts", text("to_tsvector('simple', coalesce(extracted_text, ''))"),
              postgresql_using="gin"),
    )
    document_id: Mapped[uuid.UUID] = ref("documents", req=True)
    label: Mapped[str] = s(20, req=True)
    change_note: Mapped[str | None] = long()
    status: Mapped[str] = status("in_review approved rejected superseded")
    file_name: Mapped[str] = s(255, req=True, ro=True)
    content_type: Mapped[str] = s(120, req=True, ro=True)
    size_bytes: Mapped[int] = integer(req=True, ro=True)
    sha256: Mapped[str] = s(64, req=True, ro=True)
    storage_key: Mapped[str] = s(300, req=True, ro=True)
    extracted_text: Mapped[str | None] = long(ro=True)
    file_metadata: Mapped[dict] = data(ro=True)
    decided_at: Mapped[dt.datetime | None] = ts(ro=True)
    decided_by_id: Mapped[uuid.UUID | None] = ref("users", ro=True)


class Transmittal(Base, ProjectRecord):
    """Proof of which revisions were sent to whom. Sending freezes the revision of every listed document."""

    __tablename__ = "transmittals"
    number: Mapped[str] = s(40, ro=True)
    subject: Mapped[str] = s(200, req=True)
    recipient: Mapped[str] = s(200, req=True)
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    purpose: Mapped[str] = choice("construction approval information tender as_built", "information")
    reply_due: Mapped[dt.date | None] = date()
    message: Mapped[str | None] = long()
    status: Mapped[str] = status("draft sent acknowledged void")
    sent_at: Mapped[dt.datetime | None] = ts(ro=True)
    acknowledged_by: Mapped[str | None] = s(200, ro=True)
    acknowledged_on: Mapped[dt.date | None] = date(ro=True)


class TransmittalItem(Base, Line):
    __tablename__ = "transmittal_items"
    transmittal_id: Mapped[uuid.UUID] = ref("transmittals", req=True)
    document_id: Mapped[uuid.UUID] = ref("documents", req=True)
    copies: Mapped[int] = integer(default=1, lo=1, hi=100)
    revision_id: Mapped[uuid.UUID | None] = ref("document_revisions", ro=True)
    revision_label: Mapped[str | None] = s(20, ro=True)
    sha256: Mapped[str | None] = s(64, ro=True)


class Attachment(Base, ProjectRecord):
    """Photo or file attached to any project record."""

    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_entity", "entity_type", "entity_id"),)
    entity_type: Mapped[str] = s(60, req=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    caption: Mapped[str | None] = s(300)
    file_name: Mapped[str] = s(255, req=True)
    content_type: Mapped[str] = s(120, req=True)
    size_bytes: Mapped[int] = integer(req=True)
    sha256: Mapped[str] = s(64, req=True)
    storage_key: Mapped[str] = s(300, req=True)


# --- collaboration -----------------------------------------------------------------------------------------


class ModelIssue(Base, ProjectRecord):
    """An issue found in a building model, exchanged with other programs as BCF."""

    __tablename__ = "model_issues"
    __table_args__ = (Index("uq_model_issues_guid", "project_id", "guid", unique=True,
                            postgresql_where=text("deleted_at is null")),)
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("clash issue request remark", "issue")
    priority: Mapped[str] = choice("low normal high critical", "normal")
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    due_date: Mapped[dt.date | None] = date()
    document_id: Mapped[uuid.UUID | None] = ref("documents")
    description: Mapped[str | None] = long()
    status: Mapped[str] = status("open in_progress resolved closed")
    guid: Mapped[str] = s(36, ro=True)  # the same topic keeps this id in every program
    # What the file says about the author, the elements (IFC GlobalIds) and the camera. Kept for re-export.
    bcf: Mapped[dict] = data(ro=True)


class Rfi(Base, ProjectRecord):
    __tablename__ = "rfis"
    number: Mapped[str] = s(40, ro=True)
    subject: Mapped[str] = s(240, req=True)
    question: Mapped[str] = long(req=True)
    priority: Mapped[str] = choice("low normal high critical", "normal")
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    due_date: Mapped[dt.date | None] = date()
    drawing_id: Mapped[uuid.UUID | None] = ref("documents")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    work_item_id: Mapped[uuid.UUID | None] = ref("work_items")
    cost_impact: Mapped[str] = choice("unknown none possible confirmed", "unknown")
    schedule_impact: Mapped[str] = choice("unknown none possible confirmed", "unknown")
    status: Mapped[str] = status("draft open answered closed void")
    answered_at: Mapped[dt.datetime | None] = ts(ro=True)


class RfiResponse(Base, ProjectRecord):
    __tablename__ = "rfi_responses"
    rfi_id: Mapped[uuid.UUID] = ref("rfis", req=True)
    body: Mapped[str] = long(req=True)
    is_official: Mapped[bool] = flag(False)


class Submittal(Base, ProjectRecord):
    __tablename__ = "submittals"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(240, req=True)
    kind: Mapped[str] = choice("shop_drawing product_data sample method_statement other", "product_data")
    revision: Mapped[int] = integer(default=0, ro=True)
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    reviewer_id: Mapped[uuid.UUID | None] = ref("users")
    document_id: Mapped[uuid.UUID | None] = ref("documents")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    due_date: Mapped[dt.date | None] = date()
    description: Mapped[str | None] = long()
    status: Mapped[str] = status("draft submitted approved approved_as_noted revise_and_resubmit rejected")


class Comment(Base, ProjectRecord):
    __tablename__ = "comments"
    __table_args__ = (Index("ix_comments_entity", "entity_type", "entity_id"),)
    entity_type: Mapped[str] = s(60, req=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    body: Mapped[str] = long(req=True)


# --- quality -----------------------------------------------------------------------------------------------


class ChecklistTemplate(Base, OrgRecord):
    """Organization-defined checklist. Completing one is a record, not a claim of regulatory compliance."""

    __tablename__ = "checklist_templates"
    name: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("quality safety handover", "quality")
    reference: Mapped[str | None] = s(300)


class ChecklistTemplateItem(Base, Line):
    __tablename__ = "checklist_template_items"
    checklist_template_id: Mapped[uuid.UUID] = ref("checklist_templates", req=True)
    requirement: Mapped[str] = s(500, req=True)
    acceptance: Mapped[str | None] = s(500)
    is_critical: Mapped[bool] = flag(False)


class Inspection(Base, ProjectRecord):
    __tablename__ = "inspections"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("quality safety test", "quality")
    checklist_template_id: Mapped[uuid.UUID | None] = ref("checklist_templates")
    planned_on: Mapped[dt.date | None] = date()
    inspected_on: Mapped[dt.date | None] = date()
    inspector_id: Mapped[uuid.UUID | None] = ref("users")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    location: Mapped[str | None] = s(200)
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("planned passed failed cancelled")


class InspectionItem(Base, Line):
    __tablename__ = "inspection_items"
    inspection_id: Mapped[uuid.UUID] = ref("inspections", req=True)
    requirement: Mapped[str] = s(500, req=True)
    acceptance: Mapped[str | None] = s(500)
    is_critical: Mapped[bool] = flag(False)
    result: Mapped[str] = choice("pending pass fail not_applicable", "pending")
    measured_value: Mapped[str | None] = s(120)
    remark: Mapped[str | None] = s(500)


class Defect(Base, ProjectRecord):
    __tablename__ = "defects"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    description: Mapped[str | None] = long()
    severity: Mapped[str] = choice("minor major critical", "minor")
    location: Mapped[str | None] = s(200)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    inspection_id: Mapped[uuid.UUID | None] = ref("inspections")
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    due_date: Mapped[dt.date | None] = date()
    rework_cost_estimate: Mapped[Decimal | None] = money()
    rework_days_estimate: Mapped[int | None] = integer(lo=0)
    status: Mapped[str] = status("open fixed verified void")


class NonConformance(Base, ProjectRecord):
    __tablename__ = "non_conformances"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    description: Mapped[str] = long(req=True)
    requirement: Mapped[str | None] = long()
    severity: Mapped[str] = choice("minor major critical", "major")
    inspection_id: Mapped[uuid.UUID | None] = ref("inspections")
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    root_cause: Mapped[str | None] = long()
    disposition: Mapped[str | None] = choice("rework repair use_as_is reject")
    status: Mapped[str] = status("open under_review resolved closed")


class CorrectiveAction(Base, ProjectRecord):
    __tablename__ = "corrective_actions"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("corrective preventive", "corrective")
    non_conformance_id: Mapped[uuid.UUID | None] = ref("non_conformances")
    incident_id: Mapped[uuid.UUID | None] = ref("incidents")
    hazard_id: Mapped[uuid.UUID | None] = ref("hazards")
    action: Mapped[str] = long(req=True)
    assignee_id: Mapped[uuid.UUID | None] = ref("users")
    due_date: Mapped[dt.date | None] = date()
    status: Mapped[str] = status("open done verified")
    verification_note: Mapped[str | None] = long()


# --- safety ------------------------------------------------------------------------------------------------


class Hazard(Base, ProjectRecord):
    __tablename__ = "hazards"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    description: Mapped[str | None] = long()
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    location: Mapped[str | None] = s(200)
    owner_id: Mapped[uuid.UUID | None] = ref("users")
    status: Mapped[str] = status("open controlled closed")


class RiskAssessment(Base, Line):
    """Dated assessment of a hazard; the newest is current and earlier ones are the history."""

    __tablename__ = "risk_assessments"
    hazard_id: Mapped[uuid.UUID] = ref("hazards", req=True)
    assessed_on: Mapped[dt.date] = date(req=True)
    likelihood: Mapped[int] = integer(req=True, lo=1, hi=5)
    severity: Mapped[int] = integer(req=True, lo=1, hi=5)
    controls: Mapped[str] = s(1000, req=True)
    residual_likelihood: Mapped[int] = integer(req=True, lo=1, hi=5)
    residual_severity: Mapped[int] = integer(req=True, lo=1, hi=5)


class Incident(Base, ProjectRecord):
    __tablename__ = "incidents"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    kind: Mapped[str] = choice("near_miss injury property_damage environmental other", "near_miss")
    severity: Mapped[str] = choice("low medium high critical", "low")
    occurred_at: Mapped[dt.datetime] = ts(req=True)
    location: Mapped[str | None] = s(200)
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    description: Mapped[str] = long(req=True)
    immediate_action: Mapped[str | None] = long()
    people_affected: Mapped[int] = integer(default=0, lo=0)
    lost_time_days: Mapped[int] = integer(default=0, lo=0)
    root_cause: Mapped[str | None] = long()
    status: Mapped[str] = status("reported investigating closed")


# --- handover ----------------------------------------------------------------------------------------------


class HandoverItem(Base, ProjectRecord):
    __tablename__ = "handover_items"
    title: Mapped[str] = s(240, req=True)
    category: Mapped[str] = choice("documentation testing training spares acceptance other", "documentation")
    responsible_id: Mapped[uuid.UUID | None] = ref("users")
    document_id: Mapped[uuid.UUID | None] = ref("documents")
    due_date: Mapped[dt.date | None] = date()
    notes: Mapped[str | None] = long()
    status: Mapped[str] = status("pending ready accepted rejected")


class Asset(Base, ProjectRecord):
    __tablename__ = "assets"
    tag: Mapped[str] = s(80, req=True)
    name: Mapped[str] = s(200, req=True)
    location: Mapped[str | None] = s(200)
    manufacturer: Mapped[str | None] = s(160)
    model: Mapped[str | None] = s(160)
    serial_number: Mapped[str | None] = s(160)
    supplier_id: Mapped[uuid.UUID | None] = ref("suppliers")
    installed_on: Mapped[dt.date | None] = date()
    warranty_until: Mapped[dt.date | None] = date()
    manual_id: Mapped[uuid.UUID | None] = ref("documents")
    maintenance: Mapped[str | None] = long()


# --- risk --------------------------------------------------------------------------------------------------


class ProjectRisk(Base, ProjectRecord):
    __tablename__ = "project_risks"
    number: Mapped[str] = s(40, ro=True)
    title: Mapped[str] = s(200, req=True)
    category: Mapped[str] = choice(
        "schedule budget procurement material resource contractor quality safety document dependency other", "other"
    )
    description: Mapped[str | None] = long()
    probability: Mapped[int] = integer(req=True, lo=1, hi=5)
    impact: Mapped[int] = integer(req=True, lo=1, hi=5)
    score: Mapped[int] = integer(default=0, ro=True)
    cost_exposure: Mapped[Decimal | None] = money()
    days_exposure: Mapped[int | None] = integer(lo=0)
    owner_id: Mapped[uuid.UUID | None] = ref("users")
    mitigation: Mapped[str | None] = long()
    review_date: Mapped[dt.date | None] = date()
    activity_id: Mapped[uuid.UUID | None] = ref("activities")
    insight_key: Mapped[str | None] = s(200)
    status: Mapped[str] = status("open mitigating closed occurred")
