from pydantic import BaseModel, Field


class LearningGenerateRequest(BaseModel):
    gap_analysis_id: str | None = None
    job_description_id: str | None = None
    change_reason: str | None = None


class LearningPreferenceUpdateRequest(BaseModel):
    weekly_study_hours: float | None = Field(default=None, ge=1.0, le=80.0)
    preferred_format: str | None = Field(default=None, max_length=48)
    preferred_languages: list[str] | None = None
    target_completion_date: str | None = Field(default=None, max_length=32)
    academic_workload_level: str | None = Field(default=None, max_length=32)
    learning_goals: str | None = Field(default=None, max_length=2000)


class ResourceViewLogRequest(BaseModel):
    resource_id: str


class ObjectiveProgressUpdateRequest(BaseModel):
    completed_exercises: list[str] | None = None
    actual_study_hours_delta: float | None = Field(default=None, ge=0.0, le=200.0)
    evidence_of_improvement: str | None = Field(default=None, max_length=2000)
    student_confirmed: bool | None = None
    activity_note: str | None = Field(default=None, max_length=1000)
    evidence_url: str | None = Field(default=None, max_length=2048)


class ObjectiveCompleteRequest(BaseModel):
    evidence_of_improvement: str | None = Field(default=None, max_length=2000)
    hours_spent: float | None = Field(default=None, ge=0.0, le=200.0)
    student_confirmed: bool = True


class ObjectiveAssessmentRequest(BaseModel):
    score: float = Field(ge=0.0, le=1000.0)
    max_score: float = Field(default=100.0, gt=0.0, le=1000.0)
    title: str | None = Field(default=None, max_length=240)
    feedback: str | None = Field(default=None, max_length=2000)


class ProjectEvidenceSubmitRequest(BaseModel):
    repository_url: str = Field(min_length=8, max_length=2048)
    live_deployment_url: str | None = Field(default=None, max_length=2048)
    description: str | None = Field(default=None, max_length=3000)
    student_contribution: str | None = Field(default=None, max_length=2000)
    hours_spent: float | None = Field(default=None, ge=0.0, le=300.0)
