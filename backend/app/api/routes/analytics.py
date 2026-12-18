from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.analytics_models import (
    AnalyticsDatasetSnapshot,
    CohortPlacementForecast,
    ModelMonitoringRun,
    PlacementDemandForecast,
    PredictiveModelRegistry,
    PredictiveModelVersion,
    PredictiveTrainingRun,
    StudentInterventionRecommendation,
    StudentPlacementPrediction,
)
from app.models.entities import User
from app.models.enums import UserRole
from app.schemas.analytics import (
    DatasetPrepareRequest,
    DemandForecastRequest,
    InterventionReviewRequest,
    ModelApproveRetireRequest,
    ModelTrainRequest,
    PredictionGenerateRequest,
)
from app.services.analytics.data_prep import assess_data_quality, build_dataset_snapshot
from app.services.analytics.eda_service import (
    compute_historical_placement_eda,
    compute_skill_outcome_relationships,
)
from app.services.analytics.modeling_service import (
    DEFAULT_MODEL_KEY,
    approve_model_version,
    compute_demand_forecast,
    generate_student_predictions,
    list_interventions,
    refresh_interventions,
    retire_model_version,
    review_intervention,
    run_model_monitoring,
    serialize_demand_forecast,
    serialize_intervention,
    serialize_model_version,
    serialize_monitoring_run,
    serialize_student_prediction,
    train_and_validate_models,
)

router = APIRouter(prefix="/api/analytics", tags=["predictive-analytics"])


# ─────────────────────── 1. OVERVIEW & EXPLORATORY DATA ANALYSIS ───────────────────────


@router.get("/overview")
def get_analytics_overview(
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    quality = assess_data_quality(
        db, institution_id=inst_id, include_synthetic_demo=include_synthetic_demo
    )
    eda = compute_historical_placement_eda(
        db, institution_id=inst_id, include_synthetic_demo=include_synthetic_demo
    )

    registry = (
        db.query(PredictiveModelRegistry)
        .filter(
            PredictiveModelRegistry.institution_id == inst_id,
            PredictiveModelRegistry.model_key == DEFAULT_MODEL_KEY,
        )
        .first()
    )
    approved_model = None
    if registry and registry.current_approved_version_id:
        mv = (
            db.query(PredictiveModelVersion)
            .filter(PredictiveModelVersion.id == registry.current_approved_version_id)
            .first()
        )
        if mv:
            approved_model = serialize_model_version(mv)

    latest_predictions_count = (
        db.query(StudentPlacementPrediction)
        .filter(
            StudentPlacementPrediction.institution_id == inst_id,
            StudentPlacementPrediction.is_latest.is_(True),
        )
        .count()
    )
    interventions = list_interventions(
        db, institution_id=inst_id, include_synthetic_demo=include_synthetic_demo
    )
    pending_interventions = sum(
        1
        for i in interventions
        if i["review_status"] == "PENDING_REVIEW" and not i["is_already_completed"]
    )
    latest_run = (
        db.query(PredictiveTrainingRun)
        .filter(PredictiveTrainingRun.institution_id == inst_id)
        .order_by(PredictiveTrainingRun.created_at.desc())
        .first()
    )

    return {
        "historical_actuals": {
            "sample_size_students": eda["sample_size_students"],
            "excluded_synthetic_demo_students": eda["excluded_synthetic_demo_students"],
            "date_range": eda["date_range"],
            "funnel": eda["funnel"],
            "cohorts": eda["cohorts"],
        },
        "data_readiness": quality["modeling_population"],
        "predictive_status": {
            "has_approved_model": approved_model is not None,
            "approved_model": approved_model,
            "latest_predictions_count": latest_predictions_count,
            "latest_training_run": {
                "id": latest_run.id,
                "status": latest_run.status,
                "message": latest_run.message,
                "created_at": latest_run.created_at.isoformat() if latest_run.created_at else None,
            }
            if latest_run
            else None,
            "status": "MODEL_ACTIVE" if approved_model else quality["modeling_population"]["status"],
            "advisory_notice": "Model-generated probabilities are advisory readiness estimates only and never serve as automated rejection or recruiter ranking criteria.",
        },
        "support_interventions": {
            "total_recommendations": len(interventions),
            "pending_review": pending_interventions,
        },
    }


@router.get("/historical-placement")
def get_historical_placement_eda(
    include_synthetic_demo: bool = Query(default=False),
    branch: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_historical_placement_eda(
        db,
        institution_id=current_user.institution_id,
        include_synthetic_demo=include_synthetic_demo,
        branch=branch,
        graduation_year=graduation_year,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/cohorts")
def get_cohort_eda(
    include_synthetic_demo: bool = Query(default=False),
    branch: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    eda = compute_historical_placement_eda(
        db,
        institution_id=current_user.institution_id,
        include_synthetic_demo=include_synthetic_demo,
        branch=branch,
        graduation_year=graduation_year,
    )
    return {
        "data_layer": "HISTORICAL_ACTUALS",
        "sample_size_students": eda["sample_size_students"],
        "date_range": eda["date_range"],
        "cohorts": eda["cohorts"],
        "interpretation_note": eda["interpretation_note"],
    }


@router.get("/skill-relationships")
def get_skill_relationships(
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_skill_outcome_relationships(
        db,
        institution_id=current_user.institution_id,
        include_synthetic_demo=include_synthetic_demo,
    )


# ─────────────────────── 2. DATA QUALITY & SNAPSHOTS ───────────────────────


@router.get("/data-quality")
def get_data_quality_report(
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return assess_data_quality(
        db,
        institution_id=current_user.institution_id,
        include_synthetic_demo=include_synthetic_demo,
    )


@router.get("/datasets")
def list_dataset_snapshots(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    snaps = (
        db.query(AnalyticsDatasetSnapshot)
        .filter(AnalyticsDatasetSnapshot.institution_id == current_user.institution_id)
        .order_by(AnalyticsDatasetSnapshot.version_number.desc())
        .all()
    )
    return [
        {
            "id": s.id,
            "version_number": s.version_number,
            "transformation_version": s.transformation_version,
            "observation_cutoff": s.observation_cutoff.isoformat() if s.observation_cutoff else None,
            "outcome_window_days": s.outcome_window_days,
            "outcome_definition": s.outcome_definition,
            "include_synthetic_demo": s.include_synthetic_demo,
            "record_count": s.record_count,
            "positive_count": s.positive_count,
            "negative_count": s.negative_count,
            "censored_count": s.censored_count,
            "excluded_records_summary": s.excluded_records_summary,
            "feature_schema": s.feature_schema,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in snaps
    ]


@router.post("/datasets/prepare")
def prepare_dataset_snapshot(
    payload: DatasetPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    s = build_dataset_snapshot(
        db,
        institution_id=current_user.institution_id,
        created_by_user_id=current_user.id,
        observation_cutoff=payload.observation_cutoff,
        outcome_window_days=payload.outcome_window_days,
        include_synthetic_demo=payload.include_synthetic_demo,
        outcome_definition=payload.outcome_definition,
    )
    return {
        "id": s.id,
        "version_number": s.version_number,
        "transformation_version": s.transformation_version,
        "observation_cutoff": s.observation_cutoff.isoformat() if s.observation_cutoff else None,
        "outcome_window_days": s.outcome_window_days,
        "include_synthetic_demo": s.include_synthetic_demo,
        "record_count": s.record_count,
        "positive_count": s.positive_count,
        "negative_count": s.negative_count,
        "censored_count": s.censored_count,
        "excluded_records_summary": s.excluded_records_summary,
        "quality_report": s.quality_report_json,
        "feature_schema": s.feature_schema,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


# ─────────────────────── 3. MODEL LIFECYCLE & MONITORING ───────────────────────


@router.get("/models")
def list_models_and_runs(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    versions = (
        db.query(PredictiveModelVersion)
        .filter(PredictiveModelVersion.institution_id == inst_id)
        .order_by(PredictiveModelVersion.version_number.desc())
        .all()
    )
    runs = (
        db.query(PredictiveTrainingRun)
        .filter(PredictiveTrainingRun.institution_id == inst_id)
        .order_by(PredictiveTrainingRun.created_at.desc())
        .limit(20)
        .all()
    )
    monitoring = (
        db.query(ModelMonitoringRun)
        .filter(ModelMonitoringRun.institution_id == inst_id)
        .order_by(ModelMonitoringRun.checked_at.desc())
        .limit(20)
        .all()
    )
    return {
        "models": [serialize_model_version(v) for v in versions],
        "training_runs": [
            {
                "id": r.id,
                "dataset_snapshot_id": r.dataset_snapshot_id,
                "status": r.status,
                "candidate_results": r.candidate_results_json,
                "selected_model_version_id": r.selected_model_version_id,
                "message": r.message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ],
        "monitoring_runs": [serialize_monitoring_run(m) for m in monitoring],
    }


@router.post("/models/train")
def train_predictive_models(
    payload: ModelTrainRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return train_and_validate_models(
        db,
        institution_id=current_user.institution_id,
        actor_admin=current_user,
        dataset_snapshot_id=payload.dataset_snapshot_id,
        observation_cutoff=payload.observation_cutoff,
        outcome_window_days=payload.outcome_window_days,
        include_synthetic_demo=payload.include_synthetic_demo,
        random_state=payload.random_state,
    )


@router.get("/models/{model_id}")
def get_model_detail(
    model_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    mv = db.query(PredictiveModelVersion).filter(PredictiveModelVersion.id == model_id).first()
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found.")
    enforce_tenant_isolation(current_user.institution_id, mv.institution_id)
    return serialize_model_version(mv)


@router.get("/models/{model_id}/metrics")
def get_model_metrics(
    model_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    mv = db.query(PredictiveModelVersion).filter(PredictiveModelVersion.id == model_id).first()
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found.")
    enforce_tenant_isolation(current_user.institution_id, mv.institution_id)
    monitoring = (
        db.query(ModelMonitoringRun)
        .filter(ModelMonitoringRun.model_version_id == mv.id)
        .order_by(ModelMonitoringRun.checked_at.desc())
        .all()
    )
    return {
        "model_version_id": mv.id,
        "version_number": mv.version_number,
        "algorithm": mv.algorithm,
        "approval_status": mv.approval_status,
        "validation_method": mv.validation_method,
        "metrics": mv.metrics_json,
        "fairness_report": mv.fairness_report_json,
        "feature_importances": mv.feature_importances_json,
        "limitations": mv.limitations,
        "monitoring_history": [serialize_monitoring_run(m) for m in monitoring],
    }


@router.post("/models/{model_id}/approve")
def approve_model(
    model_id: str,
    payload: ModelApproveRetireRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return approve_model_version(
        db,
        institution_id=current_user.institution_id,
        model_version_id=model_id,
        actor_admin=current_user,
        reason=payload.reason if payload else None,
    )


@router.post("/models/{model_id}/retire")
def retire_model(
    model_id: str,
    payload: ModelApproveRetireRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return retire_model_version(
        db,
        institution_id=current_user.institution_id,
        model_version_id=model_id,
        actor_admin=current_user,
        reason=payload.reason if payload else None,
    )


@router.post("/models/{model_id}/monitor")
def monitor_model(
    model_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return run_model_monitoring(
        db,
        institution_id=current_user.institution_id,
        model_version_id=model_id,
        actor_admin=current_user,
    )


# ─────────────────────── 4. PREDICTIONS & FORECASTS ───────────────────────


@router.get("/predictions")
def list_student_predictions(
    readiness_label: str | None = Query(default=None),
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    q = (
        db.query(StudentPlacementPrediction, User)
        .join(User, User.id == StudentPlacementPrediction.student_id)
        .filter(
            StudentPlacementPrediction.institution_id == inst_id,
            StudentPlacementPrediction.is_latest.is_(True),
        )
    )
    if not include_synthetic_demo:
        q = q.filter(User.is_synthetic_demo.is_(False))
    if readiness_label:
        q = q.filter(StudentPlacementPrediction.readiness_label == readiness_label)
    rows = q.order_by(StudentPlacementPrediction.predicted_at.desc()).all()
    name_map = {
        stu.id: {
            "student_name": stu.full_name,
            "student_roll_no": stu.student_roll_no,
            "department": stu.department,
            "graduation_year": stu.graduation_year,
        }
        for _, stu in rows
    }
    return {
        "data_layer": "MODEL_GENERATED_ADVISORY",
        "count": len(rows),
        "predictions": [serialize_student_prediction(p, name_map=name_map) for p, _ in rows],
    }


@router.post("/predictions/generate")
def generate_predictions(
    payload: PredictionGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return generate_student_predictions(
        db,
        institution_id=current_user.institution_id,
        actor_admin=current_user,
        model_version_id=payload.model_version_id,
        graduation_year=payload.graduation_year,
        department=payload.department,
        include_synthetic_demo=payload.include_synthetic_demo,
    )


@router.get("/students/{student_id}/prediction")
def get_single_student_prediction(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    stu = db.query(User).filter(User.id == student_id, User.role == UserRole.STUDENT.value).first()
    if stu is None:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(current_user.institution_id, stu.institution_id)

    pred = (
        db.query(StudentPlacementPrediction)
        .filter(
            StudentPlacementPrediction.student_id == stu.id,
            StudentPlacementPrediction.institution_id == current_user.institution_id,
            StudentPlacementPrediction.is_latest.is_(True),
        )
        .first()
    )
    if pred is None:
        return {
            "student_id": stu.id,
            "student_name": stu.full_name,
            "readiness_label": "NOT_EVALUATED",
            "predicted_probability": None,
            "message": "No model prediction has been generated for this student yet.",
        }
    return serialize_student_prediction(
        pred,
        name_map={
            stu.id: {
                "student_name": stu.full_name,
                "student_roll_no": stu.student_roll_no,
                "department": stu.department,
                "graduation_year": stu.graduation_year,
            }
        },
    )


@router.get("/cohort-forecasts")
def list_cohort_forecasts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(CohortPlacementForecast)
        .filter(CohortPlacementForecast.institution_id == current_user.institution_id)
        .order_by(CohortPlacementForecast.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "model_version_id": r.model_version_id,
            "cohort_label": r.cohort_label,
            "denominator_type": r.denominator_type,
            "cohort_size": r.cohort_size,
            "historical_rate_pct": r.historical_rate_pct,
            "predicted_rate_pct": r.predicted_rate_pct,
            "uncertainty_interval": r.uncertainty_interval,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/demand-forecasts")
def get_or_compute_demand_forecasts(
    target_metric: str = Query(default="offers_count"),
    horizon_months: int = Query(default=3, ge=1, le=12),
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    latest = compute_demand_forecast(
        db,
        institution_id=current_user.institution_id,
        target_metric=target_metric,
        horizon_months=horizon_months,
        include_synthetic_demo=include_synthetic_demo,
    )
    history = (
        db.query(PlacementDemandForecast)
        .filter(PlacementDemandForecast.institution_id == current_user.institution_id)
        .order_by(PlacementDemandForecast.created_at.desc())
        .limit(10)
        .all()
    )
    return {
        "latest": latest,
        "history": [serialize_demand_forecast(h) for h in history],
    }


@router.post("/demand-forecasts")
def create_demand_forecast(
    payload: DemandForecastRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_demand_forecast(
        db,
        institution_id=current_user.institution_id,
        target_metric=payload.target_metric,
        horizon_months=payload.horizon_months,
        include_synthetic_demo=payload.include_synthetic_demo,
    )


# ─────────────────────── 5. SUPPORT INTERVENTIONS ───────────────────────


@router.get("/interventions")
def get_interventions(
    review_status: str | None = Query(default=None),
    include_synthetic_demo: bool = Query(default=False),
    auto_refresh: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    if auto_refresh and review_status is None:
        return refresh_interventions(
            db,
            institution_id=current_user.institution_id,
            include_synthetic_demo=include_synthetic_demo,
        )
    return list_interventions(
        db,
        institution_id=current_user.institution_id,
        review_status=review_status,
        include_synthetic_demo=include_synthetic_demo,
    )


@router.post("/interventions/refresh")
def trigger_intervention_refresh(
    include_synthetic_demo: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return refresh_interventions(
        db,
        institution_id=current_user.institution_id,
        include_synthetic_demo=include_synthetic_demo,
    )


@router.get("/interventions/{recommendation_id}")
def get_intervention_detail(
    recommendation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rec = (
        db.query(StudentInterventionRecommendation)
        .filter(StudentInterventionRecommendation.id == recommendation_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Intervention recommendation not found.")
    enforce_tenant_isolation(current_user.institution_id, rec.institution_id)
    stu = db.query(User).filter(User.id == rec.student_id).first()
    return serialize_intervention(rec, stu)


@router.post("/interventions/{recommendation_id}/review")
def review_student_intervention(
    recommendation_id: str,
    payload: InterventionReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return review_intervention(
        db,
        institution_id=current_user.institution_id,
        recommendation_id=recommendation_id,
        actor_admin=current_user,
        review_status=payload.review_status,
        review_note=payload.review_note,
    )
