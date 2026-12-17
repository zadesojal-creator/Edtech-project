from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. recruiter_saved_searches
class RecruiterSavedSearch(Base):
    __tablename__ = "recruiter_saved_searches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recruiter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    filters_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. recruiter_candidate_views (privacy & access audit trail)
class RecruiterCandidateView(Base):
    __tablename__ = "recruiter_candidate_views"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recruiter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="SET NULL"), nullable=True
    )
    viewed_sections: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. candidate_comparison_sessions
class CandidateComparisonSession(Base):
    __tablename__ = "candidate_comparison_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recruiter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    weights_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    comparison_result_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. recruiter_feedback
class RecruiterFeedback(Base):
    __tablename__ = "recruiter_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("interview_schedules.id", ondelete="SET NULL"), nullable=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recruiter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    interview_stage: Mapped[str] = mapped_column(String(120), nullable=False)
    rubric_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    scores_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    overall_recommendation: Mapped[str] = mapped_column(String(32), nullable=False)
    # STRONG_HIRE | HIRE | HOLD | NO_HIRE
    strengths: Mapped[str | None] = mapped_column(Text, nullable=True)
    improvement_areas: Mapped[str | None] = mapped_column(Text, nullable=True)
    interview_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    visible_to_student: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 5. recruiter_feedback_versions
class RecruiterFeedbackVersion(Base):
    __tablename__ = "recruiter_feedback_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    feedback_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recruiter_feedback.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    scores_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    overall_recommendation: Mapped[str] = mapped_column(String(32), nullable=False)
    interview_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
