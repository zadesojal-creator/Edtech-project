from datetime import datetime
from typing import Any
from pydantic import BaseModel, EmailStr, Field

from app.schemas.eligibility import EligibilityRuleInput


class CompanyContactInput(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    designation: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    is_primary: bool = False


class CompanyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    website_url: str | None = Field(default=None, max_length=1024)
    careers_url: str | None = Field(default=None, max_length=1024)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    contacts: list[CompanyContactInput] = Field(default_factory=list)


class CompanyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    website_url: str | None = Field(default=None, max_length=1024)
    careers_url: str | None = Field(default=None, max_length=1024)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)


class CompanyVerifyToggleRequest(BaseModel):
    verification_status: str | None = Field(default=None, description="PENDING | VERIFIED | REJECTED")
    is_active: bool | None = None


class RecruiterInviteRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    company_id: str
    title: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    role_in_company: str = Field(default="RECRUITER", max_length=64)
    can_manage_drives: bool = True
    can_shortlist: bool = True
    can_schedule_interviews: bool = True
    can_release_offers: bool = True


class RecruiterPermissionUpdateRequest(BaseModel):
    is_active: bool | None = None
    role_in_company: str | None = Field(default=None, max_length=64)
    can_manage_drives: bool | None = None
    can_shortlist: bool | None = None
    can_schedule_interviews: bool | None = None
    can_release_offers: bool | None = None


class SelectionStageInput(BaseModel):
    stage_name: str = Field(min_length=2, max_length=120)
    stage_type: str = Field(default="INTERVIEW", max_length=48)
    stage_order: int = Field(default=1, ge=1, le=20)
    description: str | None = Field(default=None, max_length=500)


class ManagedDriveCreateRequest(BaseModel):
    company_id: str
    title: str = Field(min_length=3, max_length=240)
    role_title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    raw_jd_text: str | None = Field(default=None, max_length=20000)
    job_location: str | None = Field(default=None, max_length=200)
    work_mode: str | None = Field(default=None, max_length=32)
    employment_type: str | None = Field(default=None, max_length=32)
    opportunity_type: str | None = Field(default=None, max_length=32)
    eligible_batches: list[int] = Field(default_factory=list)
    eligible_branches: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    compensation_range: str | None = Field(default=None, max_length=160)
    openings_count: int | None = Field(default=None, ge=1, le=5000)
    application_open_at: datetime | None = None
    application_deadline: datetime | None = None
    drive_schedule: str | None = Field(default=None, max_length=1000)
    policy_allow_insufficient_data_apply: bool = False
    rules: list[EligibilityRuleInput] = Field(default_factory=list)
    stages: list[SelectionStageInput] = Field(default_factory=list)
    submit_for_approval: bool = False


class ManagedDriveUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=240)
    description: str | None = Field(default=None, max_length=4000)
    raw_jd_text: str | None = Field(default=None, max_length=20000)
    job_location: str | None = Field(default=None, max_length=200)
    work_mode: str | None = Field(default=None, max_length=32)
    compensation_range: str | None = Field(default=None, max_length=160)
    openings_count: int | None = Field(default=None, ge=1, le=5000)
    application_deadline: datetime | None = None
    required_skills: list[str] | None = None
    change_reason: str = Field(default="Updated placement drive details", max_length=500)


class DriveTransitionRequest(BaseModel):
    target_status: str
    notes: str | None = Field(default=None, max_length=1000)


class StudentApplyRequest(BaseModel):
    cover_note: str | None = Field(default=None, max_length=2000)
    document_name: str | None = Field(default=None, max_length=200)
    document_url: str | None = Field(default=None, max_length=2048)


class StudentWithdrawRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class ApplicationStageUpdateRequest(BaseModel):
    new_status: str
    stage_name: str | None = Field(default=None, max_length=120)
    feedback: str | None = Field(default=None, max_length=2000)
    rejection_reason: str | None = Field(default=None, max_length=1000)


class InterviewScheduleCreateRequest(BaseModel):
    application_id: str
    round_name: str = Field(min_length=2, max_length=120)
    interview_type: str = Field(default="TECHNICAL", max_length=48)
    start_datetime: datetime
    end_datetime: datetime
    timezone_name: str = Field(default="Asia/Kolkata", max_length=64)
    interviewer_name: str | None = Field(default=None, max_length=160)
    interviewer_email: EmailStr | None = None
    location_or_link: str | None = Field(default=None, max_length=1024)
    instructions: str | None = Field(default=None, max_length=2000)
    link_assessment_type: str | None = Field(default=None, description="APTITUDE | CODING | TECHNICAL_INTERVIEW")


class InterviewScheduleUpdateRequest(BaseModel):
    schedule_status: str | None = Field(default=None, max_length=32)
    start_datetime: datetime | None = None
    end_datetime: datetime | None = None
    location_or_link: str | None = Field(default=None, max_length=1024)


class OfferCreateReleaseRequest(BaseModel):
    application_id: str
    compensation_details: str | None = Field(default=None, max_length=240)
    expiration_date: datetime | None = None
    supporting_document_url: str | None = Field(default=None, max_length=2048)
    release_immediately: bool = True


class OfferRespondRequest(BaseModel):
    decision: str = Field(description="ACCEPT | REJECT")
    note: str | None = Field(default=None, max_length=1000)
