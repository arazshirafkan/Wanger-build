import datetime as dt
import uuid

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select, update

from ..core.config import get_settings
from ..core.context import role_permissions
from ..core.errors import Conflict, Forbidden, Invalid, NotFound, Unauthenticated
from ..core.ratelimit import limit
from ..core.security import check_password_strength, digest, hash_password, new_token, verify_password
from ..models import AuthToken, Invitation, Membership, Organization, Role, User, UserSession
from ..services.outbound import queue_email
from .deps import Db, SessionUser, check_csrf, client_ip, reply

router = APIRouter(prefix="/auth", tags=["Account"])


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Register(In):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str
    locale: str = Field("en", max_length=12)


class Login(In):
    email: EmailStr
    password: str


class EmailOnly(In):
    email: EmailStr


class TokenOnly(In):
    token: str = Field(max_length=200)


class Reset(TokenOnly):
    password: str


class Profile(In):
    name: str | None = Field(None, min_length=1, max_length=120)
    locale: str | None = Field(None, max_length=12)
    timezone: str | None = Field(None, max_length=64)
    preferences: dict | None = None


class ChangePassword(In):
    current_password: str
    new_password: str


def _throttle(request: Request, email: str = "") -> None:
    top = get_settings().auth_attempts_per_minute
    limit(f"auth-ip:{client_ip(request)}", top * 3)
    if email:
        limit(f"auth:{client_ip(request)}:{email.lower()}", top)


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
    queue_email(db, user.email, "Confirm your e-mail address",
                f"Hello {user.name},\n\nConfirm your address for Wanger Build:\n{link}\n\nThe link works for 48 hours.")


def me_payload(db: Db, user: User) -> dict:
    rows = db.execute(
        select(Organization, Role).join(Membership, Membership.organization_id == Organization.id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.user_id == user.id, Membership.is_active, Membership.deleted_at.is_(None))
        .order_by(Organization.name)).all()
    return {
        "user": {"id": user.id, "email": user.email, "name": user.name, "locale": user.locale,
                 "timezone": user.timezone, "preferences": user.preferences,
                 "email_verified": user.email_verified_at is not None},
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
    if not verify_password(body.password, user.password_hash if user else None) or not user or not user.is_active:
        raise Unauthenticated("The e-mail or password is not correct", code="bad_credentials")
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
    db.execute(update(UserSession).where(
        UserSession.user_id == user.id, UserSession.id != request.state.session_id, UserSession.revoked_at.is_(None)
    ).values(revoked_at=dt.datetime.now(dt.UTC)))
    db.commit()


@router.post("/forgot-password", status_code=202)
def forgot_password(body: EmailOnly, request: Request, db: Db):
    """Always answers the same way, so it cannot be used to find out who has an account."""
    check_csrf(request)
    _throttle(request, body.email)
    user = db.scalar(select(User).where(User.email == body.email.lower(), User.is_active))
    if user:
        link = f"{get_settings().public_url}/reset-password#{_issue(db, user, 'reset_password', 1)}"
        queue_email(db, user.email, "Reset your password",
                    f"Hello {user.name},\n\nChoose a new password:\n{link}\n\nThe link works for one hour. "
                    "If you did not ask for this, ignore this message.")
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
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
               .values(revoked_at=dt.datetime.now(dt.UTC)))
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
    row = db.scalar(select(Invitation).where(Invitation.token_hash == digest(token)))
    if row is None or row.revoked_at or row.accepted_at or row.expires_at < dt.datetime.now(dt.UTC):
        raise Invalid("This invitation has expired or was already used. Ask for a new one.", code="token_invalid")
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
    db.commit()
    return reply({"organization_id": row.organization_id, "permissions": sorted(role_permissions(db, row.role_id))})
