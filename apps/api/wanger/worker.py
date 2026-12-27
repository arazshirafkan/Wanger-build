"""Background worker: ``python -m wanger.worker``. Safe to run several at once (rows are claimed with SKIP LOCKED)."""

import datetime as dt
import logging
import signal
import tempfile
import threading
from pathlib import Path

from sqlalchemy import delete, or_, select

from .core.db import new_session, set_system
from .core.logs import configure_logging
from .models import (
    AuthToken,
    Notification,
    Organization,
    OutboundEmail,
    SecurityEvent,
    SyncOperation,
    UserSession,
    WebhookDelivery,
)
from .services.outbound import send_emails, send_webhooks

log = logging.getLogger("wanger.worker")
ALIVE = Path(tempfile.gettempdir()) / "wanger-worker-alive"  # touched every round, read by the container health check


def clean_up() -> None:
    """Remove expired credentials, and apply each organization's optional retention period to transient data."""
    now = dt.datetime.now(dt.UTC)
    with new_session() as db:
        set_system(db)
        month = now - dt.timedelta(days=30)
        db.execute(delete(UserSession).where(or_(UserSession.expires_at < month, UserSession.revoked_at < month)))
        db.execute(delete(AuthToken).where(AuthToken.expires_at < month))
        db.execute(delete(SecurityEvent).where(SecurityEvent.created_at < now - dt.timedelta(days=400)))
        # The outboxes hold copies; what happened is in the audit log.
        for box in (OutboundEmail, WebhookDelivery):
            db.execute(delete(box).where(box.status != "pending", box.updated_at < month))
        for org_id, days in db.execute(select(Organization.id, Organization.data_retention_days).where(
                Organization.data_retention_days.is_not(None))).all():
            cutoff = now - dt.timedelta(days=days or 0)
            db.execute(delete(Notification).where(Notification.organization_id == org_id,
                                                  Notification.created_at < cutoff))
            db.execute(delete(SyncOperation).where(SyncOperation.organization_id == org_id,
                                                   SyncOperation.created_at < cutoff))
        db.commit()


def tick() -> int:
    done = 0
    for job in (send_webhooks, send_emails):
        with new_session() as db:
            set_system(db)
            try:
                done += job(db)
            except Exception:
                db.rollback()
                log.exception("job failed", extra={"job": job.__name__})
    return done


def main() -> None:
    configure_logging()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    log.info("worker started")
    last_clean = dt.datetime.min.replace(tzinfo=dt.UTC)
    while not stop.is_set():
        if dt.datetime.now(dt.UTC) - last_clean > dt.timedelta(hours=6):
            last_clean = dt.datetime.now(dt.UTC)
            try:
                clean_up()
            except Exception:
                log.exception("job failed", extra={"job": "clean_up"})
        ALIVE.touch()
        stop.wait(0.2 if tick() else 3)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
