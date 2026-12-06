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
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Institution(Base):
    __tablename__ = "institutions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # student | tnp_admin | recruiter
    student_roll_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    institution: Mapped["Institution"] = relationship()


# 1. student_platform_accounts
class StudentPlatformAccount(Base):
    __tablename__ = "student_platform_accounts"
    __table_args__ = (
        UniqueConstraint("student_id", "normalized_url", name="uq_student_normalized_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    submitted_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    platform: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    username: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_supported: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Current verification summary
    verification_status: Mapped[str] = mapped_column(String(40), default="PENDING", nullable=False, index=True)
    processing_stage: Mapped[str] = mapped_column(String(40), default="WAITING", nullable=False)
    verification_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0..3
    verification_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_coverage: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rule_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Ownership verification fields
    ownership_status: Mapped[str] = mapped_column(String(40), default="UNVERIFIED", nullable=False)
    ownership_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ownership_challenge_token: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ownership_evidence_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ownership_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ownership_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Student-authorized evidence upload / notes (e.g., LeetCode/LinkedIn export JSON or attestation)
    authorized_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    student: Mapped["User"] = relationship()


# 2. platform_integrations
class PlatformIntegration(Base):
    __tablename__ = "platform_integrations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    platform: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    adapter_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    supports_official_api: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    supports_ownership_challenge: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rate_limit_per_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_api_status: Mapped[str] = mapped_column(String(40), default="HEALTHY", nullable=False)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


# 3. profile_sync_runs
class ProfileSyncRun(Base):
    __tablename__ = "profile_sync_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    triggered_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    total_profiles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_profiles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_profiles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    profile_progress: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 4. profile_evidence
class ProfileEvidence(Base):
    __tablename__ = "profile_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("profile_sync_runs.id", ondelete="SET NULL"), nullable=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(80), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    reliability: Mapped[str] = mapped_column(String(32), default="HIGH", nullable=False)
    collected_successfully: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    raw_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 5. profile_metrics
class ProfileMetric(Base):
    __tablename__ = "profile_metrics"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("profile_sync_runs.id", ondelete="SET NULL"), nullable=True
    )
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)  # NULL when unavailable, never 0
    metric_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    normalized_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0..100
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_source: Mapped[str] = mapped_column(String(120), nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    collected_successfully: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 6. verification_rules
class VerificationRule(Base):
    __tablename__ = "verification_rules"
    __table_args__ = (
        UniqueConstraint("institution_id", "platform", "version", name="uq_rule_inst_platform_ver"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    weights: Mapped[dict] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 7. verification_thresholds
class VerificationThreshold(Base):
    __tablename__ = "verification_thresholds"
    __table_args__ = (
        UniqueConstraint("institution_id", "platform", "version", name="uq_thresh_inst_platform_ver"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    verified_min_score: Mapped[float] = mapped_column(Float, default=80.0, nullable=False)
    partially_verified_min_score: Mapped[float] = mapped_column(Float, default=60.0, nullable=False)
    min_evidence_coverage: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    require_ownership_for_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_partial_showcase: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. verification_reports
class VerificationReport(Base):
    __tablename__ = "verification_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)  # INDIVIDUAL | CONSOLIDATED
    rule_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    report_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 9. profile_anomalies
class ProfileAnomaly(Base):
    __tablename__ = "profile_anomalies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("profile_sync_runs.id", ondelete="SET NULL"), nullable=True
    )
    anomaly_code: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), default="LOW", nullable=False)  # LOW | MEDIUM | CRITICAL
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 10. profile_verification_history
class ProfileVerificationHistory(Base):
    __tablename__ = "profile_verification_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("profile_sync_runs.id", ondelete="SET NULL"), nullable=True
    )
    verification_status: Mapped[str] = mapped_column(String(40), nullable=False)
    verification_level: Mapped[int] = mapped_column(Integer, nullable=False)
    verification_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    ownership_status: Mapped[str] = mapped_column(String(40), nullable=False)
    rule_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 11. showcase_permissions
class ShowcasePermission(Base):
    __tablename__ = "showcase_permissions"
    __table_args__ = (
        UniqueConstraint("profile_account_id", name="uq_showcase_profile_account"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False
    )
    can_showcase_to_recruiter: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    showcase_as_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    visibility_label: Mapped[str] = mapped_column(String(40), default="RESTRICTED", nullable=False)
    policy_reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_admin_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    override_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 12. verification_reviews
class VerificationReview(Base):
    __tablename__ = "verification_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    review_type: Mapped[str] = mapped_column(String(40), default="ANOMALY_REVIEW", nullable=False)  # ANOMALY_REVIEW | STUDENT_APPEAL | MANUAL_OVERRIDE
    status: Mapped[str] = mapped_column(String(40), default="PENDING", nullable=False, index=True)
    student_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    supporting_evidence_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    previous_profile_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    new_profile_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 13. verification_audit_logs
class VerificationAuditLog(Base):
    __tablename__ = "verification_audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
