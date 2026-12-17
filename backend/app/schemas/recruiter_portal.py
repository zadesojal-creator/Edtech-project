from pydantic import BaseModel, Field


class SavedSearchCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    filters_json: dict = Field(default_factory=dict)


class CandidateCompareRequest(BaseModel):
    drive_id: str
    student_ids: list[str] = Field(min_length=2, max_length=10)
    weights: dict[str, float] | None = None


class RecruiterFeedbackScores(BaseModel):
    technical_knowledge: int = Field(ge=1, le=5)
    problem_solving: int = Field(ge=1, le=5)
    coding_ability: int = Field(ge=1, le=5)
    communication: int = Field(ge=1, le=5)
    project_understanding: int = Field(ge=1, le=5)
    role_competencies: int = Field(ge=1, le=5)


class RecruiterFeedbackSubmitRequest(BaseModel):
    interview_stage: str = Field(min_length=2, max_length=120)
    schedule_id: str | None = None
    scores: RecruiterFeedbackScores
    overall_recommendation: str = Field(description="STRONG_HIRE | HIRE | HOLD | NO_HIRE")
    strengths: str | None = Field(default=None, max_length=2000)
    improvement_areas: str | None = Field(default=None, max_length=2000)
    interview_notes: str | None = Field(default=None, max_length=4000)
    visible_to_student: bool = False


class RecruiterAccountUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)


class ApplicationStatusTransitionRequest(BaseModel):
    new_status: str
    stage_name: str | None = Field(default=None, max_length=120)
    feedback: str | None = Field(default=None, max_length=2000)
    rejection_reason: str | None = Field(default=None, max_length=1000)
    confirmed: bool = True
