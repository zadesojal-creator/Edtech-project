from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class IndustrySourceCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    adapter_type: str = Field(
        ...,
        pattern="^(PLACEMENT_DRIVE_SYNC|COMPANY_CAREER_PAGE|AUTHORIZED_JOB_API|MANUAL_UPLOAD|PUBLIC_DATASET)$",
    )
    endpoint_url: Optional[str] = Field(default=None, max_length=2048)
    api_provider: Optional[str] = Field(default=None, max_length=64)
    credentials_env_prefix: Optional[str] = Field(default=None, max_length=64)
    terms_notes: Optional[str] = Field(default=None, max_length=1000)
    rate_limit_rpm: int = Field(default=30, ge=1, le=300)
    source_reliability: str = Field(default="HIGH", pattern="^(HIGH|MEDIUM|LOW)$")
    is_enabled: bool = True


class IndustrySourceUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    endpoint_url: Optional[str] = Field(default=None, max_length=2048)
    terms_notes: Optional[str] = Field(default=None, max_length=1000)
    rate_limit_rpm: Optional[int] = Field(default=None, ge=1, le=300)
    is_enabled: Optional[bool] = None


class IndustryJobSubmitRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=240)
    company_name: str = Field(..., min_length=1, max_length=200)
    role_name: Optional[str] = Field(default=None, max_length=200)
    industry: Optional[str] = Field(default=None, max_length=120)
    location: Optional[str] = Field(default=None, max_length=160)
    experience_level: Optional[str] = Field(
        default=None,
        pattern="^(FRESHER|EARLY_CAREER|MID|SENIOR|UNSPECIFIED)$",
    )
    raw_description: Optional[str] = Field(default=None, min_length=20, max_length=40000)
    source_url: Optional[str] = Field(default=None, max_length=2048)
    company_id: Optional[str] = None
    posted_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    requirement_overrides: Optional[list[dict[str, Any]]] = None


class IndustryCollectionRunRequest(BaseModel):
    source_id: Optional[str] = None


class IndustryReviewDecisionRequest(BaseModel):
    target_skill_id: Optional[str] = None
    new_canonical_name: Optional[str] = Field(default=None, max_length=120)
    category_slug: Optional[str] = Field(default=None, max_length=80)
    requirement_type: Optional[str] = Field(
        default=None, pattern="^(MANDATORY|PREFERRED|OPTIONAL|INFERRED)$"
    )
    create_alias: bool = True
    review_note: Optional[str] = Field(default=None, max_length=500)


class SkillMappingPatchRequest(BaseModel):
    target_skill_id: Optional[str] = None
    requirement_type: Optional[str] = Field(
        default=None, pattern="^(MANDATORY|PREFERRED|OPTIONAL|INFERRED)$"
    )
    explicit_proficiency: Optional[str] = Field(
        default=None, pattern="^(BEGINNER|INTERMEDIATE|ADVANCED|EXPERT)$"
    )
    create_alias: bool = False


class RoleProfileApprovalRequest(BaseModel):
    sync_to_gap_agent: bool = True
    limitations: Optional[str] = Field(default=None, max_length=1000)


class LearningRecommendationReviewRequest(BaseModel):
    status: str = Field(..., pattern="^(APPROVED|DISMISSED|PENDING_REVIEW)$")
    review_note: Optional[str] = Field(default=None, max_length=500)
