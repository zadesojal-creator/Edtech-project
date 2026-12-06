from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class RuleGroupInput(BaseModel):
    group_key: str = Field(min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=200)
    logic_operator: str = Field(default="AND")  # AND | OR
    is_mandatory: bool = True


class EligibilityRuleInput(BaseModel):
    rule_code: str | None = Field(default=None, max_length=80)
    group_key: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=48)
    criterion_label: str | None = Field(default=None, max_length=200)
    field_key: str = Field(min_length=2, max_length=80)
    operator: str = Field(min_length=2, max_length=32)
    target_value: Any = None
    is_mandatory: bool = True
    allow_conditional: bool = False
    requires_verified: bool = False
    conditional_note: str | None = Field(default=None, max_length=500)


class PlacementDriveCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    company_name: str = Field(min_length=2, max_length=200)
    role_title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    application_deadline: datetime | None = None
    drive_status: str = Field(default="OPEN")
    allow_conditional: bool = True
    group_logic: str = Field(default="AND")
    rules: list[EligibilityRuleInput] = Field(min_length=1)
    groups: list[RuleGroupInput] = Field(default_factory=list)
    change_reason: str = Field(default="Initial drive criteria configuration", max_length=500)
    activate_immediately: bool = True


class RuleVersionCreateRequest(BaseModel):
    rules: list[EligibilityRuleInput] = Field(min_length=1)
    groups: list[RuleGroupInput] = Field(default_factory=list)
    allow_conditional: bool = True
    group_logic: str = Field(default="AND")
    change_reason: str = Field(min_length=3, max_length=500)
    activate_immediately: bool = True
    re_evaluate_existing: bool = True


class RulePreviewRequest(BaseModel):
    rules: list[EligibilityRuleInput] = Field(min_length=1)


class EvaluateStudentRequest(BaseModel):
    student_id: str | None = None


class DocumentRequestCreate(BaseModel):
    evaluation_id: str
    requested_items: list[str] = Field(min_length=1)
    notes: str = Field(min_length=3, max_length=1000)
    request_type: str = Field(default="DOCUMENT_REQUEST")


class ReviewRequestRespond(BaseModel):
    response_note: str = Field(min_length=3, max_length=2000)
    document_url: str | None = Field(default=None, max_length=2048)
    document_name: str | None = Field(default=None, max_length=200)


class AppealSubmitRequest(BaseModel):
    evaluation_id: str
    reason: str = Field(min_length=5, max_length=2000)
    supporting_evidence_url: str | None = Field(default=None, max_length=2048)


class AppealReviewRequest(BaseModel):
    decision: str = Field(description="APPROVED | REJECTED")
    decision_reason: str = Field(min_length=3, max_length=1000)
    override_status: str | None = Field(default=None)


class OverrideCreateRequest(BaseModel):
    new_status: str
    reason: str = Field(min_length=4, max_length=1000)
    evidence_reference: str | None = Field(default=None, max_length=500)
