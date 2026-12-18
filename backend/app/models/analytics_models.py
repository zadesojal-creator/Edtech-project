from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. analytics_dataset_snapshots
class AnalyticsDatasetSnapshot(Base):
    __tablename__ = "analytics_dataset_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    transformation_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    observation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome_window_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    outcome_definition: Mapped[str] = mapped_column(Text, nullable=False)
    include_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    feature_schema: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    positive_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    negative_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    censored_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    excluded_records_summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    quality_report_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    rows_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. predictive_model_registry
class PredictiveModelRegistry(Base):
    __tablename__ = "predictive_model_registry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target_name: Mapped[str] = mapped_column(String(120), nullable=False)
    current_approved_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. predictive_model_versions
class PredictiveModelVersion(Base):
    __tablename__ = "predictive_model_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    registry_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("predictive_model_registry.id", ondelete="CASCADE"), nullable=False, index=True
    )
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_snapshot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analytics_dataset_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_list: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    validation_method: Mapped[str] = mapped_column(String(120), nullable=False)
    fairness_report_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    feature_importances_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), default="CANDIDATE", nullable=False, index=True)
    # CANDIDATE | APPROVED | RETIRED | REJECTED | INSUFFICIENT_DATA
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    artifact_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. predictive_training_runs
class PredictiveTrainingRun(Base):
    __tablename__ = "predictive_training_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_snapshot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analytics_dataset_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # COMPLETED | INSUFFICIENT_DATA | FAILED
    candidate_results_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    selected_model_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 5. student_placement_predictions
class StudentPlacementPrediction(Base):
    __tablename__ = "student_placement_predictions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("predictive_model_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prediction_target: Mapped[str] = mapped_column(String(80), default="OFFER_WITHIN_WINDOW", nullable=False)
    predicted_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    readiness_label: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # HIGHER_ESTIMATED_READINESS | MODERATE_ESTIMATED_READINESS | ADDITIONAL_SUPPORT_RECOMMENDED | INSUFFICIENT_DATA | NOT_EVALUATED
    confidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    data_completeness_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    contributing_features: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 6. cohort_placement_forecasts
class CohortPlacementForecast(Base):
    __tablename__ = "cohort_placement_forecasts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    cohort_label: Mapped[str] = mapped_column(String(160), nullable=False)
    denominator_type: Mapped[str] = mapped_column(String(64), default="ELIGIBLE_COHORT", nullable=False)
    cohort_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    historical_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    uncertainty_interval: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="INSUFFICIENT_DATA", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 7. placement_demand_forecasts
class PlacementDemandForecast(Base):
    __tablename__ = "placement_demand_forecasts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_metric: Mapped[str] = mapped_column(String(64), nullable=False)
    horizon_months: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    historical_series_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    forecast_series_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    baseline_mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="INSUFFICIENT_DATA", nullable=False)
    assumptions: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. student_intervention_recommendations
class StudentInterventionRecommendation(Base):
    __tablename__ = "student_intervention_recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    affected_skill_or_requirement: Mapped[str] = mapped_column(String(200), nullable=False)
    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_module: Mapped[str] = mapped_column(String(80), nullable=False)
    is_already_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="PENDING_REVIEW", nullable=False, index=True)
    # PENDING_REVIEW | APPROVED_FOR_OUTREACH | DISMISSED | COMPLETED
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 9. model_monitoring_runs
class ModelMonitoringRun(Base):
    __tablename__ = "model_monitoring_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("predictive_model_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluated_predictions_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    realized_outcomes_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    live_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    live_brier_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    drift_flags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
