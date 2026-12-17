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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. placement_drives
class PlacementDrive(Base):
    __tablename__ = "placement_drives"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_description_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    role_title: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)  # ONSITE | HYBRID | REMOTE
    employment_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # FULL_TIME | INTERNSHIP | INTERN_TO_FTE
    opportunity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    eligible_batches: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    eligible_branches: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    required_skills: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    compensation_range: Mapped[str | None] = mapped_column(String(160), nullable=True)
    openings_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    application_open_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    application_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    drive_schedule: Mapped[str | None] = mapped_column(Text, nullable=True)
    recruiter_contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    policy_allow_insufficient_data_apply: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    drive_status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False, index=True)  # OPEN | CLOSED | DRAFT
    active_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_role: Mapped[str] = mapped_column(String(32), default="tnp_admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    rule_sets: Mapped[list["PlacementDriveRuleSet"]] = relationship(
        back_populates="drive", cascade="all, delete-orphan", order_by="PlacementDriveRuleSet.version_number.desc()"
    )


# 2. placement_drive_rule_sets
class PlacementDriveRuleSet(Base):
    __tablename__ = "placement_drive_rule_sets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False, index=True)  # DRAFT | ACTIVE | ARCHIVED
    allow_conditional: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    group_logic: Mapped[str] = mapped_column(String(8), default="AND", nullable=False)  # AND | OR
    effective_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    change_reason: Mapped[str] = mapped_column(Text, default="Initial rule configuration", nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approval_status: Mapped[str] = mapped_column(String(32), default="APPROVED", nullable=False)  # PENDING | APPROVED | REJECTED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    drive: Mapped["PlacementDrive"] = relationship(back_populates="rule_sets")
    rules: Mapped[list["EligibilityRule"]] = relationship(
        back_populates="rule_set", cascade="all, delete-orphan", order_by="EligibilityRule.rule_order.asc()"
    )
    groups: Mapped[list["EligibilityRuleGroup"]] = relationship(
        back_populates="rule_set", cascade="all, delete-orphan"
    )


# 3. eligibility_rule_groups
class EligibilityRuleGroup(Base):
    __tablename__ = "eligibility_rule_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    rule_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drive_rule_sets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    logic_operator: Mapped[str] = mapped_column(String(8), default="AND", nullable=False)  # AND | OR
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    rule_set: Mapped["PlacementDriveRuleSet"] = relationship(back_populates="groups")


# 4. eligibility_rules
class EligibilityRule(Base):
    __tablename__ = "eligibility_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    rule_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drive_rule_sets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    group_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    # ACADEMIC | ACADEMIC_HISTORY | TECHNICAL | ASSESSMENT | EXPERIENCE | ADMINISTRATIVE
    criterion_label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_key: Mapped[str] = mapped_column(String(80), nullable=False)
    operator: Mapped[str] = mapped_column(String(32), nullable=False)
    # EQUALS | NOT_EQUALS | GREATER_THAN | GREATER_THAN_OR_EQUAL | LESS_THAN | LESS_THAN_OR_EQUAL | IN | NOT_IN | EXISTS | NOT_EXISTS
    target_value: Mapped[object] = mapped_column(JSON, nullable=True)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_conditional: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conditional_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(48), default="TNP_ADMIN", nullable=False)
    effective_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    approval_status: Mapped[str] = mapped_column(String(32), default="APPROVED", nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rule_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    rule_set: Mapped["PlacementDriveRuleSet"] = relationship(back_populates="rules")


# 5. eligibility_rule_versions
class EligibilityRuleVersion(Base):
    __tablename__ = "eligibility_rule_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drive_rule_sets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    rules_snapshot: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    changed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    effective_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 6. eligibility_evaluations
class EligibilityEvaluation(Base):
    __tablename__ = "eligibility_evaluations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drive_rule_sets.id", ondelete="CASCADE"), nullable=False
    )
    rule_set_version: Mapped[int] = mapped_column(Integer, nullable=False)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # ELIGIBLE | NOT_ELIGIBLE | CONDITIONALLY_ELIGIBLE | INSUFFICIENT_DATA | PENDING_REVIEW | APPLICATION_CLOSED
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    missing_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unverified_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conditional_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    gap_context: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    rule_results: Mapped[list["EligibilityRuleResult"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan"
    )
    evidence_items: Mapped[list["EligibilityEvidence"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan"
    )


# 7. eligibility_rule_results
class EligibilityRuleResult(Base):
    __tablename__ = "eligibility_rule_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_rules.id", ondelete="CASCADE"), nullable=False
    )
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    criterion_label: Mapped[str] = mapped_column(String(200), nullable=False)
    student_value_display: Mapped[str] = mapped_column(String(240), nullable=False)
    requirement_display: Mapped[str] = mapped_column(String(240), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    # PASS | FAIL | CONDITIONAL | INSUFFICIENT_DATA | UNVERIFIED | PENDING_REVIEW
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    evaluation: Mapped["EligibilityEvaluation"] = relationship(back_populates="rule_results")


# 8. eligibility_evidence
class EligibilityEvidence(Base):
    __tablename__ = "eligibility_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_module: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)

    evaluation: Mapped["EligibilityEvaluation"] = relationship(back_populates="evidence_items")


# 9. eligibility_review_requests
class EligibilityReviewRequest(Base):
    __tablename__ = "eligibility_review_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    request_type: Mapped[str] = mapped_column(String(48), default="DOCUMENT_REQUEST", nullable=False)
    requested_items: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    student_response_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_document_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False, index=True)  # OPEN | SUBMITTED | RESOLVED
    resolved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 10. eligibility_appeals
class EligibilityAppeal(Base):
    __tablename__ = "eligibility_appeals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_evidence_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)  # PENDING | APPROVED | REJECTED
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 11. eligibility_overrides (never overwrites original EligibilityEvaluation!)
class EligibilityOverride(Base):
    __tablename__ = "eligibility_overrides"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_set_version: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_status: Mapped[str] = mapped_column(String(32), nullable=False)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    admin_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 12. eligibility_audit_logs
class EligibilityAuditLog(Base):
    __tablename__ = "eligibility_audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drive_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    evaluation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
