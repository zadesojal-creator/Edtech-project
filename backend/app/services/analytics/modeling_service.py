from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Optional

import joblib
import numpy as np
from fastapi import HTTPException
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    f1_score,
    mean_absolute_error,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sqlalchemy import func
from sqlalchemy.orm import Session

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
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import PlacementDrive
from app.models.entities import StudentPlatformAccount, User
from app.models.enums import UserRole
from app.models.gap_models import SkillGapAnalysis
from app.models.learning_models import LearningPath
from app.models.skill_models import StudentProfile
from app.services.analytics.data_prep import (
    ACTIVE_DRIVE_STATUSES,
    FEATURE_DESCRIPTIONS,
    FEATURE_NAMES,
    MIN_NEGATIVE_SAMPLES,
    MIN_POSITIVE_SAMPLES,
    MIN_TRAINING_SAMPLES,
    POSITIVE_APPLICATION_STATUSES,
    POSITIVE_OFFER_STATUSES,
    SETTLED_DRIVE_STATUSES,
    _naive_utc,
    build_dataset_snapshot,
    extract_current_features_for_students,
)
from app.services.tnp.dashboard_service import log_tnp_activity


def _audit_and_commit(db: Session, **kwargs) -> None:
    log_tnp_activity(db, **kwargs)
    db.commit()

DEFAULT_MODEL_KEY = "student_placement_offer_readiness"
DEFAULT_TARGET_NAME = "Received at least one released or accepted placement offer within settled drive window"
MIN_DEMAND_FORECAST_MONTHS = 6


def _get_or_create_registry(db: Session, institution_id: str) -> PredictiveModelRegistry:
    reg = (
        db.query(PredictiveModelRegistry)
        .filter(
            PredictiveModelRegistry.institution_id == institution_id,
            PredictiveModelRegistry.model_key == DEFAULT_MODEL_KEY,
        )
        .first()
    )
    if reg is None:
        reg = PredictiveModelRegistry(
            institution_id=institution_id,
            model_key=DEFAULT_MODEL_KEY,
            target_name=DEFAULT_TARGET_NAME,
        )
        db.add(reg)
        db.commit()
        db.refresh(reg)
    return reg


def _build_candidate_pipelines(random_state: int) -> list[tuple[str, str, Pipeline]]:
    def _imputer():
        return SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)

    return [
        (
            "dummy_most_frequent",
            "Majority-class baseline classifier (for honest comparison)",
            Pipeline(
                steps=[
                    ("imputer", _imputer()),
                    ("clf", DummyClassifier(strategy="most_frequent")),
                ]
            ),
        ),
        (
            "logistic_regression",
            "L2-regularized Logistic Regression (balanced class weights)",
            Pipeline(
                steps=[
                    ("imputer", _imputer()),
                    ("scaler", StandardScaler()),
                    (
                        "clf",
                        LogisticRegression(
                            max_iter=1000,
                            class_weight="balanced",
                            random_state=random_state,
                        ),
                    ),
                ]
            ),
        ),
        (
            "decision_tree",
            "Interpretable shallow Decision Tree (max_depth=4)",
            Pipeline(
                steps=[
                    ("imputer", _imputer()),
                    (
                        "clf",
                        DecisionTreeClassifier(
                            max_depth=4,
                            min_samples_leaf=3,
                            class_weight="balanced",
                            random_state=random_state,
                        ),
                    ),
                ]
            ),
        ),
        (
            "random_forest",
            "Bounded Random Forest ensemble (100 trees, max_depth=5)",
            Pipeline(
                steps=[
                    ("imputer", _imputer()),
                    (
                        "clf",
                        RandomForestClassifier(
                            n_estimators=100,
                            max_depth=5,
                            min_samples_leaf=2,
                            class_weight="balanced",
                            random_state=random_state,
                        ),
                    ),
                ]
            ),
        ),
    ]


def _extract_feature_importances(pipeline: Pipeline) -> list[dict[str, Any]]:
    clf = pipeline.named_steps["clf"]
    n_base = len(FEATURE_NAMES)
    raw_weights: np.ndarray
    if hasattr(clf, "coef_"):
        raw_weights = np.abs(clf.coef_[0])
        signed = clf.coef_[0]
    elif hasattr(clf, "feature_importances_"):
        raw_weights = clf.feature_importances_
        signed = clf.feature_importances_
    else:
        return []

    total = float(np.sum(raw_weights[:n_base])) or 1.0
    items = []
    for idx, fname in enumerate(FEATURE_NAMES):
        if idx >= len(raw_weights):
            break
        w = float(raw_weights[idx]) / total
        direction = (
            "positive"
            if (hasattr(clf, "coef_") and float(signed[idx]) >= 0)
            else ("negative" if hasattr(clf, "coef_") else "non_linear")
        )
        items.append(
            {
                "feature": fname,
                "description": FEATURE_DESCRIPTIONS.get(fname, fname),
                "relative_importance": round(w, 4),
                "direction": direction,
            }
        )
    items.sort(key=lambda x: x["relative_importance"], reverse=True)
    return items


def _compute_fairness_report(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    departments: list[str],
    graduation_years: list[Optional[int]],
) -> dict[str, Any]:
    """Evaluate cohort error parity and four-fifths disparate-impact screening."""
    y_pred = (y_prob >= 0.5).astype(int)

    def _group_metrics(labels: list[str]) -> list[dict[str, Any]]:
        unique_vals = sorted(set(labels))
        out = []
        for g in unique_vals:
            mask = np.array([val == g for val in labels], dtype=bool)
            n = int(np.sum(mask))
            if n < 3:
                continue
            yt = y_true[mask]
            yp = y_pred[mask]
            pos_rate = float(np.mean(yp))
            pos_actual = int(np.sum(yt == 1))
            neg_actual = int(np.sum(yt == 0))
            fnr = float(np.sum((yt == 1) & (yp == 0)) / pos_actual) if pos_actual > 0 else None
            fpr = float(np.sum((yt == 0) & (yp == 1)) / neg_actual) if neg_actual > 0 else None
            out.append(
                {
                    "group": g,
                    "sample_size": n,
                    "predicted_positive_rate": round(pos_rate, 4),
                    "false_negative_rate": round(fnr, 4) if fnr is not None else None,
                    "false_positive_rate": round(fpr, 4) if fpr is not None else None,
                }
            )
        return out

    dept_metrics = _group_metrics([d or "Unspecified" for d in departments])
    rates = [m["predicted_positive_rate"] for m in dept_metrics if m["predicted_positive_rate"] is not None]
    impact_ratio = None
    flag = False
    if len(rates) >= 2 and max(rates) > 0:
        impact_ratio = round(min(rates) / max(rates), 4)
        flag = impact_ratio < 0.80

    batch_metrics = _group_metrics([str(y or "Unknown") for y in graduation_years])
    return {
        "department_groups": dept_metrics,
        "graduation_year_groups": batch_metrics,
        "four_fifths_impact_ratio": impact_ratio,
        "disparate_impact_warning": flag,
        "note": (
            "Advisory disparity check across operational cohorts (branch/batch were NOT used as model features). "
            + ("Ratio below 0.80 detected — review before outreach." if flag else "Within 0.80 parity threshold or insufficient subgroup sizes.")
        ),
    }


def train_and_validate_models(
    db: Session,
    *,
    institution_id: str,
    actor_admin: User,
    dataset_snapshot_id: Optional[str] = None,
    observation_cutoff: Optional[datetime] = None,
    outcome_window_days: int = 180,
    include_synthetic_demo: bool = False,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train & cross-validate lightweight Scikit-learn models on real snapshots."""
    if dataset_snapshot_id:
        snapshot = (
            db.query(AnalyticsDatasetSnapshot)
            .filter(
                AnalyticsDatasetSnapshot.id == dataset_snapshot_id,
                AnalyticsDatasetSnapshot.institution_id == institution_id,
            )
            .first()
        )
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Dataset snapshot not found.")
    else:
        snapshot = build_dataset_snapshot(
            db,
            institution_id=institution_id,
            created_by_user_id=actor_admin.id,
            observation_cutoff=observation_cutoff,
            outcome_window_days=outcome_window_days,
            include_synthetic_demo=include_synthetic_demo,
        )

    if (
        snapshot.record_count < MIN_TRAINING_SAMPLES
        or snapshot.positive_count < MIN_POSITIVE_SAMPLES
        or snapshot.negative_count < MIN_NEGATIVE_SAMPLES
    ):
        msg = (
            f"INSUFFICIENT_DATA: Snapshot v{snapshot.version_number} contains {snapshot.record_count} settled rows "
            f"({snapshot.positive_count} positive, {snapshot.negative_count} negative, {snapshot.censored_count} censored). "
            f"Training refused because at least {MIN_TRAINING_SAMPLES} settled rows with >= {MIN_POSITIVE_SAMPLES} positive "
            f"and >= {MIN_NEGATIVE_SAMPLES} negative outcomes are required."
        )
        run = PredictiveTrainingRun(
            institution_id=institution_id,
            dataset_snapshot_id=snapshot.id,
            status="INSUFFICIENT_DATA",
            candidate_results_json=[],
            selected_model_version_id=None,
            message=msg,
            created_by_user_id=actor_admin.id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        _audit_and_commit(
            db,
            admin=actor_admin,
            action="MODEL_TRAINING_BLOCKED_INSUFFICIENT_DATA",
            entity_type="predictive_training_run",
            entity_id=run.id,
            new_value={"snapshot_version": snapshot.version_number, "record_count": snapshot.record_count},
            reason=msg,
        )
        return {
            "status": "INSUFFICIENT_DATA",
            "training_run_id": run.id,
            "snapshot_id": snapshot.id,
            "snapshot_version": snapshot.version_number,
            "message": msg,
            "candidate_results": [],
            "model_version": None,
        }

    rows = snapshot.rows_json or []
    X = np.array(
        [
            [
                np.nan if row["features"].get(fname) is None else float(row["features"][fname])
                for fname in FEATURE_NAMES
            ]
            for row in rows
        ],
        dtype=float,
    )
    y = np.array([int(row["outcome"]) for row in rows], dtype=int)
    depts = [row.get("department") or "Unspecified" for row in rows]
    grad_years = [row.get("graduation_year") for row in rows]

    n_splits = min(5, int(np.sum(y == 1)), int(np.sum(y == 0)))
    n_splits = max(2, n_splits)
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=random_state)

    candidates = _build_candidate_pipelines(random_state=random_state)
    candidate_results: list[dict[str, Any]] = []
    fitted_candidates: dict[str, tuple[Pipeline, dict[str, Any], dict[str, Any]]] = {}

    for algo_key, algo_desc, pipeline in candidates:
        oof_probs = cross_val_predict(pipeline, X, y, cv=cv, method="predict_proba")[:, 1]
        oof_pred = (oof_probs >= 0.5).astype(int)

        metrics = {
            "accuracy": round(float(accuracy_score(y, oof_pred)), 4),
            "precision": round(float(precision_score(y, oof_pred, zero_division=0)), 4),
            "recall": round(float(recall_score(y, oof_pred, zero_division=0)), 4),
            "f1": round(float(f1_score(y, oof_pred, zero_division=0)), 4),
            "roc_auc": round(float(roc_auc_score(y, oof_probs)), 4) if len(np.unique(y)) > 1 else None,
            "brier_score": round(float(brier_score_loss(y, oof_probs)), 4),
            "sample_size": int(len(y)),
            "cv_folds": n_splits,
        }
        fairness = _compute_fairness_report(y, oof_probs, depts, grad_years)
        composite_rank = (metrics["roc_auc"] or 0.0) - 0.5 * metrics["brier_score"]
        candidate_results.append(
            {
                "algorithm": algo_key,
                "description": algo_desc,
                "metrics": metrics,
                "composite_score": round(composite_rank, 4),
                "disparate_impact_warning": fairness["disparate_impact_warning"],
                "four_fifths_impact_ratio": fairness["four_fifths_impact_ratio"],
            }
        )
        fitted_candidates[algo_key] = (pipeline, metrics, fairness)

    # Pick best non-dummy candidate by composite_score
    real_candidates = [c for c in candidate_results if c["algorithm"] != "dummy_most_frequent"]
    best_candidate = max(real_candidates, key=lambda c: c["composite_score"])
    best_algo = best_candidate["algorithm"]
    best_pipeline, best_metrics, best_fairness = fitted_candidates[best_algo]
    best_pipeline.fit(X, y)

    # Compare against baseline explicitly
    baseline_res = next(c for c in candidate_results if c["algorithm"] == "dummy_most_frequent")
    best_metrics["baseline_accuracy"] = baseline_res["metrics"]["accuracy"]
    best_metrics["baseline_brier_score"] = baseline_res["metrics"]["brier_score"]
    best_metrics["beats_baseline_brier"] = best_metrics["brier_score"] < baseline_res["metrics"]["brier_score"]

    importances = _extract_feature_importances(best_pipeline)

    buf = BytesIO()
    joblib.dump({"pipeline": best_pipeline, "feature_names": FEATURE_NAMES}, buf)
    artifact_bytes = buf.getvalue()

    registry = _get_or_create_registry(db, institution_id)
    next_ver = (
        db.query(func.max(PredictiveModelVersion.version_number))
        .filter(PredictiveModelVersion.registry_id == registry.id)
        .scalar()
        or 0
    ) + 1

    limitations_note = (
        f"Trained on {snapshot.record_count} historical settled outcomes ({snapshot.positive_count} positive / {snapshot.negative_count} negative) "
        f"using {n_splits}-fold stratified cross-validation. Advisory readiness estimate only; cannot infer causality or act as an automated rejection gate."
    )
    if not best_metrics["beats_baseline_brier"]:
        limitations_note += " Warning: selected model did not improve Brier calibration over majority-class baseline; review carefully before approval."

    model_version = PredictiveModelVersion(
        registry_id=registry.id,
        institution_id=institution_id,
        dataset_snapshot_id=snapshot.id,
        version_number=int(next_ver),
        algorithm=best_algo,
        feature_list=FEATURE_NAMES,
        metrics_json=best_metrics,
        validation_method=f"{n_splits}-fold StratifiedKFold out-of-fold evaluation",
        fairness_report_json=best_fairness,
        feature_importances_json=importances,
        limitations=limitations_note,
        approval_status="CANDIDATE",
        artifact_bytes=artifact_bytes,
    )
    db.add(model_version)
    db.flush()

    run = PredictiveTrainingRun(
        institution_id=institution_id,
        dataset_snapshot_id=snapshot.id,
        status="COMPLETED",
        candidate_results_json=candidate_results,
        selected_model_version_id=model_version.id,
        message=f"Selected candidate model {best_algo} v{next_ver} (ROC-AUC={best_metrics['roc_auc']}, Brier={best_metrics['brier_score']}). Pending T&P approval.",
        created_by_user_id=actor_admin.id,
    )
    db.add(run)
    db.commit()
    db.refresh(model_version)
    db.refresh(run)

    _audit_and_commit(
        db,
        admin=actor_admin,
        action="TRAINED_PREDICTIVE_MODEL_CANDIDATE",
        entity_type="predictive_model_version",
        entity_id=model_version.id,
        new_value={"algorithm": best_algo, "version": next_ver, "metrics": best_metrics},
    )
    return {
        "status": "COMPLETED",
        "training_run_id": run.id,
        "snapshot_id": snapshot.id,
        "snapshot_version": snapshot.version_number,
        "message": run.message,
        "candidate_results": candidate_results,
        "model_version": serialize_model_version(model_version),
    }


def serialize_model_version(mv: PredictiveModelVersion) -> dict[str, Any]:
    return {
        "id": mv.id,
        "registry_id": mv.registry_id,
        "dataset_snapshot_id": mv.dataset_snapshot_id,
        "version_number": mv.version_number,
        "algorithm": mv.algorithm,
        "feature_list": mv.feature_list,
        "metrics": mv.metrics_json,
        "validation_method": mv.validation_method,
        "fairness_report": mv.fairness_report_json,
        "feature_importances": mv.feature_importances_json,
        "limitations": mv.limitations,
        "approval_status": mv.approval_status,
        "approved_by_user_id": mv.approved_by_user_id,
        "approved_at": mv.approved_at.isoformat() if mv.approved_at else None,
        "created_at": mv.created_at.isoformat() if mv.created_at else None,
    }


def approve_model_version(
    db: Session,
    *,
    institution_id: str,
    model_version_id: str,
    actor_admin: User,
    reason: Optional[str] = None,
) -> dict[str, Any]:
    mv = (
        db.query(PredictiveModelVersion)
        .filter(
            PredictiveModelVersion.id == model_version_id,
            PredictiveModelVersion.institution_id == institution_id,
        )
        .first()
    )
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found.")
    if mv.artifact_bytes is None:
        raise HTTPException(status_code=400, detail="Model version has no serialized artifact.")

    now = datetime.now(timezone.utc)
    # Retire previously approved versions in this registry
    prev_approved = (
        db.query(PredictiveModelVersion)
        .filter(
            PredictiveModelVersion.registry_id == mv.registry_id,
            PredictiveModelVersion.approval_status == "APPROVED",
            PredictiveModelVersion.id != mv.id,
        )
        .all()
    )
    for prev in prev_approved:
        prev.approval_status = "RETIRED"

    prev_status = mv.approval_status
    mv.approval_status = "APPROVED"
    mv.approved_by_user_id = actor_admin.id
    mv.approved_at = now

    reg = db.query(PredictiveModelRegistry).filter(PredictiveModelRegistry.id == mv.registry_id).first()
    if reg:
        reg.current_approved_version_id = mv.id

    db.commit()
    db.refresh(mv)
    _audit_and_commit(
        db,
        admin=actor_admin,
        action="APPROVED_PREDICTIVE_MODEL",
        entity_type="predictive_model_version",
        entity_id=mv.id,
        previous_value={"approval_status": prev_status},
        new_value={"approval_status": "APPROVED", "version_number": mv.version_number},
        reason=reason,
    )
    return serialize_model_version(mv)


def retire_model_version(
    db: Session,
    *,
    institution_id: str,
    model_version_id: str,
    actor_admin: User,
    reason: Optional[str] = None,
) -> dict[str, Any]:
    mv = (
        db.query(PredictiveModelVersion)
        .filter(
            PredictiveModelVersion.id == model_version_id,
            PredictiveModelVersion.institution_id == institution_id,
        )
        .first()
    )
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found.")

    prev_status = mv.approval_status
    mv.approval_status = "RETIRED"
    reg = db.query(PredictiveModelRegistry).filter(PredictiveModelRegistry.id == mv.registry_id).first()
    if reg and reg.current_approved_version_id == mv.id:
        reg.current_approved_version_id = None

    db.commit()
    db.refresh(mv)
    _audit_and_commit(
        db,
        admin=actor_admin,
        action="RETIRED_PREDICTIVE_MODEL",
        entity_type="predictive_model_version",
        entity_id=mv.id,
        previous_value={"approval_status": prev_status},
        new_value={"approval_status": "RETIRED"},
        reason=reason,
    )
    return serialize_model_version(mv)


def generate_student_predictions(
    db: Session,
    *,
    institution_id: str,
    actor_admin: User,
    model_version_id: Optional[str] = None,
    graduation_year: Optional[int] = None,
    department: Optional[str] = None,
    include_synthetic_demo: bool = False,
) -> dict[str, Any]:
    """Generate explainable advisory predictions using ONLY an APPROVED model version."""
    mv: Optional[PredictiveModelVersion] = None
    if model_version_id:
        mv = (
            db.query(PredictiveModelVersion)
            .filter(
                PredictiveModelVersion.id == model_version_id,
                PredictiveModelVersion.institution_id == institution_id,
            )
            .first()
        )
        if mv is None:
            raise HTTPException(status_code=404, detail="Model version not found.")
        if mv.approval_status != "APPROVED":
            raise HTTPException(
                status_code=400,
                detail=f"Model version v{mv.version_number} has status '{mv.approval_status}'. Only APPROVED models may generate predictions.",
            )
    else:
        reg = (
            db.query(PredictiveModelRegistry)
            .filter(
                PredictiveModelRegistry.institution_id == institution_id,
                PredictiveModelRegistry.model_key == DEFAULT_MODEL_KEY,
            )
            .first()
        )
        if reg and reg.current_approved_version_id:
            mv = (
                db.query(PredictiveModelVersion)
                .filter(
                    PredictiveModelVersion.id == reg.current_approved_version_id,
                    PredictiveModelVersion.approval_status == "APPROVED",
                )
                .first()
            )
        if mv is None:
            raise HTTPException(
                status_code=400,
                detail="No APPROVED predictive model is active. Train and approve a validated model before generating predictions.",
            )

    bundle = joblib.load(BytesIO(mv.artifact_bytes))
    pipeline: Pipeline = bundle["pipeline"]
    model_features: list[str] = bundle.get("feature_names") or FEATURE_NAMES
    importances_lookup = {
        item["feature"]: item for item in (mv.feature_importances_json or [])
    }

    student_rows = extract_current_features_for_students(
        db,
        institution_id=institution_id,
        include_synthetic_demo=include_synthetic_demo,
        graduation_year=graduation_year,
        department=department,
    )
    if not student_rows:
        return {
            "status": "INSUFFICIENT_DATA",
            "model_version_id": mv.id,
            "generated_count": 0,
            "predictions": [],
            "cohort_forecasts": [],
        }

    student_ids = [r["student_id"] for r in student_rows]
    db.query(StudentPlacementPrediction).filter(
        StudentPlacementPrediction.institution_id == institution_id,
        StudentPlacementPrediction.student_id.in_(student_ids),
        StudentPlacementPrediction.is_latest.is_(True),
    ).update({"is_latest": False}, synchronize_session=False)

    created_preds: list[StudentPlacementPrediction] = []
    cohort_probs: dict[str, list[float]] = {}
    cohort_totals: dict[str, int] = {}

    for srow in student_rows:
        feats = srow["features"]
        completeness = srow["completeness_pct"]
        cohort_key = f"{srow['graduation_year'] or 'Unknown'} - {srow['department'] or 'Unspecified'}"
        cohort_totals[cohort_key] = cohort_totals.get(cohort_key, 0) + 1

        missing_fields = [fname for fname in model_features if feats.get(fname) is None]
        if completeness < 30.0:
            pred_prob: Optional[float] = None
            readiness_label = "INSUFFICIENT_DATA"
            confidence_note = (
                f"Low feature coverage ({completeness}%): {len(missing_fields)} of {len(model_features)} signals are missing. "
                "Probability withheld instead of guessing."
            )
        else:
            x_vec = np.array(
                [[np.nan if feats.get(fname) is None else float(feats[fname]) for fname in model_features]],
                dtype=float,
            )
            prob = float(pipeline.predict_proba(x_vec)[0, 1])
            pred_prob = round(prob, 4)
            cohort_probs.setdefault(cohort_key, []).append(pred_prob)
            if pred_prob >= 0.70:
                readiness_label = "HIGHER_ESTIMATED_READINESS"
            elif pred_prob >= 0.45:
                readiness_label = "MODERATE_ESTIMATED_READINESS"
            else:
                readiness_label = "ADDITIONAL_SUPPORT_RECOMMENDED"
            confidence_note = (
                f"Feature coverage {completeness}%. Model cross-validation Brier={mv.metrics_json.get('brier_score')}."
            )

        contributing = []
        for fname in model_features:
            val = feats.get(fname)
            imp = importances_lookup.get(fname, {"relative_importance": 0.0, "direction": "unknown"})
            contributing.append(
                {
                    "feature": fname,
                    "value": val,
                    "status": "MISSING" if val is None else "OBSERVED",
                    "relative_importance": imp.get("relative_importance", 0.0),
                    "direction": imp.get("direction", "unknown"),
                }
            )
        contributing.sort(key=lambda c: c["relative_importance"], reverse=True)

        pred = StudentPlacementPrediction(
            institution_id=institution_id,
            model_version_id=mv.id,
            student_id=srow["student_id"],
            prediction_target=DEFAULT_TARGET_NAME,
            predicted_probability=pred_prob,
            readiness_label=readiness_label,
            confidence_note=confidence_note,
            data_completeness_pct=completeness,
            contributing_features={
                "top_factors": contributing[:6],
                "missing_features": missing_fields,
                "anomalies": srow["anomalies"],
            },
            limitations="Advisory institutional support indicator only. Must not be used for automated rejection or exposed to recruiters.",
            is_latest=True,
        )
        db.add(pred)
        created_preds.append(pred)

    # Refresh CohortPlacementForecast summaries
    cohort_forecasts = []
    for cohort_label, total_sz in cohort_totals.items():
        probs = cohort_probs.get(cohort_label, [])
        pred_rate = round(float(np.mean(probs)) * 100.0, 2) if probs else None
        if len(probs) >= 3:
            se = float(np.std(probs, ddof=1) / np.sqrt(len(probs))) * 100.0
            ci = [round(max(0.0, (pred_rate or 0) - 1.96 * se), 2), round(min(100.0, (pred_rate or 0) + 1.96 * se), 2)]
        else:
            ci = None
        cf = CohortPlacementForecast(
            institution_id=institution_id,
            model_version_id=mv.id,
            cohort_label=cohort_label,
            denominator_type="ACTIVE_ELIGIBLE_COHORT_STUDENTS",
            cohort_size=total_sz,
            historical_rate_pct=None,
            predicted_rate_pct=pred_rate,
            uncertainty_interval={"ci_95_pct": ci, "evaluated_students": len(probs)},
            status="READY" if probs else "INSUFFICIENT_DATA",
        )
        db.add(cf)
        cohort_forecasts.append(cf)

    db.commit()
    _audit_and_commit(
        db,
        admin=actor_admin,
        action="GENERATED_PLACEMENT_PREDICTIONS",
        entity_type="predictive_model_version",
        entity_id=mv.id,
        new_value={"generated_count": len(created_preds), "include_synthetic_demo": include_synthetic_demo},
    )
    return {
        "status": "COMPLETED",
        "model_version_id": mv.id,
        "model_version_number": mv.version_number,
        "algorithm": mv.algorithm,
        "generated_count": len(created_preds),
        "predictions": [serialize_student_prediction(p, name_map={r["student_id"]: r for r in student_rows}) for p in created_preds],
        "cohort_forecasts": [
            {
                "id": c.id,
                "cohort_label": c.cohort_label,
                "denominator_type": c.denominator_type,
                "cohort_size": c.cohort_size,
                "predicted_rate_pct": c.predicted_rate_pct,
                "uncertainty_interval": c.uncertainty_interval,
                "status": c.status,
            }
            for c in cohort_forecasts
        ],
    }


def serialize_student_prediction(
    pred: StudentPlacementPrediction,
    name_map: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    meta = (name_map or {}).get(pred.student_id, {})
    return {
        "id": pred.id,
        "model_version_id": pred.model_version_id,
        "student_id": pred.student_id,
        "student_name": meta.get("student_name"),
        "student_roll_no": meta.get("student_roll_no"),
        "department": meta.get("department"),
        "graduation_year": meta.get("graduation_year"),
        "prediction_target": pred.prediction_target,
        "predicted_probability": pred.predicted_probability,
        "readiness_label": pred.readiness_label,
        "confidence_note": pred.confidence_note,
        "data_completeness_pct": pred.data_completeness_pct,
        "contributing_features": pred.contributing_features,
        "limitations": pred.limitations,
        "is_latest": pred.is_latest,
        "predicted_at": pred.predicted_at.isoformat() if pred.predicted_at else None,
    }


def compute_demand_forecast(
    db: Session,
    *,
    institution_id: str,
    target_metric: str = "offers_count",
    horizon_months: int = 3,
    include_synthetic_demo: bool = False,
) -> dict[str, Any]:
    """Forecast monthly placement demand only when >= 6 monthly periods exist."""
    students = (
        db.query(User)
        .filter(
            User.institution_id == institution_id,
            User.role == UserRole.STUDENT.value,
            User.is_active.is_(True),
        )
        .all()
    )
    if not include_synthetic_demo:
        students = [s for s in students if not s.is_synthetic_demo]
    student_ids = {s.id for s in students}

    monthly_counts: dict[str, int] = {}
    if target_metric == "drives_count":
        drives = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id).all()
        for d in drives:
            dt = _naive_utc(d.created_at)
            if dt:
                m = dt.strftime("%Y-%m")
                monthly_counts[m] = monthly_counts.get(m, 0) + 1
    elif target_metric == "applications_count":
        apps = (
            db.query(StudentApplication)
            .filter(
                StudentApplication.institution_id == institution_id,
                StudentApplication.status != "WITHDRAWN",
            )
            .all()
        )
        for a in apps:
            if a.student_id not in student_ids:
                continue
            dt = _naive_utc(a.applied_at)
            if dt:
                m = dt.strftime("%Y-%m")
                monthly_counts[m] = monthly_counts.get(m, 0) + 1
    else:
        offers = (
            db.query(PlacementOffer)
            .filter(PlacementOffer.institution_id == institution_id)
            .all()
        )
        for o in offers:
            if o.student_id not in student_ids:
                continue
            if target_metric == "accepted_offers_count" and o.offer_status != "ACCEPTED":
                continue
            if target_metric == "offers_count" and o.offer_status not in {"RELEASED", "ACCEPTED", "REJECTED", "EXPIRED"}:
                continue
            dt = _naive_utc(o.offer_date) or _naive_utc(o.created_at)
            if dt:
                m = dt.strftime("%Y-%m")
                monthly_counts[m] = monthly_counts.get(m, 0) + 1

    sorted_months = sorted(monthly_counts.keys())
    hist_series = [{"month": m, "value": monthly_counts[m]} for m in sorted_months]

    if len(hist_series) < MIN_DEMAND_FORECAST_MONTHS:
        assumptions = (
            f"INSUFFICIENT_DATA: Found {len(hist_series)} monthly historical periods for '{target_metric}'. "
            f"At least {MIN_DEMAND_FORECAST_MONTHS} monthly periods are required for time-series forecasting."
        )
        rec = PlacementDemandForecast(
            institution_id=institution_id,
            target_metric=target_metric,
            horizon_months=horizon_months,
            historical_series_json=hist_series,
            forecast_series_json=[],
            baseline_mae=None,
            model_mae=None,
            status="INSUFFICIENT_DATA",
            assumptions=assumptions,
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return serialize_demand_forecast(rec)

    # Expanding-window backtest on last min(3, n//3) points comparing naive persistence vs LinearRegression
    y_vals = np.array([pt["value"] for pt in hist_series], dtype=float)
    x_idx = np.arange(len(y_vals), dtype=float).reshape(-1, 1)
    val_k = max(1, min(3, len(y_vals) // 3))
    naive_preds = []
    lr_preds = []
    actuals = []
    for i in range(len(y_vals) - val_k, len(y_vals)):
        naive_preds.append(y_vals[i - 1])
        lr = LinearRegression().fit(x_idx[:i], y_vals[:i])
        lr_preds.append(max(0.0, float(lr.predict(x_idx[i : i + 1])[0])))
        actuals.append(y_vals[i])

    baseline_mae = round(float(mean_absolute_error(actuals, naive_preds)), 4)
    model_mae = round(float(mean_absolute_error(actuals, lr_preds)), 4)

    full_lr = LinearRegression().fit(x_idx, y_vals)
    last_year, last_month = map(int, sorted_months[-1].split("-"))
    forecast_series = []
    for step in range(1, horizon_months + 1):
        m_num = last_month + step
        yr = last_year + (m_num - 1) // 12
        mo = ((m_num - 1) % 12) + 1
        future_x = np.array([[float(len(y_vals) - 1 + step)]], dtype=float)
        pred_val = round(max(0.0, float(full_lr.predict(future_x)[0])), 2)
        forecast_series.append(
            {
                "month": f"{yr:04d}-{mo:02d}",
                "predicted_value": pred_val,
                "lower_bound": round(max(0.0, pred_val - model_mae), 2),
                "upper_bound": round(pred_val + model_mae, 2),
            }
        )

    rec = PlacementDemandForecast(
        institution_id=institution_id,
        target_metric=target_metric,
        horizon_months=horizon_months,
        historical_series_json=hist_series,
        forecast_series_json=forecast_series,
        baseline_mae=baseline_mae,
        model_mae=model_mae,
        status="READY",
        assumptions=(
            f"Linear trend fitted across {len(hist_series)} observed non-mock monthly periods. "
            f"Backtest MAE={model_mae} vs naive last-month baseline MAE={baseline_mae}."
        ),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return serialize_demand_forecast(rec)


def serialize_demand_forecast(rec: PlacementDemandForecast) -> dict[str, Any]:
    return {
        "id": rec.id,
        "target_metric": rec.target_metric,
        "horizon_months": rec.horizon_months,
        "historical_series": rec.historical_series_json,
        "forecast_series": rec.forecast_series_json,
        "baseline_mae": rec.baseline_mae,
        "model_mae": rec.model_mae,
        "status": rec.status,
        "assumptions": rec.assumptions,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


def refresh_interventions(
    db: Session,
    *,
    institution_id: str,
    include_synthetic_demo: bool = False,
) -> list[dict[str, Any]]:
    """Generate deterministic, neutral support recommendations grounded in real gaps."""
    stu_query = db.query(User).filter(
        User.institution_id == institution_id,
        User.role == UserRole.STUDENT.value,
        User.is_active.is_(True),
    )
    if not include_synthetic_demo:
        stu_query = stu_query.filter(User.is_synthetic_demo.is_(False))
    students = stu_query.all()
    student_ids = [s.id for s in students]
    if not student_ids:
        return []

    profiles = {
        p.student_id: p
        for p in db.query(StudentProfile).filter(StudentProfile.student_id.in_(student_ids)).all()
    }
    accounts_map: dict[str, list[StudentPlatformAccount]] = {}
    for acc in db.query(StudentPlatformAccount).filter(
        StudentPlatformAccount.institution_id == institution_id,
        StudentPlatformAccount.student_id.in_(student_ids),
    ).all():
        accounts_map.setdefault(acc.student_id, []).append(acc)

    attempts_map: dict[str, list[AssessmentAttempt]] = {}
    for at in db.query(AssessmentAttempt).filter(
        AssessmentAttempt.institution_id == institution_id,
        AssessmentAttempt.student_id.in_(student_ids),
        AssessmentAttempt.status == "SUBMITTED",
    ).all():
        attempts_map.setdefault(at.student_id, []).append(at)

    paths_map: dict[str, list[LearningPath]] = {}
    for lp in db.query(LearningPath).filter(
        LearningPath.institution_id == institution_id,
        LearningPath.student_id.in_(student_ids),
    ).all():
        paths_map.setdefault(lp.student_id, []).append(lp)

    gaps_map: dict[str, list[SkillGapAnalysis]] = {}
    for ga in db.query(SkillGapAnalysis).filter(
        SkillGapAnalysis.institution_id == institution_id,
        SkillGapAnalysis.student_id.in_(student_ids),
        SkillGapAnalysis.is_latest.is_(True),
    ).all():
        gaps_map.setdefault(ga.student_id, []).append(ga)

    existing_recs = (
        db.query(StudentInterventionRecommendation)
        .filter(
            StudentInterventionRecommendation.institution_id == institution_id,
            StudentInterventionRecommendation.student_id.in_(student_ids),
        )
        .all()
    )
    existing_by_key = {(r.student_id, r.trigger_code): r for r in existing_recs}

    def _upsert(student_id: str, code: str, affected: str, summary: str, action: str, module: str, triggered: bool):
        rec = existing_by_key.get((student_id, code))
        if triggered:
            if rec is None:
                rec = StudentInterventionRecommendation(
                    institution_id=institution_id,
                    student_id=student_id,
                    trigger_code=code,
                    affected_skill_or_requirement=affected,
                    evidence_summary=summary,
                    recommended_action=action,
                    supporting_module=module,
                    is_already_completed=False,
                    review_status="PENDING_REVIEW",
                )
                db.add(rec)
                existing_by_key[(student_id, code)] = rec
            else:
                rec.evidence_summary = summary
                rec.is_already_completed = False
        elif rec is not None and not rec.is_already_completed:
            rec.is_already_completed = True

    for stu in students:
        prof = profiles.get(stu.id)
        prof_pct = float(prof.completeness_percentage) if prof and prof.completeness_percentage is not None else 0.0
        _upsert(
            stu.id,
            "LOW_PROFILE_COMPLETENESS",
            "Student Skill Profile Completeness",
            f"Recorded profile completeness is {prof_pct:.1f}% (below 50% threshold).",
            "Invite student to complete skill confirmation, projects, and academic record review.",
            "Student Skill Profiling Agent",
            prof is not None and prof_pct < 50.0,
        )

        accs = accounts_map.get(stu.id, [])
        verified_accs = [a for a in accs if a.verification_status == "VERIFIED"]
        _upsert(
            stu.id,
            "UNVERIFIED_EXTERNAL_EVIDENCE",
            "External Platform Ownership & Evidence",
            f"{len(verified_accs)} verified external accounts out of {len(accs)} linked.",
            "Recommend verifying GitHub or coding platform ownership to strengthen employer-ready evidence.",
            "Multi-Platform Profile Verification Agent",
            prof is not None and len(verified_accs) == 0,
        )

        att_list = [a for a in attempts_map.get(stu.id, []) if a.percentage is not None]
        low_att = [a for a in att_list if float(a.percentage) < 50.0]
        _upsert(
            stu.id,
            "LOW_ASSESSMENT_PERFORMANCE",
            "Assessment & Interview Readiness",
            f"{len(low_att)} submitted assessment(s) scored below 50% (latest: {att_list[-1].percentage:.1f}%)." if low_att else "Assessment scores >= 50%.",
            "Assign targeted diagnostic practice module and follow-up mock interview session.",
            "Assessment & Mock Interview Agent",
            len(low_att) > 0,
        )

        lps = paths_map.get(stu.id, [])
        active_low_lp = [lp for lp in lps if float(lp.overall_progress_pct or 0.0) < 40.0]
        _upsert(
            stu.id,
            "STALLED_LEARNING_ROADMAP",
            "Personalized Learning Path Progress",
            f"Active learning roadmap progress at {active_low_lp[0].overall_progress_pct:.1f}%." if active_low_lp else "Learning roadmap progressing.",
            "Schedule mentor check-in to unblock foundational learning objectives and mini-projects.",
            "Personalized Learning Path Agent",
            len(active_low_lp) > 0,
        )

        gaps = gaps_map.get(stu.id, [])
        low_cov_gaps = [g for g in gaps if float(g.mandatory_coverage_pct or 0.0) < 50.0]
        _upsert(
            stu.id,
            "MANDATORY_ROLE_SKILL_GAP",
            low_cov_gaps[0].target_role_title if low_cov_gaps else "Target Role Mandatory Skills",
            f"Mandatory skill coverage for {low_cov_gaps[0].target_role_title} is {low_cov_gaps[0].mandatory_coverage_pct:.1f}%." if low_cov_gaps else "Mandatory coverage adequate.",
            "Review prioritized mandatory missing skills and link practical learning exercises.",
            "Industry Skill Gap Analysis Agent",
            len(low_cov_gaps) > 0,
        )

    db.commit()
    return list_interventions(db, institution_id=institution_id, include_synthetic_demo=include_synthetic_demo)


def list_interventions(
    db: Session,
    *,
    institution_id: str,
    review_status: Optional[str] = None,
    include_synthetic_demo: bool = False,
) -> list[dict[str, Any]]:
    query = (
        db.query(StudentInterventionRecommendation, User)
        .join(User, User.id == StudentInterventionRecommendation.student_id)
        .filter(StudentInterventionRecommendation.institution_id == institution_id)
    )
    if not include_synthetic_demo:
        query = query.filter(User.is_synthetic_demo.is_(False))
    if review_status:
        query = query.filter(StudentInterventionRecommendation.review_status == review_status)
    rows = query.order_by(StudentInterventionRecommendation.created_at.desc()).all()
    return [serialize_intervention(rec, stu) for rec, stu in rows]


def serialize_intervention(rec: StudentInterventionRecommendation, stu: Optional[User] = None) -> dict[str, Any]:
    return {
        "id": rec.id,
        "student_id": rec.student_id,
        "student_name": stu.full_name if stu else None,
        "student_roll_no": stu.student_roll_no if stu else None,
        "department": stu.department if stu else None,
        "graduation_year": stu.graduation_year if stu else None,
        "trigger_code": rec.trigger_code,
        "affected_skill_or_requirement": rec.affected_skill_or_requirement,
        "evidence_summary": rec.evidence_summary,
        "recommended_action": rec.recommended_action,
        "supporting_module": rec.supporting_module,
        "is_already_completed": rec.is_already_completed,
        "review_status": rec.review_status,
        "reviewed_by_user_id": rec.reviewed_by_user_id,
        "review_note": rec.review_note,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


def review_intervention(
    db: Session,
    *,
    institution_id: str,
    recommendation_id: str,
    actor_admin: User,
    review_status: str,
    review_note: Optional[str] = None,
) -> dict[str, Any]:
    rec = (
        db.query(StudentInterventionRecommendation)
        .filter(
            StudentInterventionRecommendation.id == recommendation_id,
            StudentInterventionRecommendation.institution_id == institution_id,
        )
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Intervention recommendation not found.")

    prev_status = rec.review_status
    rec.review_status = review_status
    rec.reviewed_by_user_id = actor_admin.id
    rec.review_note = review_note
    db.commit()
    db.refresh(rec)
    stu = db.query(User).filter(User.id == rec.student_id).first()

    _audit_and_commit(
        db,
        admin=actor_admin,
        action="REVIEWED_STUDENT_INTERVENTION",
        entity_type="student_intervention_recommendation",
        entity_id=rec.id,
        previous_value={"review_status": prev_status},
        new_value={"review_status": review_status},
        reason=review_note,
    )
    return serialize_intervention(rec, stu)


def run_model_monitoring(
    db: Session,
    *,
    institution_id: str,
    model_version_id: str,
    actor_admin: User,
) -> dict[str, Any]:
    """Compare previously emitted predictions for a model version against newly settled outcomes."""
    mv = (
        db.query(PredictiveModelVersion)
        .filter(
            PredictiveModelVersion.id == model_version_id,
            PredictiveModelVersion.institution_id == institution_id,
        )
        .first()
    )
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found.")

    preds = (
        db.query(StudentPlacementPrediction)
        .filter(
            StudentPlacementPrediction.institution_id == institution_id,
            StudentPlacementPrediction.model_version_id == mv.id,
            StudentPlacementPrediction.predicted_probability.isnot(None),
        )
        .all()
    )
    if not preds:
        run = ModelMonitoringRun(
            institution_id=institution_id,
            model_version_id=mv.id,
            evaluated_predictions_count=0,
            realized_outcomes_count=0,
            live_accuracy=None,
            live_brier_score=None,
            drift_flags=["NO_PREDICTIONS_EMITTED"],
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return serialize_monitoring_run(run)

    pred_student_ids = [p.student_id for p in preds]
    drives = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id).all()
    settled_ids = {d.id for d in drives if d.drive_status in SETTLED_DRIVE_STATUSES}
    active_ids = {d.id for d in drives if d.drive_status in ACTIVE_DRIVE_STATUSES}

    offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == institution_id,
            PlacementOffer.student_id.in_(pred_student_ids),
        )
        .all()
    )
    offer_stus = {o.student_id for o in offers if o.offer_status in POSITIVE_OFFER_STATUSES}

    apps = (
        db.query(StudentApplication)
        .filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.student_id.in_(pred_student_ids),
            StudentApplication.status != "WITHDRAWN",
        )
        .all()
    )

    y_true = []
    y_prob = []
    for p in preds:
        s_apps = [a for a in apps if a.student_id == p.student_id]
        if p.student_id in offer_stus or any(
            a.status in POSITIVE_APPLICATION_STATUSES and a.drive_id in settled_ids for a in s_apps
        ):
            y_true.append(1)
            y_prob.append(float(p.predicted_probability))
        elif not any(a.drive_id in active_ids for a in s_apps) and any(
            a.drive_id in settled_ids for a in s_apps
        ):
            y_true.append(0)
            y_prob.append(float(p.predicted_probability))

    drift_flags: list[str] = []
    live_acc: Optional[float] = None
    live_brier: Optional[float] = None
    if len(y_true) == 0:
        drift_flags.append("NO_REALIZED_SETTLED_OUTCOMES_YET")
    else:
        yt_arr = np.array(y_true, dtype=int)
        yp_arr = np.array(y_prob, dtype=float)
        live_acc = round(float(accuracy_score(yt_arr, (yp_arr >= 0.5).astype(int))), 4)
        live_brier = round(float(brier_score_loss(yt_arr, yp_arr)), 4)
        train_brier = (mv.metrics_json or {}).get("brier_score")
        if train_brier is not None and (live_brier - float(train_brier)) > 0.12:
            drift_flags.append(f"BRIER_CALIBRATION_DRIFT (+{round(live_brier - float(train_brier), 3)})")

    run = ModelMonitoringRun(
        institution_id=institution_id,
        model_version_id=mv.id,
        evaluated_predictions_count=len(preds),
        realized_outcomes_count=len(y_true),
        live_accuracy=live_acc,
        live_brier_score=live_brier,
        drift_flags=drift_flags,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    _audit_and_commit(
        db,
        admin=actor_admin,
        action="RAN_PREDICTIVE_MODEL_MONITORING",
        entity_type="model_monitoring_run",
        entity_id=run.id,
        new_value={"realized_outcomes_count": len(y_true), "drift_flags": drift_flags},
    )
    return serialize_monitoring_run(run)


def serialize_monitoring_run(run: ModelMonitoringRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "model_version_id": run.model_version_id,
        "evaluated_predictions_count": run.evaluated_predictions_count,
        "realized_outcomes_count": run.realized_outcomes_count,
        "live_accuracy": run.live_accuracy,
        "live_brier_score": run.live_brier_score,
        "drift_flags": run.drift_flags,
        "checked_at": run.checked_at.isoformat() if run.checked_at else None,
    }
