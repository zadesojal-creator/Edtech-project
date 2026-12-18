from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. tnp_admin_profiles
class TnpAdminProfile(Base):
    __tablename__ = "tnp_admin_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    can_manage_students: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    can_manage_drives: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    can_override_eligibility: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    can_send_announcements: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    can_export_reports: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    preferences_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 2. tnp_admin_activity_logs
class TnpAdminActivityLog(Base):
    __tablename__ = "tnp_admin_activity_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    previous_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. tnp_student_remarks
class TnpStudentRemark(Base):
    __tablename__ = "tnp_student_remarks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    remark_type: Mapped[str] = mapped_column(String(48), default="ADMIN_REMARK", nullable=False)
    # ADMIN_REMARK | MISSING_INFO_REQUEST | VERIFICATION_REQUEST
    visibility: Mapped[str] = mapped_column(String(32), default="TNP_ONLY", nullable=False)
    # TNP_ONLY | STUDENT_VISIBLE
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. tnp_announcements
class TnpAnnouncement(Base):
    __tablename__ = "tnp_announcements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sender_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(String(48), nullable=False)
    # ALL_STUDENTS | BATCH | BRANCH | DRIVE_ELIGIBLE | INCOMPLETE_PROFILE | PENDING_ASSESSMENT | INTERVIEW_SELECTED
    target_criteria: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recipient_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    delivered_in_app_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    email_status_summary: Mapped[str] = mapped_column(String(120), default="SKIPPED_NO_PROVIDER", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 5. tnp_announcement_recipients
class TnpAnnouncementRecipient(Base):
    __tablename__ = "tnp_announcement_recipients"
    __table_args__ = (
        UniqueConstraint("announcement_id", "student_id", name="uq_tnp_announcement_student"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    announcement_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tnp_announcements.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notification_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    in_app_status: Mapped[str] = mapped_column(String(32), default="DELIVERED", nullable=False)
    email_status: Mapped[str] = mapped_column(String(32), default="SKIPPED_NO_PROVIDER", nullable=False)


# 6. mock_drive_campaigns (strictly isolated from official placement drives & outcomes)
class MockDriveCampaign(Base):
    __tablename__ = "mock_drive_campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    target_role: Mapped[str] = mapped_column(String(200), nullable=False)
    company_simulation_label: Mapped[str] = mapped_column(String(200), default="Mock Practice Drive", nullable=False)
    required_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    eligible_batches: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    eligible_branches: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    include_aptitude: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    include_coding: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    include_interview: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 7. mock_drive_participants
class MockDriveParticipant(Base):
    __tablename__ = "mock_drive_participants"
    __table_args__ = (
        UniqueConstraint("campaign_id", "student_id", name="uq_mock_drive_student"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mock_drive_campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    aptitude_attempt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    coding_attempt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    interview_attempt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    participation_status: Mapped[str] = mapped_column(String(32), default="ASSIGNED", nullable=False)
    interviewer_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    mock_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. tnp_report_exports
class TnpReportExport(Base):
    __tablename__ = "tnp_report_exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    report_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    filters_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    metric_definitions: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    report_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="COMPLETED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
