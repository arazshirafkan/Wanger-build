"""Database session with tenant context.

Every tenant-owned table has a PostgreSQL row-level-security policy comparing ``organization_id``
with the transaction setting ``app.org_id``. ``set_tenant`` stores the organization on the session and
an ``after_begin`` hook re-applies it to every new transaction, so a query that forgets its tenant
filter returns nothing instead of another customer's data.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from functools import lru_cache
from weakref import WeakKeyDictionary

import anyio
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from .config import get_settings
from .errors import Busy


@lru_cache
def get_engine() -> Engine:
    size = get_settings().database_pool
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=size // 2, max_overflow=size - size // 2)


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False, autoflush=False)


def _apply(session: Session, connection) -> None:
    connection.execute(
        text("select set_config('app.org_id', :org, true), set_config('app.system', :sys, true), "
             "set_config('app.user_id', :user, true), set_config('app.token_hash', :token, true)"),
        {"org": str(session.info.get("org_id") or ""), "sys": "on" if session.info.get("system") else "off",
         "user": str(session.info.get("user_id") or ""), "token": session.info.get("token_hash") or ""},
    )


@event.listens_for(Session, "after_begin")
def _after_begin(session: Session, transaction, connection) -> None:
    if not transaction.nested:
        _apply(session, connection)


def set_tenant(session: Session, org_id: uuid.UUID | None) -> None:
    session.info["org_id"] = org_id
    session.info.pop("system", None)
    if session.in_transaction():
        _apply(session, session.connection())


def set_actor(session: Session, *, user_id: uuid.UUID | None = None, token_hash: str | None = None) -> None:
    """Before an organization is known: whose memberships, or which invitation or API token, may be read."""
    session.info.update(user_id=user_id or session.info.get("user_id"), token_hash=token_hash)
    if session.in_transaction():
        _apply(session, session.connection())


def set_system(session: Session) -> None:
    """Background workers only: allows cross-tenant reads needed to pick up queued work."""
    session.info["org_id"] = None
    session.info["system"] = True
    if session.in_transaction():
        _apply(session, session.connection())


def new_session() -> Session:
    return _factory()()


_slots: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()
WAIT_SECONDS = 15


async def get_db() -> AsyncIterator[Session]:
    """A session for one request, once a database connection is certain to be free for it.

    Requests wait here, before they occupy a thread. Otherwise, under load, some requests hold a connection and wait for
    a thread while all threads wait for a connection, and the whole process stands still until those waits time out.
    Two connections stay outside the count, for the health check and the metrics.
    """
    slots = _slots.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(get_settings().database_pool - 2))
    try:
        await asyncio.wait_for(slots.acquire(), WAIT_SECONDS)
    except TimeoutError:
        raise Busy("The server is very busy. Try again in a moment.") from None
    try:
        session = new_session()
        try:
            yield session
        finally:
            with anyio.CancelScope(shield=True):  # give the connection back even if the browser has gone
                await run_in_threadpool(session.close)
    finally:
        slots.release()
