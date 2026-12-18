from typing import Any, Optional

from pydantic import BaseModel, Field


class FairnessAnalyzeRequest(BaseModel):
    outcome_metric: str = Field(
        default="PLACEMENT_ELIGIBILITY",
        pattern="^(PLACEMENT_ELIGIBILITY|ASSESSMENT_PASS|CANDIDATE_SHORTLISTING|OFFER_RATE|PREDICTIVE_READINESS)$",
    )
    grouping_attribute: str = Field(default="department", min_length=2, max_length=64)
    reference_group: Optional[str] = Field(default=None, max_length=120)
    min_sample_size: Optional[int] = Field(default=None, ge=2, le=100)
    disparity_threshold: Optional[float] = Field(default=None, ge=0.50, le=0.95)
    include_synthetic_demo: bool = False


class FairnessAlertReviewRequest(BaseModel):
    status: str = Field(..., pattern="^(UNDER_REVIEW|RESOLVED|DISMISSED|OPEN)$")
    review_note: Optional[str] = Field(default=None, max_length=1000)


class GovernanceReviewCreateRequest(BaseModel):
    trigger_type: str = Field(
        ...,
        pattern="^(FAIRNESS_DISPARITY|CONFLICTING_EVIDENCE|UNEXPLAINED_RESULT|STUDENT_APPEAL|RECRUITER_DISPUTE|MODEL_MONITORING_ALERT|AUDIT_INTEGRITY_FAILURE)$",
    )
    priority: str = Field(default="MEDIUM", pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    related_decision_id: Optional[str] = None
    entity_type: str = Field(..., min_length=2, max_length=80)
    entity_id: str = Field(..., min_length=2, max_length=120)
    student_id: Optional[str] = None
    title: str = Field(..., min_length=3, max_length=240)
    description: str = Field(..., min_length=5, max_length=2000)
    evidence_references: list[dict[str, Any]] = Field(default_factory=list)


class StudentAppealCreateRequest(BaseModel):
    related_decision_id: Optional[str] = None
    entity_type: str = Field(..., min_length=2, max_length=80)
    entity_id: str = Field(..., min_length=2, max_length=120)
    title: str = Field(..., min_length=3, max_length=240)
    description: str = Field(..., min_length=5, max_length=2000)
    evidence_references: list[dict[str, Any]] = Field(default_factory=list)


class ReviewAssignRequest(BaseModel):
    assigned_reviewer_id: str = Field(..., min_length=2, max_length=64)


class ReviewCommentRequest(BaseModel):
    comment: str = Field(..., min_length=2, max_length=2000)


class ReviewResolveRequest(BaseModel):
    status: str = Field(..., pattern="^(UNDER_REVIEW|NEEDS_INFORMATION|APPROVED|REJECTED|RESOLVED|CLOSED)$")
    resolution: str = Field(..., min_length=2, max_length=64)
    resolution_reason: str = Field(..., min_length=3, max_length=1500)
    new_decision_ref: Optional[str] = Field(default=None, max_length=240)


class PolicyUpdateRequest(BaseModel):
    fairness_min_sample_size: int = Field(default=5, ge=2, le=100)
    four_fifths_threshold: float = Field(default=0.80, ge=0.50, le=0.95)
    audit_retention_days: int = Field(default=1825, ge=90, le=3650)
    recruiter_explanation_redaction: bool = True
    notes: Optional[str] = Field(default=None, max_length=1000)
