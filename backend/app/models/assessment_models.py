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


# 1. question_bank
class QuestionBankItem(Base):
    __tablename__ = "question_bank"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=True, index=True
    )  # NULL = global shared bank item
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # APTITUDE_MCQ | SKILL_MCQ | INTERVIEW_PROMPT
    section_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    difficulty: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False, index=True)  # EASY | MEDIUM | HARD
    correct_option_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evaluation_rubric: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="CURATED_BANK", nullable=False)
    generation_method: Mapped[str] = mapped_column(String(48), default="EXPERT_AUTHORED", nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), default="VALIDATED", nullable=False, index=True)  # PENDING | VALIDATED | REJECTED
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    options: Mapped[list["QuestionOption"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="QuestionOption.option_index"
    )
    skill_mappings: Mapped[list["QuestionSkillMapping"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )


# 2. question_versions
class QuestionVersion(Base):
    __tablename__ = "question_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("question_bank.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. question_options
class QuestionOption(Base):
    __tablename__ = "question_options"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("question_bank.id", ondelete="CASCADE"), nullable=False, index=True
    )
    option_index: Mapped[int] = mapped_column(Integer, nullable=False)
    option_text: Mapped[str] = mapped_column(Text, nullable=False)

    question: Mapped["QuestionBankItem"] = relationship(back_populates="options")


# 4. question_skill_mappings
class QuestionSkillMapping(Base):
    __tablename__ = "question_skill_mappings"
    __table_args__ = (
        UniqueConstraint("question_id", "skill_id", name="uq_question_skill_mapping"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("question_bank.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)

    question: Mapped["QuestionBankItem"] = relationship(back_populates="skill_mappings")


# 5. coding_problems
class CodingProblem(Base):
    __tablename__ = "coding_problems"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    input_format: Mapped[str] = mapped_column(Text, nullable=False)
    output_format: Mapped[str] = mapped_column(Text, nullable=False)
    constraints: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False, index=True)
    supported_languages: Mapped[list] = mapped_column(JSON, default=lambda: ["cpp"], nullable=False)
    starter_code: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    required_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    time_limit_ms: Mapped[int] = mapped_column(Integer, default=2000, nullable=False)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=256, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), default="VALIDATED", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    test_cases: Mapped[list["CodingTestCase"]] = relationship(
        back_populates="problem", cascade="all, delete-orphan", order_by="CodingTestCase.order_index"
    )


# 6. coding_test_cases
class CodingTestCase(Base):
    __tablename__ = "coding_test_cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    problem_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("coding_problems.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_index: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    input_data: Mapped[str] = mapped_column(Text, nullable=False)
    expected_output: Mapped[str] = mapped_column(Text, nullable=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # False = HIDDEN from student APIs
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    problem: Mapped["CodingProblem"] = relationship(back_populates="test_cases")


# 7. assessment_templates
class AssessmentTemplate(Base):
    __tablename__ = "assessment_templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    assessment_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # APTITUDE | CODING | TECHNICAL_INTERVIEW | SKILL_SPECIFIC | LEARNING_PROGRESS
    difficulty: Mapped[str] = mapped_column(String(16), default="ADAPTIVE", nullable=False)
    time_limit_minutes: Mapped[int] = mapped_column(Integer, default=35, nullable=False)
    question_count: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    config_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. assessment_attempts
class AssessmentAttempt(Base):
    __tablename__ = "assessment_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    template_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assessment_templates.id", ondelete="SET NULL"), nullable=True
    )
    assessment_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    target_role: Mapped[str | None] = mapped_column(String(240), nullable=True)
    difficulty_selected: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    difficulty_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    time_limit_minutes: Mapped[int] = mapped_column(Integer, default=35, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="IN_PROGRESS", nullable=False, index=True)
    # IN_PROGRESS | SUBMITTED | EXPIRED | REASSESSMENT_REQUESTED
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    question_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    coding_problem_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    target_skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    adaptive_context: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_score: Mapped[float] = mapped_column(Float, default=30.0, nullable=False)
    percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    scoring_formula: Mapped[str] = mapped_column(Text, default="", nullable=False)
    integrity_controls: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


# 9. assessment_sections
class AssessmentSection(Base):
    __tablename__ = "assessment_sections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    section_name: Mapped[str] = mapped_column(String(80), nullable=False)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    incorrect_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unanswered_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


# 10. assessment_responses
class AssessmentResponse(Base):
    __tablename__ = "assessment_responses"
    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_attempt_question_response"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("question_bank.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    selected_option_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_marked_for_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    score_awarded: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# 11. coding_submissions
class CodingSubmission(Base):
    __tablename__ = "coding_submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    problem_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("coding_problems.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(24), default="cpp", nullable=False)
    source_code: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", nullable=False)
    # PASSED | PARTIAL | FAILED | COMPILE_ERROR | RUNTIME_ERROR | TLE | RUNNER_UNAVAILABLE
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    compile_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_environment: Mapped[str] = mapped_column(String(64), default="UNAVAILABLE", nullable=False)
    is_sample_run: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 12. coding_execution_results
class CodingExecutionResult(Base):
    __tablename__ = "coding_execution_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("coding_submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    test_case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("coding_test_cases.id", ondelete="CASCADE"), nullable=False
    )
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    runtime_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    memory_kb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_output_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)


# 13. interview_sessions
class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assessment_attempts.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_role: Mapped[str] = mapped_column(String(240), nullable=False)
    overall_score_out_of_10: Mapped[float | None] = mapped_column(Float, nullable=True)
    rubric_breakdown: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    strengths: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    improvement_areas: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    summary_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="IN_PROGRESS", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 14. interview_questions
class InterviewQuestion(Base):
    __tablename__ = "interview_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("interview_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    skill_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True)
    skill_name: Mapped[str] = mapped_column(String(160), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    expected_concepts: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    rubric_weights: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


# 15. interview_responses
class InterviewResponse(Base):
    __tablename__ = "interview_responses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("interview_questions.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    student_response: Mapped[str] = mapped_column(Text, nullable=False)
    response_time_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 16. interview_evaluations
class InterviewEvaluation(Base):
    __tablename__ = "interview_evaluations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    response_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("interview_responses.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    rubric_scores: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    score_out_of_10: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    improvement_suggestions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_quotes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evaluation_confidence: Mapped[float] = mapped_column(Float, default=0.75, nullable=False)
    evaluator_mode: Mapped[str] = mapped_column(String(48), default="DETERMINISTIC_RUBRIC", nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 17. assessment_results & feedback summary
class AssessmentResult(Base):
    __tablename__ = "assessment_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assessment_attempts.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assessment_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, nullable=False)
    percentage: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_taken_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    weak_topics: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    strengths: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    feedback_summary: Mapped[str] = mapped_column(Text, nullable=False)
    skill_breakdown: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    needs_reassessment: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reassessment_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 18. assessment_audit_logs
class AssessmentAuditLog(Base):
    __tablename__ = "assessment_audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
