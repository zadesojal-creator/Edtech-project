from typing import Any
from pydantic import BaseModel, Field


class AcademicDetailsInput(BaseModel):
    college_name: str | None = Field(default=None, max_length=240)
    department: str | None = Field(default=None, max_length=120)
    current_academic_year: int | None = Field(default=None, ge=1, le=6)
    graduation_year: int | None = Field(default=None, ge=2020, le=2035)
    cgpa: float | None = Field(default=None, ge=0.0, le=10.0)
    cgpa_scale: float = Field(default=10.0, ge=4.0, le=10.0)
    degree: str | None = Field(default=None, max_length=80)
    percentage: float | None = Field(default=None, ge=0.0, le=100.0)
    tenth_percentage: float | None = Field(default=None, ge=0.0, le=100.0)
    twelfth_percentage: float | None = Field(default=None, ge=0.0, le=100.0)
    active_backlogs: int | None = Field(default=None, ge=0, le=50)
    historical_backlogs: int | None = Field(default=None, ge=0, le=50)
    verified_documents: list[dict[str, Any] | str] | None = None


class ManualSkillsInput(BaseModel):
    programming_languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list)
    development_tools: list[str] = Field(default_factory=list)
    core_cs_subjects: list[str] = Field(default_factory=list)


class StudentProfileUpsertRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    professional_summary: str | None = Field(default=None, max_length=3000)
    target_roles: list[str] = Field(default_factory=list)
    areas_of_specialization: list[str] = Field(default_factory=list)
    manual_skills: ManualSkillsInput | None = None
    internships: list[dict[str, Any] | str] = Field(default_factory=list)
    certifications: list[dict[str, Any] | str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    competitions: list[str] = Field(default_factory=list)
    portfolio_links: list[str] = Field(default_factory=list)
    consent_external_analysis: bool = True
    share_learning_with_recruiters: bool | None = None
    academic_details: AcademicDetailsInput | None = None


class ResumeConfirmRequest(BaseModel):
    confirmed_skills: list[str] | None = None
    confirmed_education: list[str] | None = None
    confirmed_experience: list[str] | None = None
    confirmed_certifications: list[str] | None = None
    run_extraction: bool = True


class ProjectCreateUpdateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    repository_url: str | None = Field(default=None, max_length=2048)
    live_deployment_url: str | None = Field(default=None, max_length=2048)
    technologies: list[str] = Field(default_factory=list)
    student_contribution: str | None = Field(default=None, max_length=2000)
    project_category: str | None = Field(default=None, max_length=120)
    project_status: str = Field(default="COMPLETED", max_length=40)
    has_documentation: bool = False
    has_tests: bool = False


class GitHubAnalyzeRequest(BaseModel):
    github_url_or_username: str | None = None
    run_extraction: bool = True


class SkillExtractRequest(BaseModel):
    assessment_inputs: list[dict[str, Any]] | None = None


class SkillConfirmRequest(BaseModel):
    proficiency_override: str | None = Field(
        default=None,
        pattern="^(BEGINNER|INTERMEDIATE|ADVANCED|EXPERT|INSUFFICIENT_EVIDENCE)$",
    )
    student_note: str | None = Field(default=None, max_length=1000)
    supporting_evidence_url: str | None = Field(default=None, max_length=2048)
    supporting_evidence_description: str | None = Field(default=None, max_length=1000)


class SkillRejectRequest(BaseModel):
    reason: str = Field(default="Incorrectly detected by automated extraction", max_length=1000)


class ManualSkillAddRequest(BaseModel):
    skill_name: str = Field(min_length=1, max_length=120)
    category_slug: str | None = None
    proficiency_claim: str = Field(
        default="INSUFFICIENT_EVIDENCE",
        pattern="^(BEGINNER|INTERMEDIATE|ADVANCED|EXPERT|INSUFFICIENT_EVIDENCE)$",
    )
    supporting_evidence_url: str | None = Field(default=None, max_length=2048)
    note: str | None = Field(default=None, max_length=1000)


class AssessmentEvidenceRequest(BaseModel):
    skill: str = Field(min_length=1, max_length=120)
    score: float = Field(ge=0.0, le=100.0)
    assessment_id: str | None = None
    title: str = "SkillBridge Technical Assessment"
