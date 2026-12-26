import datetime as dt
import uuid
from typing import Annotated
from zoneinfo import available_timezones

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select, update

from ..core import totp
from ..core.config import get_settings
from ..core.context import role_permissions
from ..core.db import set_actor, set_tenant
from ..core.errors import Conflict, Forbidden, Invalid, NotFound, Unauthenticated
from ..core.ratelimit import failed, limit, refuse_after
from ..core.security import (
    check_password_strength,
    decrypt,
    digest,
    encrypt,
    hash_password,
    new_token,
    verify_password,
)
from ..models import (
    AuditLog,
    AuthToken,
    Invitation,
    Membership,
    Organization,
    Role,
    SecurityEvent,
    User,
    UserSession,
)
from ..services.messages import compose
from ..services.outbound import queue_email
from .deps import Db, SessionUser, check_csrf, client_ip, reply

router = APIRouter(prefix="/auth", tags=["Account"])
Locale = Annotated[str, Field(max_length=12, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")]
WINDOW = 900  # seconds over which failures against one account are counted


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Register(In):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str
    locale: Locale = "en"


class Login(In):
    email: EmailStr
    password: str
    code: str | None = Field(None, max_length=20)


class Code(In):
    code: str = Field(max_length=20)


class PasswordOnly(In):
    password: str = Field(max_length=200)


class PasswordAndCode(PasswordOnly, Code):
    pass


class EmailOnly(In):
    email: EmailStr


class TokenOnly(In):
    token: str = Field(max_length=200)


class Reset(TokenOnly):
    password: str


class Profile(In):
    name: str | None = Field(None, min_length=1, max_length=120)
    locale: Locale | None = None
    timezone: str | None = Field(None, max_length=64)
    preferences: dict | None = None

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str | None) -> str | None:
        if v and v not in available_timezones():
            raise ValueError("unknown time zone")
        return v


class ChangePassword(In):
    current_password: str
    new_password: str


def _throttle(request: Request, email: str = "") -> None:
    top = get_settings().auth_attempts_per_minute
    limit(f"auth-ip:{client_ip(request)}", top * 3)
    if email:
        limit(f"auth:{client_ip(request)}:{email.lower()}", top)


def _event(db: Db, user: User, kind: str, request: Request) -> None:
    db.add(SecurityEvent(user_id=user.id, kind=kind, ip=client_ip(request),
                         user_agent=(request.headers.get("user-agent") or "")[:300]))


def _tell(db: Db, user: User, kind: str) -> None:
    """Warn the account's owner about a change that an intruder would also make."""
    queue_email(db, user.email, *compose(kind, user.locale, name=user.name,
                                         link=f"{get_settings().public_url}/forgot-password"))


def _end_sessions(db: Db, user: User, keep: uuid.UUID | None = None) -> None:
    query = update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    if keep:
        query = query.where(UserSession.id != keep)
    db.execute(query.values(revoked_at=dt.datetime.now(dt.UTC)))


def _refuse_guessing(db: Db, user: User | None, email: str, request: Request) -> str:
    """Limit failures against one account from many addresses, without letting a stranger lock its owner out."""
    key = f"auth-account:{email.lower()}"
    known = user and db.scalar(select(UserSession.id).where(
        UserSession.user_id == user.id, UserSession.ip == client_ip(request)).limit(1))
    if not known:
        refuse_after(key, get_settings().auth_failures_per_account, WINDOW)
    return key


def _second_factor(db: Db, user: User, code: str) -> str | None:
    """Accept an authenticator code or a recovery code once. Returns what was used."""
    db.refresh(user, with_for_update={"key_share": True})
    code = code.strip().lower().replace(" ", "")
    if code.isdigit() and user.totp_secret:
        step = totp.matching_step(decrypt(user.totp_secret), code, user.totp_last_step)
        if step:
            user.totp_last_step = step
            return "code"
    elif (hashed := digest(code)) in user.recovery_codes:
        user.recovery_codes = [c for c in user.recovery_codes if c != hashed]
        return "recovery_code"
    return None


def _start_session(db: Db, user: User, request: Request, response: Response) -> None:
    s, now = get_settings(), dt.datetime.now(dt.UTC)
    token, hashed = new_token()
    db.add(UserSession(user_id=user.id, token_hash=hashed, expires_at=now + dt.timedelta(days=s.session_days),
                       last_seen_at=now, user_agent=(request.headers.get("user-agent") or "")[:300],
                       ip=client_ip(request)))
    response.set_cookie(s.cookie_name, token, max_age=s.session_days * 86400, httponly=True,
                        secure=s.public_url.startswith("https://"), samesite="lax", path="/api")


def _issue(db: Db, user: User, purpose: str, hours: int) -> str:
    db.execute(update(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                       AuthToken.used_at.is_(None)).values(used_at=dt.datetime.now(dt.UTC)))
    token, hashed = new_token()
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=hashed,
                     expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=hours)))
    return token


def _redeem(db: Db, token: str, purpose: str) -> User:
    row = db.scalar(select(AuthToken).where(AuthToken.token_hash == digest(token), AuthToken.purpose == purpose)
                    .with_for_update(key_share=True))
    now = dt.datetime.now(dt.UTC)
    if row is None or row.used_at or row.expires_at < now:
        raise Invalid("This link has expired or was already used. Request a new one.", code="token_invalid")
    row.used_at = now
    user = db.get(User, row.user_id)
    assert user
    return user


def _send_verification(db: Db, user: User) -> None:
    link = f"{get_settings().public_url}/verify-email#{_issue(db, user, 'verify_email', 48)}"
    queue_email(db, user.email, *compose("verify", user.locale, name=user.name, link=link))


def me_payload(db: Db, user: User) -> dict:
    set_actor(db, user_id=user.id)
    rows = db.execute(
        select(Organization, Role).join(Membership, Membership.organization_id == Organization.id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.user_id == user.id, Membership.is_active, Membership.deleted_at.is_(None))
        .order_by(Organization.name)).all()
    return {
        "user": {"id": user.id, "email": user.email, "name": user.name, "locale": user.locale,
                 "timezone": user.timezone, "preferences": user.preferences,
                 "email_verified": user.email_verified_at is not None, "mfa_enabled": user.totp_enabled_at is not None,
                 "recovery_codes_left": len(user.recovery_codes)},
        "organizations": [{"id": o.id, "name": o.name, "role": r.key, "role_name": r.name} for o, r in rows]}


@router.post("/register", status_code=201)
def register(body: Register, request: Request, response: Response, db: Db):
    check_csrf(request)
    _throttle(request, body.email)
    check_password_strength(body.password, body.email, body.name)
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("An account with this e-mail already exists. Sign in or reset the password.", code="exists")
    user = User(id=uuid.uuid4(), email=email, name=body.name, password_hash=hash_password(body.password),
                locale=body.locale, preferences={}, is_active=True)
    db.add(user)
    db.flush()
    _send_verification(db, user)
    _start_session(db, user, request, response)
    db.commit()
    return me_payload(db, user)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Db):
    check_csrf(request)
    _throttle(request, body.email)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    account = _refuse_guessing(db, user, body.email, request)
    if not verify_password(body.password, user.password_hash if user else None) or not user or not user.is_active:
        failed(account, WINDOW)
        if user:
            _event(db, user, "sign_in_failed", request)
            db.commit()
        raise Unauthenticated("The e-mail or password is not correct", code="bad_credentials")
    if user.totp_enabled_at:
        if not body.code:
            raise Unauthenticated("Enter the code from your authenticator app", code="mfa_required")
        used = _second_factor(db, user, body.code)
        if not used:
            failed(account, WINDOW)
            _event(db, user, "code_failed", request)
            db.commit()
            raise Unauthenticated("That code is not correct or was already used", code="bad_code")
        if used == "recovery_code":
            _event(db, user, "recovery_code_used", request)
    _event(db, user, "signed_in", request)
    _start_session(db, user, request, response)
    db.commit()
    return me_payload(db, user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, user: SessionUser, db: Db):
    session = db.get(UserSession, request.state.session_id)
    if session:
        session.revoked_at = dt.datetime.now(dt.UTC)
    db.commit()
    response.delete_cookie(get_settings().cookie_name, path="/api")


@router.get("/me")
def me(user: SessionUser, db: Db):
    return me_payload(db, user)


@router.patch("/me")
def update_me(body: Profile, user: SessionUser, db: Db):
    if body.preferences is not None and len(repr(body.preferences)) > 10_000:
        raise Invalid("Preferences are too large")
    for name, value in body.model_dump(exclude_none=True).items():
        setattr(user, name, value)
    db.commit()
    return me_payload(db, user)


@router.post("/password", status_code=204)
def change_password(body: ChangePassword, request: Request, user: SessionUser, db: Db):
    _throttle(request, user.email)
    if not verify_password(body.current_password, user.password_hash):
        raise Forbidden("The current password is not correct", code="bad_credentials")
    check_password_strength(body.new_password, user.email, user.name)
    user.password_hash = hash_password(body.new_password)
    _end_sessions(db, user, keep=request.state.session_id)
    _event(db, user, "password_changed", request)
    _tell(db, user, "password_changed")
    db.commit()


@router.post("/forgot-password", status_code=202)
def forgot_password(body: EmailOnly, request: Request, db: Db):
    """Always answers the same way, so it cannot be used to find out who has an account."""
    check_csrf(request)
    _throttle(request, body.email)
    user = db.scalar(select(User).where(User.email == body.email.lower(), User.is_active))
    if user:
        link = f"{get_settings().public_url}/reset-password#{_issue(db, user, 'reset_password', 1)}"
        queue_email(db, user.email, *compose("reset", user.locale, name=user.name, link=link))
        _event(db, user, "reset_requested", request)
        db.commit()
    return {"message": "If that address has an account, a reset link is on its way."}


@router.post("/reset-password", status_code=204)
def reset_password(body: Reset, request: Request, db: Db):
    check_csrf(request)
    _throttle(request)
    user = _redeem(db, body.token, "reset_password")
    check_password_strength(body.password, user.email, user.name)
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or dt.datetime.now(dt.UTC)
    _end_sessions(db, user)
    _event(db, user, "password_reset", request)
    _tell(db, user, "password_changed")
    db.commit()


@router.post("/verify-email", status_code=204)
def verify_email(body: TokenOnly, request: Request, db: Db):
    check_csrf(request)
    _throttle(request)
    _redeem(db, body.token, "verify_email").email_verified_at = dt.datetime.now(dt.UTC)
    db.commit()


@router.post("/verify-email/resend", status_code=202)
def resend_verification(request: Request, user: SessionUser, db: Db):
    _throttle(request, user.email)
    if not user.email_verified_at:
        _send_verification(db, user)
        db.commit()
    return {"message": "A new link is on its way."}


def _confirm(db: Db, user: User, body: PasswordAndCode, request: Request) -> None:
    _throttle(request, user.email)
    if not user.totp_enabled_at:
        raise Conflict("Two-step verification is not on", code="invalid_state")
    if not verify_password(body.password, user.password_hash):
        raise Forbidden("The current password is not correct", code="bad_credentials")
    if not _second_factor(db, user, body.code):
        _event(db, user, "code_failed", request)
        db.commit()
        raise Forbidden("That code is not correct or was already used", code="bad_code")


def _issue_recovery_codes(user: User) -> dict:
    codes = totp.new_recovery_codes()
    user.recovery_codes = [digest(c) for c in codes]
    return {"recovery_codes": codes}


@router.post("/mfa/setup")
def mfa_setup(body: PasswordOnly, request: Request, user: SessionUser, db: Db):
    """Create a secret to add to an authenticator app. Nothing changes until a code confirms it."""
    _throttle(request, user.email)
    if not verify_password(body.password, user.password_hash):
        raise Forbidden("The current password is not correct", code="bad_credentials")
    if user.totp_enabled_at:
        raise Conflict("Two-step verification is already on", code="invalid_state")
    secret = totp.new_secret()
    user.totp_secret, user.totp_last_step = encrypt(secret), 0
    db.commit()
    link = totp.uri(secret, user.email)
    return {"secret": secret, "uri": link, "qr": totp.qr(link)}


@router.post("/mfa/enable")
def mfa_enable(body: Code, request: Request, user: SessionUser, db: Db):
    _throttle(request, user.email)
    if user.totp_enabled_at or not user.totp_secret:
        raise Conflict("Start the set-up again", code="invalid_state")
    if _second_factor(db, user, body.code) != "code":
        raise Invalid("That code is not correct or was already used", code="bad_code", details={"field": "code"})
    user.totp_enabled_at = dt.datetime.now(dt.UTC)
    codes = _issue_recovery_codes(user)
    _end_sessions(db, user, keep=request.state.session_id)  # they were opened with a password alone
    _event(db, user, "mfa_enabled", request)
    _tell(db, user, "mfa_enabled")
    db.commit()
    return codes


@router.post("/mfa/disable", status_code=204)
def mfa_disable(body: PasswordAndCode, request: Request, user: SessionUser, db: Db):
    _confirm(db, user, body, request)
    user.totp_secret, user.totp_enabled_at, user.recovery_codes = None, None, []
    _event(db, user, "mfa_disabled", request)
    _tell(db, user, "mfa_disabled")
    db.commit()


@router.post("/mfa/recovery-codes")
def mfa_recovery_codes(body: PasswordAndCode, request: Request, user: SessionUser, db: Db):
    """Replace all recovery codes. The old ones stop working."""
    _confirm(db, user, body, request)
    codes = _issue_recovery_codes(user)
    _event(db, user, "recovery_codes_replaced", request)
    db.commit()
    return codes


@router.get("/events")
def security_events(user: SessionUser, db: Db):
    return [{"id": e.id, "kind": e.kind, "ip": e.ip, "user_agent": e.user_agent, "created_at": e.created_at}
            for e in db.scalars(select(SecurityEvent).where(SecurityEvent.user_id == user.id)
                                .order_by(SecurityEvent.created_at.desc()).limit(30))]


@router.get("/sessions")
def sessions(request: Request, user: SessionUser, db: Db):
    now = dt.datetime.now(dt.UTC)
    return [{"id": s.id, "created_at": s.created_at, "last_seen_at": s.last_seen_at, "user_agent": s.user_agent,
             "ip": s.ip, "current": s.id == request.state.session_id}
            for s in db.scalars(select(UserSession).where(
                UserSession.user_id == user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > now)
                .order_by(UserSession.last_seen_at.desc()))]


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: uuid.UUID, user: SessionUser, db: Db):
    row = db.scalar(select(UserSession).where(UserSession.id == session_id, UserSession.user_id == user.id))
    if row is None:
        raise NotFound("Session")
    row.revoked_at = dt.datetime.now(dt.UTC)
    db.commit()


def _invitation(db: Db, token: str) -> Invitation:
    set_actor(db, token_hash=digest(token))
    row = db.scalar(select(Invitation).where(Invitation.token_hash == digest(token)).with_for_update(key_share=True))
    if row is None or row.revoked_at or row.accepted_at or row.expires_at < dt.datetime.now(dt.UTC):
        raise Invalid("This invitation has expired or was already used. Ask for a new one.", code="token_invalid")
    set_tenant(db, row.organization_id)  # the token proves the right to see and join this one
    return row


@router.post("/invitations/preview")
def preview_invitation(body: TokenOnly, request: Request, db: Db):
    check_csrf(request)
    _throttle(request)
    row = _invitation(db, body.token)
    org, role = db.get(Organization, row.organization_id), db.get(Role, row.role_id)
    assert org and role
    return {"organization": org.name, "email": row.email, "role_name": role.name,
            "has_account": bool(db.scalar(select(User.id).where(User.email == row.email)))}


@router.post("/invitations/accept")
def accept_invitation(body: TokenOnly, user: SessionUser, db: Db):
    row = _invitation(db, body.token)
    if row.email != user.email:
        raise Forbidden(f"This invitation was sent to {row.email}. Sign in with that address.", code="wrong_account")
    member = db.scalar(select(Membership).where(Membership.organization_id == row.organization_id,
                                                Membership.user_id == user.id))
    if member is None:
        member = Membership(organization_id=row.organization_id, user_id=user.id, created_by_id=row.created_by_id,
                            role_id=row.role_id)
        db.add(member)
    member.role_id, member.is_active, member.deleted_at = row.role_id, True, None
    row.accepted_at = dt.datetime.now(dt.UTC)
    db.flush()
    db.add(AuditLog(organization_id=row.organization_id, actor_id=user.id, action="joined", entity_type="memberships",
                    entity_id=member.id, label=user.name, changes={"role_id": [None, str(row.role_id)]}))
    db.commit()
    return reply({"organization_id": row.organization_id, "permissions": sorted(role_permissions(db, row.role_id))})
