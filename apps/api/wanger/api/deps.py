import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.responses import Response
from pydantic_core import to_json
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.context import Ctx, org_context, project_context
from ..core.db import get_db, set_actor, set_tenant
from ..core.errors import Forbidden, Unauthenticated
from ..core.logs import request_id
from ..core.ratelimit import limit
from ..core.security import digest
from ..models import ApiToken, User, UserSession

Db = Annotated[Session, Depends(get_db)]
SAFE = {"GET", "HEAD", "OPTIONS"}


def reply(data: Any, status: int = 200) -> Response:
    """Serialise directly; Decimals become strings so clients never see binary floating point."""
    return Response(to_json(data), status, media_type="application/json")


def client_ip(request: Request) -> str:
    hops = get_settings().trusted_proxy_hops
    forwarded = request.headers.get("x-forwarded-for", "").split(",")
    if hops and len(forwarded) >= hops and forwarded[-hops].strip():
        return forwarded[-hops].strip()
    return request.client.host if request.client else "unknown"


def check_csrf(request: Request) -> None:
    """Cookie-authenticated writes need a custom header (which forces a CORS preflight) and a known origin."""
    s, origin = get_settings(), request.headers.get("origin")
    if request.headers.get("x-wanger-client") is None:
        raise Forbidden("Missing X-Wanger-Client header", code="csrf")
    if origin and origin not in {*s.allowed_origins, s.public_url.rstrip("/")}:
        raise Forbidden("Requests from this origin are not allowed", code="csrf")


def current_user(request: Request, db: Db) -> User:
    now = dt.datetime.now(dt.UTC)
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        set_actor(db, token_hash=digest(auth[7:]))
        token = db.scalar(select(ApiToken).where(ApiToken.token_hash == digest(auth[7:]), ApiToken.revoked_at.is_(None),
                                                 ApiToken.deleted_at.is_(None)))
        if token is None or (token.expires_at and token.expires_at < now):
            raise Unauthenticated("The API token is not valid")
        if token.read_only and request.method not in SAFE:
            raise Forbidden("This API token is read-only")
        set_tenant(db, token.organization_id)
        limit(f"token:{token.id}", get_settings().api_requests_per_minute)
        if token.last_used_at is None or now - token.last_used_at > dt.timedelta(minutes=5):
            token.last_used_at = now
            db.commit()
        request.state.token_org = token.organization_id
        user = db.get(User, token.user_id)
    else:
        raw = request.cookies.get(get_settings().cookie_name)
        session = db.scalar(select(UserSession).where(UserSession.token_hash == digest(raw))) if raw else None
        idle = dt.timedelta(hours=get_settings().session_idle_hours)
        if session is None or session.revoked_at or session.expires_at < now or now - session.last_seen_at > idle:
            raise Unauthenticated("Sign in to continue")
        if request.method not in SAFE:
            check_csrf(request)
        limit(f"user:{session.user_id}", get_settings().api_requests_per_minute)
        if now - session.last_seen_at > dt.timedelta(minutes=5):
            session.last_seen_at = now
            db.commit()
        request.state.session_id = session.id
        user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise Unauthenticated("This account is not active")
    set_actor(db, user_id=user.id)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def session_user(request: Request, user: CurrentUser) -> User:
    """For account administration: API tokens must not manage sessions, tokens or organizations."""
    if getattr(request.state, "token_org", None):
        raise Forbidden("This needs an interactive sign-in, not an API token")
    return user


SessionUser = Annotated[User, Depends(session_user)]


def get_org(org_id: uuid.UUID, request: Request, user: CurrentUser, db: Db) -> Ctx:
    bound = getattr(request.state, "token_org", None)
    if bound and bound != org_id:
        raise Forbidden("This API token belongs to another organization")
    set_tenant(db, org_id)
    return org_context(db, user, org_id, request_id=request_id.get())


OrgCtx = Annotated[Ctx, Depends(get_org)]


def get_project(project_id: uuid.UUID, ctx: OrgCtx) -> Ctx:
    return project_context(ctx, project_id)


ProjectCtx = Annotated[Ctx, Depends(get_project)]
