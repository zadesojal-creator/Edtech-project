from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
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


# 1. student_profiles
class StudentProfile(Base):
    __tablename__ = "student_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    professional_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_roles: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    areas_of_specialization: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    manual_skills: Mapped[dict] = mapped_column(
        JSON,
        default=lambda: {
            "programming_languages": [],
            "frameworks": [],
            "databases": [],
            "development_tools": [],
            "core_cs_subjects": [],
        },
        nullable=False,
    )
    internships: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    certifications: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    achievements: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    competitions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    portfolio_links: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    completeness_percentage: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    consent_external_analysis: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    share_learning_with_recruiters: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 2. student_academic_details
class StudentAcademicDetail(Base):
    __tablename__ = "student_academic_details"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    college_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    current_academic_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cgpa: Mapped[float | None] = mapped_column(Float, nullable=True)
    cgpa_scale: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    degree: Mapped[str | None] = mapped_column(String(80), nullable=True)
    percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    tenth_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    twelfth_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_backlogs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    historical_backlogs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    academic_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_documents: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 3. student_resumes
class StudentResume(Base):
    __tablename__ = "student_resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), default="database", nullable=False)
    storage_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    parsing_status: Mapped[str] = mapped_column(String(32), default="PARSED", nullable=False)
    extracted_text_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    confirmed_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 4. student_projects
class StudentProject(Base):
    __tablename__ = "student_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    repository_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    live_deployment_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    student_contribution: Mapped[str | None] = mapped_column(Text, nullable=True)
    project_category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    project_status: Mapped[str] = mapped_column(String(40), default="COMPLETED", nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="MANUAL", nullable=False)
    supporting_evidence: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    complexity_indicators: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    has_documentation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_tests: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_live_deployment: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    technologies: Mapped[list["StudentProjectTechnology"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


# 5. student_project_technologies
class StudentProjectTechnology(Base):
    __tablename__ = "student_project_technologies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    technology_name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_skill_name: Mapped[str] = mapped_column(String(120), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    source: Mapped[str] = mapped_column(String(40), default="MANUAL", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.85, nullable=False)

    project: Mapped["StudentProject"] = relationship(back_populates="technologies")


# 6. skill_categories
class SkillCategory(Base):
    __tablename__ = "skill_categories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


# 7. skills
class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    canonical_name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    category_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_categories.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    aliases: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    category: Mapped["SkillCategory"] = relationship()


# 8. student_skills
class StudentSkill(Base):
    __tablename__ = "student_skills"
    __table_args__ = (
        UniqueConstraint("student_id", "skill_id", name="uq_student_skill"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_categories.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    proficiency_level: Mapped[str] = mapped_column(String(32), default="INSUFFICIENT_EVIDENCE", nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    evidence_status: Mapped[str] = mapped_column(String(32), default="UNVERIFIED", nullable=False)
    confirmation_status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sources: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    proficiency_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    student_proficiency_override: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    skill: Mapped["Skill"] = relationship()
    category: Mapped["SkillCategory"] = relationship()


# 9. skill_evidence
class SkillEvidence(Base):
    __tablename__ = "skill_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evidence_source: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    evidence_description: Mapped[str] = mapped_column(Text, nullable=False)
    source_reliability: Mapped[str] = mapped_column(String(24), default="MEDIUM", nullable=False)
    extraction_confidence: Mapped[float] = mapped_column(Float, default=0.75, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="SYSTEM_DETECTED", nullable=False)
    student_confirmation_status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    raw_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_system_original: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 10. skill_extraction_runs
class SkillExtractionRun(Base):
    __tablename__ = "skill_extraction_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    sources_processed: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    skills_detected_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skills_updated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 11. github_repository_snapshots
class GitHubRepositorySnapshot(Base):
    __tablename__ = "github_repository_snapshots"
    __table_args__ = (
        UniqueConstraint("student_id", "github_username", "repo_name", name="uq_student_gh_repo"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform_account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("student_platform_accounts.id", ondelete="SET NULL"), nullable=True
    )
    github_username: Mapped[str] = mapped_column(String(120), nullable=False)
    repo_name: Mapped[str] = mapped_column(String(200), nullable=False)
    repo_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    topics: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    languages_bytes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    primary_language: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_fork: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stars_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    forks_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    has_readme: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_license: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_tests: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    manifest_technologies: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    repo_created_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    repo_pushed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 12. github_project_analysis
class GitHubProjectAnalysis(Base):
    __tablename__ = "github_project_analysis"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    snapshot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("github_repository_snapshots.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_category: Mapped[str] = mapped_column(String(120), nullable=False)
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.75, nullable=False)
    classification_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    detected_technologies: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    contribution_signals: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 13. skill_proficiency_history
class SkillProficiencyHistory(Base):
    __tablename__ = "skill_proficiency_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_proficiency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_proficiency: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    evidence_status: Mapped[str] = mapped_column(String(32), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    trigger: Mapped[str] = mapped_column(String(40), default="EXTRACTION", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 14. student_skill_confirmations
class StudentSkillConfirmation(Base):
    __tablename__ = "student_skill_confirmations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # CONFIRM | EDIT | REJECT | ADD
    previous_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    student_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    supporting_evidence_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 15. profile_completeness_history
class ProfileCompletenessHistory(Base):
    __tablename__ = "profile_completeness_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    completeness_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    completed_sections: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_sections: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    recommendations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
