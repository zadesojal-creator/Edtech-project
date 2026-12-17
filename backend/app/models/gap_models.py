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


# 1. companies
class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("institution_id", "name", name="uq_company_inst_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    careers_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="PENDING", server_default="PENDING", nullable=False
    )  # PENDING | VERIFIED | REJECTED
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)
    verified_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. job_roles
class JobRole(Base):
    __tablename__ = "job_roles"
    __table_args__ = (
        UniqueConstraint("institution_id", "slug", name="uq_job_role_inst_slug"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    role_category: Mapped[str] = mapped_column(String(120), nullable=False)
    esco_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onet_soc_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nsqf_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. job_descriptions
class JobDescription(Base):
    __tablename__ = "job_descriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_roles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    submitted_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    submitted_by_role: Mapped[str] = mapped_column(String(32), default="tnp_admin", nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    raw_description: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(48), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    source_reliability: Mapped[str] = mapped_column(String(24), default="MEDIUM", nullable=False)
    experience_requirements: Mapped[str | None] = mapped_column(String(300), nullable=True)
    education_requirements: Mapped[str | None] = mapped_column(String(300), nullable=True)
    mandatory_weight: Mapped[float] = mapped_column(Float, default=0.70, nullable=False)
    preferred_weight: Mapped[float] = mapped_column(Float, default=0.30, nullable=False)
    confidence_factor_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    company: Mapped["Company | None"] = relationship()
    job_role: Mapped["JobRole"] = relationship()


# 4. job_requirement_versions
class JobRequirementVersion(Base):
    __tablename__ = "job_requirement_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_description_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_description_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 5. job_required_skills
class JobRequiredSkill(Base):
    __tablename__ = "job_required_skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_description_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_requirement_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_term: Mapped[str] = mapped_column(String(160), nullable=False)
    requirement_type: Mapped[str] = mapped_column(String(24), default="MANDATORY", nullable=False)  # MANDATORY | PREFERRED
    minimum_proficiency_level: Mapped[int] = mapped_column(Integer, default=2, nullable=False)  # 0..4
    minimum_proficiency_label: Mapped[str] = mapped_column(String(32), default="INTERMEDIATE", nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    extraction_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    source_identifier: Mapped[str | None] = mapped_column(String(512), nullable=True)

    skill: Mapped["Skill"] = relationship("Skill")


# 6. skill_taxonomy_mappings
class SkillTaxonomyMapping(Base):
    __tablename__ = "skill_taxonomy_mappings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    esco_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    esco_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    onet_element_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onet_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    nsqf_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    mapping_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mapping_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 7. student_role_targets
class StudentRoleTarget(Base):
    __tablename__ = "student_role_targets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_role_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_roles.id", ondelete="SET NULL"), nullable=True
    )
    job_description_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True
    )
    target_title: Mapped[str] = mapped_column(String(200), nullable=False)
    priority_rank: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. skill_gap_analyses
class SkillGapAnalysis(Base):
    __tablename__ = "skill_gap_analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_description_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_requirement_versions.id", ondelete="CASCADE"), nullable=False
    )
    target_role_title: Mapped[str] = mapped_column(String(240), nullable=False)
    role_match_score: Mapped[float] = mapped_column(Float, nullable=False)
    mandatory_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    preferred_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    scoring_formula_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    scoring_breakdown: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    summary_counts: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    readiness_notes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    job_description: Mapped["JobDescription"] = relationship()


# 9. skill_gap_results
class SkillGapResult(Base):
    __tablename__ = "skill_gap_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_gap_analyses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_required_term: Mapped[str] = mapped_column(String(160), nullable=False)
    requirement_type: Mapped[str] = mapped_column(String(24), nullable=False)  # MANDATORY | PREFERRED
    gap_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    required_level: Mapped[int] = mapped_column(Integer, nullable=False)
    required_label: Mapped[str] = mapped_column(String(32), nullable=False)
    actual_level: Mapped[int | None] = mapped_column(Integer, nullable=True)  # NULL when INSUFFICIENT_EVIDENCE
    actual_label: Mapped[str] = mapped_column(String(32), nullable=False)
    proficiency_gap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_status: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    requirement_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation_trace: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)

    skill: Mapped["Skill"] = relationship("Skill")


# 10. skill_gap_evidence
class SkillGapEvidence(Base):
    __tablename__ = "skill_gap_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    gap_result_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_gap_results.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_evidence_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skill_evidence.id", ondelete="SET NULL"), nullable=True
    )
    evidence_source: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    evidence_description: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reliability: Mapped[str] = mapped_column(String(24), nullable=False)


# 11. skill_gap_analysis_history
class SkillGapAnalysisHistory(Base):
    __tablename__ = "skill_gap_analysis_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_gap_analyses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_description_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=False
    )
    role_match_score: Mapped[float] = mapped_column(Float, nullable=False)
    mandatory_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    preferred_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 12. industry_skill_demand_snapshots
class IndustrySkillDemandSnapshot(Base):
    __tablename__ = "industry_skill_demand_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_role_filter: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sample_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sources_included: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    collection_period_start: Mapped[str | None] = mapped_column(String(64), nullable=True)
    collection_period_end: Mapped[str | None] = mapped_column(String(64), nullable=True)
    top_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    role_demand_breakdown: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    company_demand_breakdown: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    cohort_vs_industry: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    caveat_notice: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# Learning Path Agent persisted plan (consumed directly from SkillGapAnalysis)
class LearningPathPlan(Base):
    __tablename__ = "learning_path_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    gap_analysis_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_gap_analyses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_role: Mapped[str] = mapped_column(String(240), nullable=False)
    modules: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
