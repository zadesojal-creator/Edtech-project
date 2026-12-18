from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class DatasetPrepareRequest(BaseModel):
    observation_cutoff: Optional[datetime] = None
    outcome_window_days: int = Field(default=180, ge=7, le=730)
    include_synthetic_demo: bool = False
    outcome_definition: str = Field(
        default="Received at least one released or accepted placement offer from a non-mock completed drive within the outcome window",
        min_length=5,
        max_length=500,
    )


class ModelTrainRequest(BaseModel):
    dataset_snapshot_id: Optional[str] = None
    observation_cutoff: Optional[datetime] = None
    outcome_window_days: int = Field(default=180, ge=7, le=730)
    include_synthetic_demo: bool = False
    random_state: int = 42


class ModelApproveRetireRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class PredictionGenerateRequest(BaseModel):
    model_version_id: Optional[str] = None
    graduation_year: Optional[int] = None
    department: Optional[str] = None
    include_synthetic_demo: bool = False


class DemandForecastRequest(BaseModel):
    target_metric: str = Field(
        default="offers_count",
        pattern="^(drives_count|applications_count|offers_count|accepted_offers_count)$",
    )
    horizon_months: int = Field(default=3, ge=1, le=12)
    include_synthetic_demo: bool = False


class InterventionReviewRequest(BaseModel):
    review_status: str = Field(
        pattern="^(APPROVED_FOR_OUTREACH|DISMISSED|COMPLETED|PENDING_REVIEW)$",
    )
    review_note: Optional[str] = Field(default=None, max_length=1000)


class GenericAnalyticsMessage(BaseModel):
    status: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
