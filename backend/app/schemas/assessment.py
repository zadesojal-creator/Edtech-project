from pydantic import BaseModel, Field


class AssessmentGenerateRequest(BaseModel):
    assessment_type: str = Field(
        description="APTITUDE | CODING | TECHNICAL_INTERVIEW | SKILL_SPECIFIC | LEARNING_PROGRESS"
    )
    difficulty: str | None = Field(default=None, description="Optional EASY | MEDIUM | HARD")
    target_role: str | None = Field(default=None, max_length=240)
    target_skills: list[str] | None = None
    time_limit_minutes: int | None = Field(default=None, ge=5, le=180)


class SaveMcqResponseRequest(BaseModel):
    question_id: str
    selected_option_index: int | None = Field(default=None, ge=0, le=10)
    is_marked_for_review: bool | None = None


class CodingSubmissionRequest(BaseModel):
    problem_id: str
    language: str = Field(default="cpp", max_length=24)
    source_code: str = Field(min_length=1, max_length=65536)
    is_sample_run: bool = False


class InterviewRespondRequest(BaseModel):
    question_id: str
    student_response: str = Field(min_length=1, max_length=10000)
    response_time_seconds: int | None = Field(default=None, ge=0, le=7200)


class QuestionBankCreateRequest(BaseModel):
    question_text: str = Field(min_length=10, max_length=4000)
    question_type: str = Field(description="APTITUDE_MCQ | SKILL_MCQ | INTERVIEW_PROMPT")
    section_name: str = Field(min_length=2, max_length=80)
    topic: str = Field(min_length=2, max_length=120)
    difficulty: str = Field(default="MEDIUM")
    options: list[str] | None = None
    correct_option_index: int | None = None
    explanation: str = Field(min_length=8, max_length=4000)
    skill_names: list[str] = Field(default_factory=list)
    validation_status: str = Field(default="VALIDATED")


class QuestionBankGenerateAIRequest(BaseModel):
    question_type: str = Field(default="SKILL_MCQ", description="APTITUDE_MCQ | SKILL_MCQ | INTERVIEW_PROMPT")
    section_name: str = Field(default="Technical Assessment", min_length=2, max_length=80)
    topic: str = Field(min_length=2, max_length=120)
    difficulty: str = Field(default="MEDIUM", description="EASY | MEDIUM | HARD")
    level: str = Field(default="Campus Placement", min_length=2, max_length=60)
    skill_names: list[str] = Field(default_factory=list)
    additional_context: str | None = Field(default=None, max_length=500)


class QuestionBankUpdateRequest(BaseModel):
    question_text: str | None = Field(default=None, min_length=10, max_length=4000)
    section_name: str | None = Field(default=None, max_length=80)
    topic: str | None = Field(default=None, max_length=120)
    difficulty: str | None = None
    options: list[str] | None = None
    correct_option_index: int | None = None
    explanation: str | None = Field(default=None, min_length=8, max_length=4000)
    validation_status: str | None = None
    is_active: bool | None = None
    change_reason: str | None = Field(default=None, max_length=500)
