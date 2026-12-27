import datetime as dt
import uuid

from sqlalchemy import Index, Integer, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..core.fields import (
    Base,
    Entity,
    OrgRecord,
    OrgRow,
    ProjectRecord,
    choice,
    data,
    flag,
    integer,
    long,
    ref,
    s,
    tags,
    ts,
)


class NumberSequence(Base, OrgRow):
    __tablename__ = "number_sequences"
    __table_args__ = (UniqueConstraint("organization_id", "scope_id", "prefix"),)
    scope_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    prefix: Mapped[str] = s(20, req=True)
    value: Mapped[int] = mapped_column(Integer, nullable=False)


class AuditLog(Base, OrgRow):
    """Append-only; a database trigger rejects UPDATE and DELETE."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_recent", "organization_id", "created_at"),
    )
    project_id: Mapped[uuid.UUID | None] = ref("projects")
    actor_id: Mapped[uuid.UUID | None] = ref("users")
    action: Mapped[str] = s(60, req=True)
    entity_type: Mapped[str] = s(60, req=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    label: Mapped[str | None] = s(300)
    changes: Mapped[dict] = data()
    request_id: Mapped[str | None] = s(64)


class Notification(Base, OrgRow):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_inbox", "user_id", "read_at"),)
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    project_id: Mapped[uuid.UUID | None] = ref("projects")
    kind: Mapped[str] = s(60, req=True)
    entity_type: Mapped[str] = s(60, req=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Rendered by the client in the reader's language from kind + data.
    data: Mapped[dict] = data()
    read_at: Mapped[dt.datetime | None] = ts()


class RecordLink(Base, ProjectRecord):
    """Explicit relationship between two project records (evidence, cause, reference)."""

    __tablename__ = "record_links"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "target_type", "target_id", "relation"),
        Index("ix_record_links_target", "target_type", "target_id"),
    )
    source_type: Mapped[str] = s(60, req=True)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    target_type: Mapped[str] = s(60, req=True)
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    relation: Mapped[str] = choice("evidence causes relates_to supersedes", "relates_to")
    note: Mapped[str | None] = s(300)


class SyncOperation(Base, OrgRow):
    """Outcome of an operation queued on a device. ``operation_id`` makes replays harmless."""

    __tablename__ = "sync_operations"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", "operation_id"),)
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    project_id: Mapped[uuid.UUID] = ref("projects", req=True)
    operation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    payload_hash: Mapped[str] = s(64, req=True)
    resource: Mapped[str] = s(60, req=True)
    action: Mapped[str] = choice("create update transition", req=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    outcome: Mapped[str] = choice("applied conflict rejected", req=True)
    result: Mapped[dict] = data()
    queued_at: Mapped[dt.datetime | None] = ts()


class Webhook(Base, OrgRecord):
    __tablename__ = "webhooks"
    url: Mapped[str] = s(500, req=True)
    description: Mapped[str | None] = s(200)
    events: Mapped[list[str]] = tags()
    secret_encrypted: Mapped[str] = s(500, req=True, ro=True)
    is_active: Mapped[bool] = flag(True)


class WebhookDelivery(Base, OrgRow):
    """Transactional outbox row, written in the same transaction as the change it describes."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (Index("ix_webhook_deliveries_due", "status", "next_attempt_at"),)
    webhook_id: Mapped[uuid.UUID] = ref("webhooks", req=True)
    event: Mapped[str] = s(80, req=True)
    payload: Mapped[dict] = data()
    status: Mapped[str] = choice("pending delivered failed", "pending")
    attempts: Mapped[int] = integer(default=0)
    next_attempt_at: Mapped[dt.datetime] = ts(req=True)
    response_status: Mapped[int | None] = integer()
    last_error: Mapped[str | None] = s(500)


class AIInteraction(Base, OrgRow):
    __tablename__ = "ai_interactions"
    project_id: Mapped[uuid.UUID | None] = ref("projects")
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    feature: Mapped[str] = s(60, req=True)
    provider: Mapped[str] = s(40, req=True)
    model: Mapped[str | None] = s(120)
    question: Mapped[str | None] = long()
    output: Mapped[str] = long(req=True)
    citations: Mapped[dict] = data()
    input_tokens: Mapped[int] = integer(default=0)
    output_tokens: Mapped[int] = integer(default=0)
    fell_back: Mapped[bool] = flag(False)


class OutboundEmail(Base, Entity):
    __tablename__ = "outbound_emails"
    __table_args__ = (Index("ix_outbound_emails_due", "status", "next_attempt_at"),)
    recipient: Mapped[str] = s(254, req=True)
    subject: Mapped[str] = s(200, req=True)
    body: Mapped[str] = long(req=True)
    status: Mapped[str] = choice("pending sent failed", "pending")
    attempts: Mapped[int] = integer(default=0)
    next_attempt_at: Mapped[dt.datetime] = ts(req=True)
    last_error: Mapped[str | None] = s(500)
