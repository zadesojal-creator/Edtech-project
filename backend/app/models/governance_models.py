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
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. governance_policy_versions
class GovernancePolicyVersion(Base):
    __tablename__ = "governance_policy_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    fairness_min_sample_size: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    four_fifths_threshold: Mapped[float] = mapped_column(Float, default=0.80, nullable=False)
    audit_retention_days: Mapped[int] = mapped_column(Integer, default=1825, nullable=False)
    recruiter_explanation_redaction: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("1"), nullable=False
    )
    sensitive_demographic_collection_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)
    updated_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. governance_audit_events (tamper-evident hash-chained append-only audit log)
class GovernanceAuditEvent(Base):
    __tablename__ = "governance_audit_events"
    __table_args__ = (
        UniqueConstraint("institution_id", "sequence_num", name="uq_gov_audit_seq"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence_num: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source_module: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    request_correlation_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_record_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    before_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_decision_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    policy_or_model_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    previous_event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    integrity_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# Guard against normal ORM mutations/deletions on immutable audit rows
@event.listens_for(GovernanceAuditEvent, "before_update")
def _prevent_audit_event_update(_mapper, _connection, _target):
    raise ValueError("GovernanceAuditEvent records are append-only and cannot be modified.")


@event.listens_for(GovernanceAuditEvent, "before_delete")
def _prevent_audit_event_delete(_mapper, _connection, _target):
    raise ValueError("GovernanceAuditEvent records cannot be deleted through application ORM.")


# 3. governance_audit_integrity_checks
class GovernanceAuditIntegrityCheck(Base):
    __tablename__ = "governance_audit_integrity_checks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # PASSED | TAMPER_DETECTED | EMPTY
    events_checked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    broken_sequences_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    checked_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# 4. governance_decision_explanations
class GovernanceDecisionExplanation(Base):
    __tablename__ = "governance_decision_explanations"
    __table_args__ = (
        UniqueConstraint("institution_id", "decision_type", "entity_id", name="uq_gov_decision_entity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_module: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    student_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    company_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    decision_status: Mapped[str] = mapped_column(String(64), nullable=False)
    applied_version: Mapped[str] = mapped_column(String(80), nullable=False)
    input_data_references: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_references: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    positive_factors: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    negative_factors: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_information: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    confidence_or_uncertainty: Mapped[str | None] = mapped_column(String(240), nullable=True)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    human_review_status: Mapped[str] = mapped_column(String(32), default="NOT_REQUIRED", nullable=False)
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 5. governance_fairness_runs
class GovernanceFairnessRun(Base):
    __tablename__ = "governance_fairness_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    outcome_metric: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    grouping_attribute: Mapped[str] = mapped_column(String(64), nullable=False)
    reference_group: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # NOT_MEASURABLE | INSUFFICIENT_SAMPLE | NO_FLAG_DETECTED | POTENTIAL_DISPARITY | REQUIRES_HUMAN_REVIEW | REVIEW_COMPLETED
    overall_sample_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    missing_group_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    min_sample_size: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    disparity_threshold: Mapped[float] = mapped_column(Float, default=0.80, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    include_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    group_metrics_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# 6. governance_fairness_alerts
class GovernanceFairnessAlert(Base):
    __tablename__ = "governance_fairness_alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("governance_fairness_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    outcome_metric: Mapped[str] = mapped_column(String(64), nullable=False)
    flagged_group: Mapped[str] = mapped_column(String(120), nullable=False)
    reference_group: Mapped[str] = mapped_column(String(120), nullable=False)
    selection_rate_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False, index=True)
    # OPEN | UNDER_REVIEW | RESOLVED | DISMISSED
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 7. governance_review_cases
class GovernanceReviewCase(Base):
    __tablename__ = "governance_review_cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # FAIRNESS_DISPARITY | CONFLICTING_EVIDENCE | UNEXPLAINED_RESULT | STUDENT_APPEAL | RECRUITER_DISPUTE | MODEL_MONITORING_ALERT | AUDIT_INTEGRITY_FAILURE
    priority: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    # LOW | MEDIUM | HIGH | CRITICAL
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False, index=True)
    # OPEN | ASSIGNED | UNDER_REVIEW | NEEDS_INFORMATION | APPROVED | REJECTED | RESOLVED | CLOSED
    related_decision_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False)
    student_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    submitted_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    assigned_reviewer_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_references: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    resolution: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_decision_ref: Mapped[str | None] = mapped_column(String(240), nullable=True)
    new_decision_ref: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 8. governance_review_comments
class GovernanceReviewComment(Base):
    __tablename__ = "governance_review_comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    review_case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("governance_review_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    author_role: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
