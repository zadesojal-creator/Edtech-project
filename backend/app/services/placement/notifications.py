"""Reusable In-App Notification & Honest Optional Email Delivery Service."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from sqlalchemy.orm import Session

from app.models.drive_management_models import Notification, NotificationDeliveryLog
from app.models.entities import User


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
    Never claims email was sent unless an actual SMTP/email provider is configured and succeeds.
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
        smtp_host = os.environ.get("SMTP_HOST", "").strip()
        if not smtp_host:
            db.add(
                NotificationDeliveryLog(
                    notification_id=notif.id,
                    channel="EMAIL",
                    status="SKIPPED_NO_PROVIDER",
                    provider_detail="No SMTP/email provider configured; email not claimed sent.",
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
