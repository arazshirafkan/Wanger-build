"""The background worker: outgoing mail, retries, and what is deleted when."""

import datetime as dt
import socketserver
import threading
import uuid

import httpx
import pytest
from sqlalchemy import func, select, update

from wanger import worker
from wanger.core import metrics
from wanger.core.db import new_session, set_system
from wanger.models import Notification, OutboundEmail, SecurityEvent, WebhookDelivery
from wanger.services import outbound

from .conftest import World


class MailServer(socketserver.StreamRequestHandler):
    """Just enough SMTP to receive one message."""

    def handle(self):
        def say(line):
            self.wfile.write(line.encode() + b"\r\n")
        say("220 test")
        while line := self.rfile.readline().decode().strip():
            verb = line[:4].upper()
            if verb == "DATA":
                say("354 go")
                body = []
                while (part := self.rfile.readline()) != b".\r\n":
                    body.append(part)
                self.server.inbox.append(b"".join(body).decode())  # type: ignore[attr-defined]
            if verb == "QUIT":
                say("221 bye")
                return
            say("250 ok")


@pytest.fixture
def mail(settings):
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), MailServer)
    server.inbox = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings.smtp_host, settings.smtp_port, settings.smtp_security = "127.0.0.1", server.server_address[1], "none"
    yield server
    server.shutdown()


@pytest.fixture
def outbox(database):
    with new_session() as db:
        set_system(db)
        db.execute(update(OutboundEmail).values(status="sent"))
        db.commit()
        address = f"{uuid.uuid4().hex[:8]}@example.com"
        outbound.queue_email(db, address, "Reset", "https://build.example/reset#secret")
        db.commit()
        yield db, lambda: db.scalar(select(OutboundEmail).where(OutboundEmail.recipient == address)
                                    .execution_options(populate_existing=True))


def test_mail_is_sent_once_and_its_link_is_forgotten(mail, outbox):
    _, row = outbox
    assert worker.tick() >= 1
    worker.tick()
    assert len(mail.inbox) == 1 and "reset#secret" in mail.inbox[0]
    assert (row().status, row().body) == ("sent", "(sent)")


def test_a_mail_server_that_is_down_for_a_while_loses_nothing(mail, outbox, settings):
    """All eight attempts used to be spent within half a minute."""
    db, row = outbox
    port, settings.smtp_port = settings.smtp_port, 1
    for _ in range(12):
        worker.tick()
    assert (row().status, row().attempts) == ("pending", 1)
    settings.smtp_port = port
    db.execute(update(OutboundEmail).where(OutboundEmail.id == row().id).values(next_attempt_at=dt.datetime.now(dt.UTC)))
    db.commit()
    worker.tick()
    assert row().status == "sent" and len(mail.inbox) == 1


def test_only_mail_that_is_due_counts_as_a_stuck_queue(mail, outbox, settings):
    """The alert on this number would otherwise ring for every receiver that is down, and forever without a mail server."""
    db, row = outbox

    def overdue(minutes):
        db.execute(update(OutboundEmail).where(OutboundEmail.id == row().id)
                   .values(next_attempt_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes)))
        db.commit()
        line = next(x for x in metrics.render().decode().splitlines() if x.startswith('wanger_queue_overdue_seconds{queue="emails"}'))
        return float(line.split()[1])
    assert overdue(-60) == 0 and overdue(60) >= 3600
    settings.smtp_host = None
    assert overdue(60) == 0


def test_a_mail_server_without_encryption_never_sees_the_message(mail, outbox, settings):
    _, row = outbox
    settings.smtp_security, settings.smtp_username, settings.smtp_password = "starttls", "user", "password"
    worker.tick()
    assert mail.inbox == [] and row().status == "pending" and row().last_error


def test_giving_up_removes_the_link(outbox, settings):
    db, row = outbox
    settings.smtp_host, settings.smtp_port, settings.smtp_security = "127.0.0.1", 1, "none"
    db.execute(update(OutboundEmail).where(OutboundEmail.id == row().id).values(attempts=outbound.MAX_ATTEMPTS - 1))
    db.commit()
    worker.tick()
    assert (row().status, row().body) == ("failed", "(not sent)")


def test_a_dead_webhook_does_not_hold_up_other_organizations(settings, monkeypatch):
    settings.webhook_allow_private_networks = True
    dead, fine = World(), World()
    calls = []

    def deliver(hook, delivery, client):
        calls.append(str(hook.organization_id))
        if str(hook.organization_id) == dead.owner.org:
            raise httpx.ConnectTimeout("no answer")
    monkeypatch.setattr(outbound, "_deliver", deliver)
    with new_session() as db:
        set_system(db)
        db.execute(update(WebhookDelivery).values(status="failed"))  # what other tests left behind
        db.commit()
    for w in (dead, fine):
        w.owner.o("POST", "/webhooks", {"url": "http://127.0.0.1:9/hook", "events": ["tasks.created"]}, 201)
        for n in range(5):
            w.owner.new("tasks", title=f"{n}")
    worker.tick()
    assert calls.count(dead.owner.org) == 1 and calls.count(fine.owner.org) == 5
    with new_session() as db:  # nothing is lost, and waiting does not count as an attempt
        set_system(db)
        rows = db.execute(select(WebhookDelivery.status, WebhookDelivery.attempts).where(
            WebhookDelivery.organization_id == uuid.UUID(dead.owner.org))).all()
        assert sorted(rows) == [("pending", 0)] * 4 + [("pending", 1)]


def test_clean_up_deletes_old_copies_and_respects_each_retention_period():
    strict, relaxed = World(), World()
    old = dt.datetime.now(dt.UTC) - dt.timedelta(days=60)
    for w in (strict, relaxed):
        w.owner.o("POST", "/webhooks", {"url": "https://example.com/hook", "events": ["*"]}, 201)
        w.owner.new("tasks", title="x", assignee_id=w.join("site_manager").user_id)
    current = strict.owner.o("GET", "")
    strict.owner.o("PATCH", "", {"version": current["version"], "data_retention_days": 30})
    with new_session() as db:
        set_system(db)

        def count(model, w):
            return db.scalar(select(func.count()).select_from(model).where(model.organization_id == uuid.UUID(w.owner.org)))
        for model in (Notification, WebhookDelivery):
            db.execute(update(model).values(created_at=old))
        db.execute(update(WebhookDelivery).where(WebhookDelivery.organization_id == uuid.UUID(relaxed.owner.org))
                   .values(status="delivered", updated_at=old))
        db.execute(update(WebhookDelivery).where(WebhookDelivery.organization_id == uuid.UUID(strict.owner.org)).values(updated_at=old))
        db.commit()
        events = db.scalar(select(func.count()).select_from(SecurityEvent))
        assert count(Notification, strict) and count(Notification, relaxed)
        db.rollback()
        worker.clean_up()
        assert count(Notification, strict) == 0 and count(Notification, relaxed) > 0
        assert count(WebhookDelivery, strict) > 0  # still waiting to be delivered
        assert count(WebhookDelivery, relaxed) == 0
        assert db.scalar(select(func.count()).select_from(SecurityEvent)) == events
