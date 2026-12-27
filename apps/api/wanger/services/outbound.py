"""Outbound e-mail and webhooks, delivered from database outboxes by ``python -m wanger.worker``."""

import datetime as dt
import ipaddress
import json
import logging
import smtplib
import socket
import ssl
import uuid
from email.message import EmailMessage
from email.utils import format_datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, Invalid
from ..core.security import decrypt, sign
from ..models import OutboundEmail, Webhook, WebhookDelivery

log = logging.getLogger("wanger.outbound")
MAX_ATTEMPTS = 8
PAUSE = dt.timedelta(minutes=2)


def _next_attempt(attempts: int) -> dt.datetime:
    """30 seconds, 2 minutes, 8 minutes … about 4.5 days after the first of eight attempts."""
    return dt.datetime.now(dt.UTC) + dt.timedelta(seconds=30 * 4 ** (attempts - 1))


def queue_email(db: Session, recipient: str, subject: str, body: str) -> None:
    db.add(OutboundEmail(id=uuid.uuid4(), recipient=recipient, subject=subject, body=body, status="pending",
                         attempts=0, next_attempt_at=dt.datetime.now(dt.UTC)))


def _smtp() -> smtplib.SMTP:
    s = get_settings()
    assert s.smtp_host
    # Without an explicit context smtplib accepts any certificate, so anyone on the way could read the password.
    trusted = ssl.create_default_context()
    if s.smtp_security == "tls":
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=15, context=trusted)
    else:
        smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15)
        if s.smtp_security == "starttls":
            smtp.starttls(context=trusted)
    if s.smtp_username:
        smtp.login(s.smtp_username, s.smtp_password or "")
    return smtp


def send_emails(db: Session, limit: int = 50) -> int:
    """Without SMTP settings mail stays queued; it is never reported as sent.

    Each message is committed on its own, so a crash repeats at most one.
    """
    s = get_settings()
    if not s.smtp_host:
        return 0
    for done in range(limit):
        mail = db.scalar(select(OutboundEmail).where(
            OutboundEmail.status == "pending", OutboundEmail.next_attempt_at <= dt.datetime.now(dt.UTC))
            .order_by(OutboundEmail.next_attempt_at).limit(1).with_for_update(skip_locked=True))
        if mail is None:
            db.rollback()
            return done
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, mail.recipient, mail.subject
        msg["Message-ID"], msg["Date"] = f"<{mail.id}@wanger-build>", format_datetime(dt.datetime.now(dt.UTC))
        msg.set_content(mail.body)
        mail.attempts += 1
        try:
            with _smtp() as smtp:
                smtp.send_message(msg)
            # Message bodies contain single-use links, so they are not kept once sent.
            mail.status, mail.body, mail.last_error = "sent", "(sent)", None
        except (OSError, smtplib.SMTPException) as exc:
            mail.last_error = type(exc).__name__
            mail.next_attempt_at = _next_attempt(mail.attempts)
            if mail.attempts >= MAX_ATTEMPTS:
                mail.status, mail.body = "failed", "(not sent)"
            log.warning("e-mail not sent", extra={"email": str(mail.id), "attempts": mail.attempts, "reason": mail.last_error})
        db.commit()
    return limit


def check_target(url: str) -> tuple[str, str]:
    """Resolve a webhook URL and refuse private addresses. Returns (hostname, address to connect to)."""
    s = get_settings()
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and s.webhook_allow_private_networks):
        raise Invalid("Webhook addresses must use https")
    if not parts.hostname or parts.username or parts.password:
        raise Invalid("Enter a webhook address without a user name or password")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Invalid("That webhook host cannot be found") from None
    addresses = [str(i[4][0]) for i in infos]
    if not s.webhook_allow_private_networks and any(
            not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise Invalid("Webhook addresses must be on the public internet")
    return parts.hostname, addresses[0]


def _deliver(hook: Webhook, delivery: WebhookDelivery, client: httpx.Client) -> None:
    host, address = check_target(hook.url)
    body = json.dumps({"delivery_id": str(delivery.id), **delivery.payload}, separators=(",", ":")).encode()
    stamp = str(int(dt.datetime.now(dt.UTC).timestamp()))
    # Connect to the address that was checked, so DNS cannot change between the check and the request.
    url = httpx.URL(hook.url)
    target = url.copy_with(host=address)
    host_header = host if url.port is None else f"{host}:{url.port}"
    response = client.post(target, content=body, extensions={"sni_hostname": host}, headers={
        "Host": host_header, "Content-Type": "application/json", "User-Agent": "WangerBuild-Webhooks/1",
        "Wanger-Event": delivery.event, "Wanger-Delivery": str(delivery.id), "Wanger-Timestamp": stamp,
        "Wanger-Signature": f"v1={sign(decrypt(hook.secret_encrypted), body, stamp)}"})
    delivery.response_status = response.status_code
    if not response.is_success:
        raise httpx.HTTPError(f"HTTP {response.status_code}")


def send_webhooks(db: Session, limit: int = 50) -> int:
    """One transaction per delivery: a slow receiver holds only its own row, and a crash repeats at most one.

    A receiver that does not answer costs ten seconds. Its other messages then wait two minutes, so that one dead address
    cannot hold up every other organization.
    """
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        for done in range(limit):
            row = db.execute(
                select(WebhookDelivery, Webhook).join(Webhook, Webhook.id == WebhookDelivery.webhook_id)
                .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= dt.datetime.now(dt.UTC),
                       or_(Webhook.is_active, Webhook.deleted_at.is_not(None)))
                .order_by(WebhookDelivery.next_attempt_at).limit(1)
                .with_for_update(skip_locked=True, of=WebhookDelivery)).first()
            if row is None:
                db.rollback()
                return done
            delivery, hook = row
            delivery.attempts += 1
            try:
                if hook.deleted_at is not None:
                    raise AppError("Webhook was deleted", code="gone")
                _deliver(hook, delivery, client)
                delivery.status, delivery.last_error = "delivered", None
            except (httpx.HTTPError, AppError, OSError) as exc:
                delivery.last_error = str(exc)[:500] or type(exc).__name__
                if delivery.attempts >= MAX_ATTEMPTS or hook.deleted_at is not None:
                    delivery.status = "failed"
                delivery.next_attempt_at = _next_attempt(delivery.attempts)
                if isinstance(exc, httpx.TransportError):
                    now = dt.datetime.now(dt.UTC)
                    rest = select(WebhookDelivery.id).where(
                        WebhookDelivery.webhook_id == hook.id, WebhookDelivery.status == "pending",
                        WebhookDelivery.id != delivery.id, WebhookDelivery.next_attempt_at < now + PAUSE)
                    db.execute(update(WebhookDelivery).where(WebhookDelivery.id.in_(rest.with_for_update(skip_locked=True)))
                               .values(next_attempt_at=now + PAUSE).execution_options(synchronize_session=False))
            db.commit()
    return limit
