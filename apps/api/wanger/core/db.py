"""Database session with tenant context.

Every tenant-owned table has a PostgreSQL row-level-security policy comparing ``organization_id``
with the transaction setting ``app.org_id``. ``set_tenant`` stores the organization on the session and
an ``after_begin`` hook re-applies it to every new transaction, so a query that forgets its tenant
filter returns nothing instead of another customer's data.
"""

import uuid
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=20)


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False, autoflush=False)


def _apply(session: Session, connection) -> None:
    connection.execute(
        text("select set_config('app.org_id', :org, true), set_config('app.system', :sys, true)"),
        {"org": str(session.info.get("org_id") or ""), "sys": "on" if session.info.get("system") else "off"},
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


def set_system(session: Session) -> None:
    """Background workers only: allows cross-tenant reads needed to pick up queued work."""
    session.info["org_id"] = None
    session.info["system"] = True
    if session.in_transaction():
        _apply(session, session.connection())


def new_session() -> Session:
    return _factory()()


def get_db() -> Iterator[Session]:
    session = new_session()
    try:
        yield session
    finally:
        session.close()
