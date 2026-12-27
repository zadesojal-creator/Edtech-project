from typing import Any
from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(pattern="^(student|tnp_admin|recruiter)$")
    institution_code: str = Field(default="IIT-DEMO", min_length=2, max_length=64)
    student_roll_no: str | None = None
    department: str | None = None
    graduation_year: int | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=2048)
    new_password: str = Field(min_length=8, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=2048)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class DetectUrlRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=100)


class ProfileSubmitRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=100)
    run_immediately: bool = False


class AuthorizedEvidenceRequest(BaseModel):
    evidence: dict[str, Any]


class VerificationRunRequest(BaseModel):
    profile_ids: list[str] | None = None
    idempotency_key: str | None = None
    sync: bool = True  # Allows immediate or background execution


class AppealRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)
    supporting_evidence_url: str | None = None


class AdminReviewDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(APPROVED|REJECTED|NEEDS_MORE_EVIDENCE)$")
    new_status: str = Field(
        pattern="^(VERIFIED|PARTIALLY_VERIFIED|UNVERIFIED|NEEDS_REVIEW|INSUFFICIENT_EVIDENCE|UNSUPPORTED)$"
    )
    reason: str = Field(min_length=5, max_length=2000)
    override_showcase: bool | None = None
    verify_ownership: bool = False


class ThresholdUpdateItem(BaseModel):
    platform: str
    verified_min_score: float = Field(ge=0, le=100)
    partially_verified_min_score: float = Field(ge=0, le=100)
    min_evidence_coverage: float = Field(ge=0, le=100)
    require_ownership_for_verified: bool = True
    allow_partial_showcase: bool = False
    weights: dict[str, float] | None = None


class ThresholdBulkUpdateRequest(BaseModel):
    thresholds: list[ThresholdUpdateItem]
