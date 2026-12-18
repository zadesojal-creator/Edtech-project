from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class TnpRemarkCreateRequest(BaseModel):
    remark_type: str = Field(default="ADMIN_REMARK", description="ADMIN_REMARK | MISSING_INFO_REQUEST | VERIFICATION_REQUEST")
    visibility: str = Field(default="TNP_ONLY", description="TNP_ONLY | STUDENT_VISIBLE")
    content: str = Field(min_length=3, max_length=2000)


class TnpAnnouncementPreviewRequest(BaseModel):
    target_type: str = Field(description="ALL_STUDENTS | BATCH | BRANCH | DRIVE_ELIGIBLE | INCOMPLETE_PROFILE | PENDING_ASSESSMENT | INTERVIEW_SELECTED")
    target_criteria: dict[str, Any] = Field(default_factory=dict)


class TnpAnnouncementSendRequest(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    message: str = Field(min_length=5, max_length=4000)
    target_type: str
    target_criteria: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class MockDriveCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    target_role: str = Field(min_length=2, max_length=200)
    company_simulation_label: str = Field(default="Mock Practice Drive", max_length=200)
    required_skills: list[str] = Field(default_factory=list)
    eligible_batches: list[int] = Field(default_factory=list)
    eligible_branches: list[str] = Field(default_factory=list)
    include_aptitude: bool = True
    include_coding: bool = True
    include_interview: bool = True
    scheduled_at: datetime | None = None
    student_ids: list[str] = Field(default_factory=list)


class MockDriveFeedbackRequest(BaseModel):
    participation_status: str = Field(default="COMPLETED", max_length=32)
    interviewer_feedback: str | None = Field(default=None, max_length=2000)
    mock_score: float | None = Field(default=None, ge=0.0, le=100.0)


class TnpReportGenerateRequest(BaseModel):
    report_type: str = Field(
        default="PLACEMENT_SUMMARY",
        description="PLACEMENT_SUMMARY | READINESS_SUMMARY | SKILL_GAP_SUMMARY | COMPANY_PARTICIPATION",
    )
    title: str | None = Field(default=None, max_length=240)
    graduation_year: int | None = None
    branch: str | None = None
    academic_year: str | None = Field(default=None, max_length=32)


class TnpSettingsUpdateRequest(BaseModel):
    designation: str | None = Field(default=None, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=64)
    preferences_json: dict[str, Any] | None = None


class RecruiterApprovalRequest(BaseModel):
    is_active: bool
    reason: str | None = Field(default=None, max_length=500)


class EligibilityDecisionRequest(BaseModel):
    decision_type: str = Field(description="OVERRIDE | REQUEST_DOCUMENTS | REVIEW_APPEAL")
    new_status: str | None = None
    reason: str = Field(min_length=3, max_length=1000)
    evidence_reference: str | None = Field(default=None, max_length=500)
    requested_items: list[str] = Field(default_factory=list)
    appeal_id: str | None = None
    appeal_decision: str | None = None
