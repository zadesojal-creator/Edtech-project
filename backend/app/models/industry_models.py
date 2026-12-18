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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. industry_data_sources
class IndustryDataSource(Base):
    __tablename__ = "industry_data_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    adapter_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # PLACEMENT_DRIVE_SYNC | COMPANY_CAREER_PAGE | AUTHORIZED_JOB_API | MANUAL_UPLOAD | PUBLIC_DATASET
    endpoint_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    api_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credentials_env_prefix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    terms_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    source_reliability: Mapped[str] = mapped_column(String(24), default="HIGH", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    # HEALTHY | DEGRADED | BLOCKED | DISABLED | UNKNOWN
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. industry_collection_jobs
class IndustryCollectionJob(Base):
    __tablename__ = "industry_collection_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("industry_data_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trigger_mode: Mapped[str] = mapped_column(String(32), default="MANUAL", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)
    # PENDING | RUNNING | COMPLETED | PARTIALLY_COMPLETED | FAILED | CANCELLED
    fetched_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_postings_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_progress: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triggered_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


# 3. industry_collection_logs
class IndustryCollectionLog(Base):
    __tablename__ = "industry_collection_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    collection_job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_collection_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_name: Mapped[str] = mapped_column(String(160), nullable=False)
    level: Mapped[str] = mapped_column(String(16), default="INFO", nullable=False)  # INFO | WARN | ERROR
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. industry_job_postings
class IndustryJobPosting(Base):
    __tablename__ = "industry_job_postings"
    __table_args__ = (
        UniqueConstraint("institution_id", "content_hash", name="uq_industry_posting_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("industry_data_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_role_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_roles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_description_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    placement_drive_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("placement_drives.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_posting_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    role_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    experience_level: Mapped[str] = mapped_column(String(32), default="UNSPECIFIED", nullable=False, index=True)
    # FRESHER | EARLY_CAREER | MID | SENIOR | UNSPECIFIED
    experience_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    education_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    source_reliability: Mapped[str] = mapped_column(String(24), default="HIGH", nullable=False)
    submitted_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    submitted_by_role: Mapped[str] = mapped_column(String(32), default="tnp_admin", nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    cleaned_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    extraction_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), default="APPROVED", nullable=False, index=True)
    # APPROVED | PENDING_REVIEW | REJECTED
    posting_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False, index=True)
    # ACTIVE | EXPIRED | ARCHIVED
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 5. industry_job_posting_versions
class IndustryJobPostingVersion(Base):
    __tablename__ = "industry_job_posting_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    posting_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_job_postings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    cleaned_text_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 6. industry_job_skills
class IndustryJobSkill(Base):
    __tablename__ = "industry_job_skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    posting_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_job_postings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True, index=True
    )
    original_text: Mapped[str] = mapped_column(String(160), nullable=False)
    canonical_name_candidate: Mapped[str] = mapped_column(String(160), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    is_soft_skill: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"), nullable=False)
    requirement_type: Mapped[str] = mapped_column(String(24), default="MANDATORY", nullable=False, index=True)
    # MANDATORY | PREFERRED | OPTIONAL | INFERRED
    explicit_proficiency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(48), default="DICTIONARY_REGEX", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.8, nullable=False)
    mapping_confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    evidence_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="AUTO_MAPPED", nullable=False, index=True)
    # AUTO_MAPPED | PENDING_REVIEW | APPROVED | REJECTED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 7. industry_skill_aliases
class IndustrySkillAlias(Base):
    __tablename__ = "industry_skill_aliases"
    __table_args__ = (
        UniqueConstraint("institution_id", "alias_lower", name="uq_industry_alias_inst"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias_text: Mapped[str] = mapped_column(String(160), nullable=False)
    alias_lower: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. industry_skill_review_queue
class IndustrySkillReviewItem(Base):
    __tablename__ = "industry_skill_review_queue"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    posting_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_job_postings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_job_skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    # UNKNOWN_SKILL | LOW_CONFIDENCE_EXTRACTION | INFERRED_REQUIREMENT | RECRUITER_CORRECTION
    proposed_term: Mapped[str] = mapped_column(String(160), nullable=False)
    suggested_skill_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    proposed_requirement_type: Mapped[str] = mapped_column(String(24), default="INFERRED", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)
    # PENDING | APPROVED | REJECTED
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 9. industry_role_requirement_profiles
class IndustryRoleRequirementProfile(Base):
    __tablename__ = "industry_role_requirement_profiles"
    __table_args__ = (
        UniqueConstraint("institution_id", "role_slug", name="uq_industry_role_prof_slug"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_role_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_roles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    synced_job_description_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True
    )
    role_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role_slug: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sample_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    companies_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_approved_for_gap_agent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    limitations: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 10. industry_role_requirement_versions
class IndustryRoleRequirementVersion(Base):
    __tablename__ = "industry_role_requirement_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("industry_role_requirement_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    required_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    preferred_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    optional_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    experience_summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    education_summary: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    source_references: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 11. industry_skill_trends
class IndustrySkillTrend(Base):
    __tablename__ = "industry_skill_trends"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True, index=True
    )
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)
    window_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    prior_postings_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_postings_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prior_skill_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_skill_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prior_demand_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_demand_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pct_point_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # EMERGING | INCREASING | STABLE | DECLINING | INSUFFICIENT_DATA
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# 12. industry_learning_recommendations
class IndustryLearningRecommendation(Base):
    __tablename__ = "industry_learning_recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_name: Mapped[str] = mapped_column(String(200), nullable=False)
    skill_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True
    )
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)
    trend_status: Mapped[str] = mapped_column(String(32), nullable=False)
    affected_students_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verified_resources_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING_REVIEW", nullable=False, index=True)
    # PENDING_REVIEW | APPROVED | DISMISSED
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
