import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from ..core.fields import (
    Base,
    Entity,
    OrgRecord,
    OrgRow,
    Versioned,
    choice,
    currency,
    data,
    date,
    flag,
    integer,
    long,
    num,
    pct,
    ref,
    s,
    ts,
)


class User(Base, Versioned):
    __tablename__ = "users"
    email: Mapped[str] = s(254, req=True, unique=True)
    name: Mapped[str] = s(120, req=True)
    password_hash: Mapped[str] = s(255, req=True)
    email_verified_at: Mapped[dt.datetime | None] = ts()
    locale: Mapped[str] = s(12, default="en")
    timezone: Mapped[str | None] = s(64)
    is_active: Mapped[bool] = flag(True)
    preferences: Mapped[dict] = data()
    # Second factor. The secret is encrypted, recovery codes are digests, and the last accepted step stops replays.
    totp_secret: Mapped[str | None] = s(300, ro=True)
    totp_enabled_at: Mapped[dt.datetime | None] = ts(ro=True)
    totp_last_step: Mapped[int] = integer(default=0, ro=True)
    recovery_codes: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list, nullable=False,
                                                      server_default="{}")


class UserSession(Base, Entity):
    __tablename__ = "user_sessions"
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    token_hash: Mapped[str] = s(64, req=True, unique=True)
    expires_at: Mapped[dt.datetime] = ts(req=True)
    last_seen_at: Mapped[dt.datetime] = ts(req=True)
    revoked_at: Mapped[dt.datetime | None] = ts()
    user_agent: Mapped[str | None] = s(300)
    ip: Mapped[str | None] = s(64)


class SecurityEvent(Base, Entity):
    """What happened to an account: sign-ins, failures and credential changes. Rows are never updated."""

    __tablename__ = "security_events"
    __table_args__ = (Index("ix_security_events_recent", "user_id", "created_at"),)
    user_id: Mapped[uuid.UUID] = ref("users", req=True, index=False)
    kind: Mapped[str] = s(40, req=True)
    ip: Mapped[str | None] = s(64)
    user_agent: Mapped[str | None] = s(300)


class AuthToken(Base, Entity):
    """Single-use token for e-mail verification and password recovery."""

    __tablename__ = "auth_tokens"
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    purpose: Mapped[str] = choice("verify_email reset_password", req=True)
    token_hash: Mapped[str] = s(64, req=True, unique=True)
    expires_at: Mapped[dt.datetime] = ts(req=True)
    used_at: Mapped[dt.datetime | None] = ts()


class Organization(Base, Versioned):
    """Tenant plus its regional profile. Every regional field is optional or neutral by default."""

    __tablename__ = "organizations"
    name: Mapped[str] = s(160, req=True)
    plan: Mapped[str] = s(40, default="open")
    country: Mapped[str | None] = s(2)
    region: Mapped[str | None] = s(120)
    language: Mapped[str] = s(12, default="en")
    timezone: Mapped[str] = s(64, default="UTC")
    currency: Mapped[str | None] = currency()
    secondary_currencies: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list, nullable=False)
    measurement_system: Mapped[str] = choice("metric imperial", "metric")
    calendar: Mapped[str] = choice("gregory persian islamic-umalqura buddhist", "gregory")
    date_format: Mapped[str] = choice("medium short long iso", "medium")
    number_locale: Mapped[str | None] = s(20)
    quantity_decimals: Mapped[int] = integer(default=2, lo=0, hi=6)
    rounding: Mapped[str] = choice("half_up half_even", "half_up")
    weekend_days: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=lambda: [5, 6], nullable=False)
    hours_per_day: Mapped[Decimal] = num(4, 2, default=8, lo=1, hi=24)
    engineering_standards: Mapped[str | None] = long()
    separation_of_duties: Mapped[bool] = flag(False)
    require_mfa: Mapped[bool] = flag(False)
    # Project text leaves the installation only when the organization itself has agreed to it.
    external_ai: Mapped[bool] = flag(False)
    data_retention_days: Mapped[int | None] = integer(lo=30)


class Role(Base, OrgRecord):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("organization_id", "key"),)
    key: Mapped[str] = s(60, req=True, ro=True)
    name: Mapped[str] = s(80, req=True)
    builtin: Mapped[bool] = flag(False, ro=True)


class RolePermission(Base, OrgRow):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "permission"),)
    role_id: Mapped[uuid.UUID] = ref("roles", req=True)
    permission: Mapped[str] = s(60, req=True)


class Membership(Base, OrgRecord):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    role_id: Mapped[uuid.UUID] = ref("roles", req=True)
    job_title: Mapped[str | None] = s(120)
    is_active: Mapped[bool] = flag(True)


class Invitation(Base, OrgRecord):
    __tablename__ = "invitations"
    email: Mapped[str] = s(254, req=True)
    role_id: Mapped[uuid.UUID] = ref("roles", req=True)
    token_hash: Mapped[str] = s(64, req=True, unique=True)
    expires_at: Mapped[dt.datetime] = ts(req=True)
    accepted_at: Mapped[dt.datetime | None] = ts()
    revoked_at: Mapped[dt.datetime | None] = ts()


class ApiToken(Base, OrgRecord):
    """Token for external integrations. Acts as its creator, with that member's current permissions."""

    __tablename__ = "api_tokens"
    name: Mapped[str] = s(120, req=True)
    user_id: Mapped[uuid.UUID] = ref("users", req=True)
    prefix: Mapped[str] = s(16, req=True)
    token_hash: Mapped[str] = s(64, req=True, unique=True)
    read_only: Mapped[bool] = flag(True)
    expires_at: Mapped[dt.datetime | None] = ts()
    last_used_at: Mapped[dt.datetime | None] = ts()
    revoked_at: Mapped[dt.datetime | None] = ts()


class Holiday(Base, OrgRecord):
    __tablename__ = "holidays"
    __table_args__ = (
        Index("uq_holidays_day", "organization_id", "day", unique=True, postgresql_where=text("deleted_at is null")),
    )
    day: Mapped[dt.date] = date(req=True)
    name: Mapped[str] = s(120, req=True)


class TaxRate(Base, OrgRecord):
    __tablename__ = "tax_rates"
    name: Mapped[str] = s(120, req=True)
    rate_percent: Mapped[Decimal] = pct(req=True)
    recoverable: Mapped[bool] = flag(False)
    source: Mapped[str | None] = s(300)
    valid_from: Mapped[dt.date | None] = date()


class ExchangeRate(Base, OrgRecord):
    """One unit of ``base`` equals ``rate`` units of ``quote`` from ``effective_on`` until a later entry."""

    __tablename__ = "exchange_rates"
    base: Mapped[str] = currency(req=True)
    quote: Mapped[str] = currency(req=True)
    rate: Mapped[Decimal] = num(24, 10, req=True, lo=0)
    effective_on: Mapped[dt.date] = date(req=True)
    source: Mapped[str] = s(200, req=True)
