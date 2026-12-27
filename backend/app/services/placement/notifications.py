"""Reusable In-App Notification & Real SMTP Email Delivery Service."""
from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage
import smtplib
import ssl
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.drive_management_models import Notification, NotificationDeliveryLog
from app.models.entities import User


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def is_smtp_configured() -> bool:
    settings = get_settings()
    return bool(settings.SMTP_HOST.strip() and (settings.SMTP_FROM_EMAIL.strip() or settings.SMTP_USERNAME.strip()))


def send_smtp_email(
    *,
    to_email: str,
    subject: str,
    body_text: str,
) -> tuple[bool, str]:
    """Send a real email via configured SMTP settings. Returns (success, detail)."""
    settings = get_settings()
    host = settings.SMTP_HOST.strip()
    sender = (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME).strip()
    if not host or not sender:
        return False, "SMTP_HOST or SMTP_FROM_EMAIL not configured."
    if not to_email or "@" not in to_email:
        return False, "Recipient has no valid email address."

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject[:240]
    msg.set_content(body_text)

    timeout = max(2.0, float(settings.SMTP_TIMEOUT_SECONDS))
    try:
        if settings.SMTP_USE_SSL:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, int(settings.SMTP_PORT), timeout=timeout, context=context) as server:
                if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, int(settings.SMTP_PORT), timeout=timeout) as server:
                server.ehlo()
                if settings.SMTP_USE_TLS:
                    context = ssl.create_default_context()
                    server.starttls(context=context)
                    server.ehlo()
                if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        return True, f"Delivered via SMTP ({host}:{settings.SMTP_PORT})."
    except Exception as exc:
        return False, f"SMTP delivery failed ({type(exc).__name__}): {exc}"


def dispatch_notification(
    db: Session,
    *,
    institution_id: str,
    recipient_user_id: str,
    event_type: str,
    title: str,
    message: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedup_key: str | None = None,
    send_email_if_configured: bool = True,
) -> Notification | None:
    """
    Create an idempotent in-app Notification and log explicit delivery channels.
    Sends real email via SMTP when SMTP_HOST and sender address are configured;
    otherwise honestly records SKIPPED_NO_PROVIDER.
    """
    if dedup_key:
        existing = db.query(Notification).filter(Notification.dedup_key == dedup_key).first()
        if existing:
            return existing

    notif = Notification(
        institution_id=institution_id,
        recipient_user_id=recipient_user_id,
        event_type=event_type,
        title=title[:240],
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        dedup_key=dedup_key,
    )
    db.add(notif)
    db.flush()

    db.add(
        NotificationDeliveryLog(
            notification_id=notif.id,
            channel="IN_APP",
            status="DELIVERED",
            provider_detail="Persisted in database for in-app notification center.",
        )
    )

    if send_email_if_configured:
        if not is_smtp_configured():
            db.add(
                NotificationDeliveryLog(
                    notification_id=notif.id,
                    channel="EMAIL",
                    status="SKIPPED_NO_PROVIDER",
                    provider_detail="No SMTP/email provider configured; email not claimed sent.",
                )
            )
        else:
            recipient = db.query(User).filter(User.id == recipient_user_id).first()
            to_addr = recipient.email if recipient else ""
            ok, detail = send_smtp_email(
                to_email=to_addr,
                subject=title,
                body_text=message,
            )
            db.add(
                NotificationDeliveryLog(
                    notification_id=notif.id,
                    channel="EMAIL",
                    status="DELIVERED" if ok else "FAILED",
                    provider_detail=detail[:500],
                )
            )

    db.flush()
    return notif


def notify_cohort_students(
    db: Session,
    *,
    institution_id: str,
    event_type: str,
    title: str,
    message: str,
    entity_type: str,
    entity_id: str,
) -> int:
    students = (
        db.query(User)
        .filter(
            User.institution_id == institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        .all()
    )
    sent = 0
    for st in students:
        key = f"{event_type}:{entity_id}:{st.id}"
        n = dispatch_notification(
            db,
            institution_id=institution_id,
            recipient_user_id=st.id,
            event_type=event_type,
            title=title,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            dedup_key=key,
        )
        if n:
            sent += 1
    return sent
