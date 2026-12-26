"""Outbound e-mail and webhooks, delivered from database outboxes by ``python -m wanger.worker``."""

import datetime as dt
import ipaddress
import json
import logging
import smtplib
import socket
import uuid
from email.message import EmailMessage
from urllib.parse import urlsplit

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, Invalid
from ..core.security import decrypt, sign
from ..models import OutboundEmail, Webhook, WebhookDelivery

log = logging.getLogger("wanger.outbound")
MAX_ATTEMPTS = 8


def queue_email(db: Session, recipient: str, subject: str, body: str) -> None:
    db.add(OutboundEmail(id=uuid.uuid4(), recipient=recipient, subject=subject, body=body, status="pending",
                         attempts=0))


def send_emails(db: Session, limit: int = 50) -> int:
    """Without SMTP settings mail stays queued; it is never reported as sent."""
    s = get_settings()
    if not s.smtp_host:
        return 0
    rows = list(db.scalars(select(OutboundEmail).where(
        OutboundEmail.status == "pending").order_by(OutboundEmail.created_at).limit(limit).with_for_update(
        skip_locked=True)))
    for mail in rows:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, mail.recipient, mail.subject
        msg.set_content(mail.body)
        mail.attempts += 1
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                if s.smtp_username:
                    smtp.starttls()
                    smtp.login(s.smtp_username, s.smtp_password or "")
                smtp.send_message(msg)
            # Message bodies contain single-use links, so they are not kept once sent.
            mail.status, mail.body, mail.last_error = "sent", "(sent)", None
        except (OSError, smtplib.SMTPException) as exc:
            mail.last_error = type(exc).__name__
            if mail.attempts >= MAX_ATTEMPTS:
                mail.status = "failed"
    db.commit()
    return len(rows)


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
    now = dt.datetime.now(dt.UTC)
    rows = db.execute(
        select(WebhookDelivery, Webhook).join(Webhook, Webhook.id == WebhookDelivery.webhook_id)
        .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now,
               or_(Webhook.is_active, Webhook.deleted_at.is_not(None)))
        .order_by(WebhookDelivery.next_attempt_at).limit(limit)
        .with_for_update(skip_locked=True, of=WebhookDelivery)).all()
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        for delivery, hook in rows:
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
                delivery.next_attempt_at = now + dt.timedelta(seconds=30 * 4 ** (delivery.attempts - 1))
    db.commit()
    return len(rows)
