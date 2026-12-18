from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class CredentialIssueRequest(BaseModel):
    student_id: str = Field(..., min_length=2, max_length=64)
    achievement_type: str = Field(
        ...,
        pattern="^(VERIFIED_SKILL|PLATFORM_VERIFICATION|ASSESSMENT_MASTERY|LEARNING_COMPLETION|PLACEMENT_READINESS)$",
    )
    source_entity_id: str = Field(..., min_length=2, max_length=120)
    expires_at: Optional[datetime] = None
    is_public_shareable: bool = True


class CredentialRevokeRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


class CredentialVisibilityRequest(BaseModel):
    is_public_shareable: bool


class CredentialVerifyPayloadRequest(BaseModel):
    credential_json: dict[str, Any]


class StudentReportCreateRequest(BaseModel):
    include_unverified_skills: bool = True


class InstitutionalReportCreateRequest(BaseModel):
    report_category: str = Field(
        default="INSTITUTIONAL_PLACEMENT",
        pattern="^(INSTITUTIONAL_PLACEMENT|DEPARTMENT_ANALYSIS)$",
    )
    title: Optional[str] = Field(default=None, max_length=240)
    graduation_year: Optional[int] = None
    department: Optional[str] = None
    include_synthetic_demo: bool = False


class AccreditationPackCreateRequest(BaseModel):
    framework: str = Field(default="NAAC", pattern="^(NAAC|NBA|NIRF|AICTE)$")
    academic_year: str = Field(default="2025-26", min_length=4, max_length=32)
    title: Optional[str] = Field(default=None, max_length=240)
    include_synthetic_demo: bool = False


class AccreditationPackApproveRequest(BaseModel):
    approval_note: str = Field(
        default="Reviewed against persisted evidence and approved for institutional filing.",
        min_length=3,
        max_length=1000,
    )
