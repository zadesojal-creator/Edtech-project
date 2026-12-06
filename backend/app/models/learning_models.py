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


# 1. student_learning_preferences
class StudentLearningPreference(Base):
    __tablename__ = "student_learning_preferences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    weekly_study_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    preferred_format: Mapped[str | None] = mapped_column(String(48), nullable=True)
    preferred_languages: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    target_completion_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    academic_workload_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    learning_goals: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 2. learning_paths
class LearningPath(Base):
    __tablename__ = "learning_paths"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    gap_analysis_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skill_gap_analyses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_role: Mapped[str] = mapped_column(String(240), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    overall_progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_estimated_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_actual_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    weekly_schedule: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 3. learning_path_versions
class LearningPathVersion(Base):
    __tablename__ = "learning_path_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    learning_path_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_paths.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    gap_analysis_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    roadmap_snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. learning_modules
class LearningModule(Base):
    __tablename__ = "learning_modules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    learning_path_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_paths.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_path_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_name: Mapped[str] = mapped_column(String(80), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    estimated_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="NOT_STARTED", nullable=False)


# 5. learning_objectives
class LearningObjective(Base):
    __tablename__ = "learning_objectives"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    learning_path_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_paths.id", ondelete="CASCADE"), nullable=False, index=True
    )
    module_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_modules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)
    current_proficiency: Mapped[str] = mapped_column(String(32), nullable=False)
    target_proficiency: Mapped[str] = mapped_column(String(32), nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    priority_label: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    priority_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    why_skill_matters: Mapped[str] = mapped_column(Text, nullable=False)
    prerequisite_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    learning_outcomes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    practical_exercises: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    assessment_criteria: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    completion_conditions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    estimated_hours: Mapped[float] = mapped_column(Float, default=4.0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="NOT_STARTED", nullable=False, index=True)
    order_index: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


# 6. learning_resources
class LearningResource(Base):
    __tablename__ = "learning_resources"
    __table_args__ = (
        UniqueConstraint("skill_id", "url", name="uq_learning_resource_skill_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    cost_status: Mapped[str] = mapped_column(String(24), default="UNKNOWN", nullable=False)  # FREE | PAID | UNKNOWN
    difficulty: Mapped[str] = mapped_column(String(32), default="INTERMEDIATE", nullable=False)
    is_verified_accessible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# 7. learning_resource_verification
class LearningResourceVerification(Base):
    __tablename__ = "learning_resource_verification"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_accessible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. student_learning_progress
class StudentLearningProgress(Base):
    __tablename__ = "student_learning_progress"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    objective_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_objectives.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="NOT_STARTED", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_study_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    completed_exercises: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_of_improvement: Mapped[str | None] = mapped_column(Text, nullable=True)
    student_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 9. learning_activities
class LearningActivity(Base):
    __tablename__ = "learning_activities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    objective_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_objectives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    activity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    hours_spent: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 10. learning_assessments
class LearningAssessment(Base):
    __tablename__ = "learning_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    objective_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_objectives.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_score: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="REQUESTED", nullable=False)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 11. learning_project_recommendations
class LearningProjectRecommendation(Base):
    __tablename__ = "learning_project_recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    learning_path_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_paths.id", ondelete="CASCADE"), nullable=False, index=True
    )
    objective_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("learning_objectives.id", ondelete="SET NULL"), nullable=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    required_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    expected_deliverables: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    milestones: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evaluation_criteria: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    difficulty: Mapped[str] = mapped_column(String(32), default="INTERMEDIATE", nullable=False)
    estimated_hours: Mapped[float] = mapped_column(Float, default=12.0, nullable=False)
    submitted_repo_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    submitted_project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("student_projects.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="RECOMMENDED", nullable=False)


# 12. learning_path_history
class LearningPathHistory(Base):
    __tablename__ = "learning_path_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    learning_path_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_paths.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger_event: Mapped[str] = mapped_column(String(64), nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False)
    previous_progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    new_progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
