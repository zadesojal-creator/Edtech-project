from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, get_current_user, require_roles
from app.models.analytics_models import (
    ModelMonitoringRun,
    PredictiveModelVersion,
    PredictiveTrainingRun,
)
from app.models.drive_management_models import CompanyRecruiterMembership
from app.models.entities import User
from app.models.governance_models import (
    GovernanceAuditEvent,
    GovernanceAuditIntegrityCheck,
    GovernanceDecisionExplanation,
    GovernanceFairnessAlert,
    GovernanceFairnessRun,
    GovernancePolicyVersion,
    GovernanceReviewCase,
)
from app.schemas.governance import (
    FairnessAlertReviewRequest,
    FairnessAnalyzeRequest,
    GovernanceReviewCreateRequest,
    PolicyUpdateRequest,
    ReviewAssignRequest,
    ReviewCommentRequest,
    ReviewResolveRequest,
    StudentAppealCreateRequest,
)
from app.services.governance.audit_service import (
    serialize_audit_event,
    serialize_integrity_check,
    sync_existing_audit_streams,
    verify_audit_chain,
)
from app.services.governance.explainability_service import (
    authorize_decision_access,
    build_and_sync_explanations,
    serialize_explanation,
)
from app.services.governance.fairness_service import (
    get_or_create_active_policy,
    review_fairness_alert,
    run_fairness_analysis,
    serialize_fairness_alert,
    serialize_fairness_run,
)
from app.services.governance.review_service import (
    add_review_comment,
    assign_review_case,
    create_review_case,
    resolve_review_case,
    serialize_policy,
    serialize_review_case,
    update_governance_policy,
)

router = APIRouter(prefix="/api/governance", tags=["fairness-explainability-audit"])


# ─────────────────────── 1. OVERVIEW, MODEL MONITORING & POLICIES ───────────────────────


@router.get("/overview")
def get_governance_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    sync_existing_audit_streams(db, institution_id=inst_id)
    build_and_sync_explanations(db, institution_id=inst_id)

    total_events = (
        db.query(GovernanceAuditEvent)
        .filter(GovernanceAuditEvent.institution_id == inst_id)
        .count()
    )
    total_explanations = (
        db.query(GovernanceDecisionExplanation)
        .filter(GovernanceDecisionExplanation.institution_id == inst_id)
        .count()
    )
    open_reviews = (
        db.query(GovernanceReviewCase)
        .filter(
            GovernanceReviewCase.institution_id == inst_id,
            GovernanceReviewCase.status.in_(["OPEN", "ASSIGNED", "UNDER_REVIEW", "NEEDS_INFORMATION"]),
        )
        .count()
    )
    fairness_runs_count = (
        db.query(GovernanceFairnessRun)
        .filter(GovernanceFairnessRun.institution_id == inst_id)
        .count()
    )
    open_fairness_alerts = (
        db.query(GovernanceFairnessAlert)
        .filter(
            GovernanceFairnessAlert.institution_id == inst_id,
            GovernanceFairnessAlert.status.in_(["OPEN", "UNDER_REVIEW"]),
        )
        .count()
    )
    latest_integrity = (
        db.query(GovernanceAuditIntegrityCheck)
        .filter(GovernanceAuditIntegrityCheck.institution_id == inst_id)
        .order_by(GovernanceAuditIntegrityCheck.checked_at.desc())
        .first()
    )
    monitoring_runs = (
        db.query(ModelMonitoringRun)
        .filter(ModelMonitoringRun.institution_id == inst_id)
        .order_by(ModelMonitoringRun.checked_at.desc())
        .limit(10)
        .all()
    )
    model_drift_alerts = sum(
        1
        for m in monitoring_runs
        if any("DRIFT" in str(fl) for fl in (m.drift_flags or []))
    )
    recent_events = (
        db.query(GovernanceAuditEvent)
        .filter(GovernanceAuditEvent.institution_id == inst_id)
        .order_by(GovernanceAuditEvent.sequence_num.desc())
        .limit(10)
        .all()
    )

    return {
        "total_audited_events": total_events,
        "decision_explanations_count": total_explanations,
        "open_review_cases": open_reviews,
        "fairness_analyses_completed": fairness_runs_count,
        "open_fairness_alerts": open_fairness_alerts,
        "audit_integrity_status": latest_integrity.status if latest_integrity else "NOT_YET_VERIFIED",
        "latest_integrity_check": serialize_integrity_check(latest_integrity) if latest_integrity else None,
        "model_monitoring_alerts": model_drift_alerts,
        "recent_events": [serialize_audit_event(e) for e in recent_events],
    }


@router.get("/model-monitoring")
def get_model_fairness_and_monitoring(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    models = (
        db.query(PredictiveModelVersion)
        .filter(PredictiveModelVersion.institution_id == inst_id)
        .order_by(PredictiveModelVersion.version_number.desc())
        .all()
    )
    runs = (
        db.query(PredictiveTrainingRun)
        .filter(PredictiveTrainingRun.institution_id == inst_id)
        .order_by(PredictiveTrainingRun.created_at.desc())
        .limit(10)
        .all()
    )
    mon_runs = (
        db.query(ModelMonitoringRun)
        .filter(ModelMonitoringRun.institution_id == inst_id)
        .order_by(ModelMonitoringRun.checked_at.desc())
        .limit(20)
        .all()
    )
    return {
        "status": "READY" if models else "INSUFFICIENT_DATA",
        "message": (
            f"Monitoring {len(models)} persisted predictive model version(s)."
            if models
            else "INSUFFICIENT_DATA: No trained predictive models exist yet in this institution."
        ),
        "model_versions": [
            {
                "id": m.id,
                "version_number": m.version_number,
                "algorithm": m.algorithm,
                "approval_status": m.approval_status,
                "validation_method": m.validation_method,
                "metrics": m.metrics_json,
                "fairness_report": m.fairness_report_json,
                "limitations": m.limitations,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in models
        ],
        "training_runs": [
            {
                "id": r.id,
                "status": r.status,
                "message": r.message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ],
        "monitoring_runs": [
            {
                "id": mr.id,
                "model_version_id": mr.model_version_id,
                "evaluated_predictions_count": mr.evaluated_predictions_count,
                "realized_outcomes_count": mr.realized_outcomes_count,
                "live_accuracy": mr.live_accuracy,
                "live_brier_score": mr.live_brier_score,
                "drift_flags": mr.drift_flags,
                "checked_at": mr.checked_at.isoformat() if mr.checked_at else None,
            }
            for mr in mon_runs
        ],
    }


@router.get("/policies")
def get_governance_policies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    active = get_or_create_active_policy(db, inst_id)
    history = (
        db.query(GovernancePolicyVersion)
        .filter(GovernancePolicyVersion.institution_id == inst_id)
        .order_by(GovernancePolicyVersion.version_number.desc())
        .all()
    )
    return {
        "active_policy": serialize_policy(active),
        "history": [serialize_policy(h) for h in history],
    }


@router.put("/policies")
def put_governance_policy(
    payload: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return update_governance_policy(
        db,
        institution_id=current_user.institution_id,
        actor_admin=current_user,
        fairness_min_sample_size=payload.fairness_min_sample_size,
        four_fifths_threshold=payload.four_fifths_threshold,
        audit_retention_days=payload.audit_retention_days,
        recruiter_explanation_redaction=payload.recruiter_explanation_redaction,
        notes=payload.notes,
    )


# ─────────────────────── 2. EXPLAINABILITY FRAMEWORK ───────────────────────


@router.get("/decisions")
def list_decisions(
    decision_type: str | None = Query(default=None),
    source_module: str | None = Query(default=None),
    student_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sync: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inst_id = current_user.institution_id
    if sync:
        build_and_sync_explanations(db, institution_id=inst_id)

    q = db.query(GovernanceDecisionExplanation).filter(
        GovernanceDecisionExplanation.institution_id == inst_id
    )
    redact = False
    if current_user.role == "student":
        q = q.filter(
            GovernanceDecisionExplanation.student_id == current_user.id,
            GovernanceDecisionExplanation.decision_type != "PREDICTIVE_PLACEMENT",
        )
    elif current_user.role == "recruiter":
        redact = True
        comp_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(
                CompanyRecruiterMembership.user_id == current_user.id,
                CompanyRecruiterMembership.is_active.is_(True),
            )
            .all()
        ]
        if not comp_ids:
            return {"total": 0, "limit": limit, "offset": offset, "items": []}
        q = q.filter(
            GovernanceDecisionExplanation.company_id.in_(comp_ids),
            GovernanceDecisionExplanation.decision_type != "PREDICTIVE_PLACEMENT",
        )

    if decision_type:
        q = q.filter(GovernanceDecisionExplanation.decision_type == decision_type)
    if source_module:
        q = q.filter(GovernanceDecisionExplanation.source_module.ilike(f"%{source_module}%"))
    if student_id and current_user.role == "tnp_admin":
        q = q.filter(GovernanceDecisionExplanation.student_id == student_id)

    rows = q.order_by(GovernanceDecisionExplanation.decision_timestamp.desc()).all()
    if search:
        s_low = search.strip().lower()
        rows = [
            r
            for r in rows
            if s_low in r.entity_id.lower()
            or s_low in (r.student_id or "").lower()
            or s_low in r.decision_status.lower()
            or s_low in r.decision_type.lower()
        ]

    sliced = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "items": [serialize_explanation(r, redact_for_recruiter=redact) for r in sliced],
    }


@router.get("/decisions/{decision_id}")
def get_decision_detail(
    decision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = db.query(GovernanceDecisionExplanation).filter(GovernanceDecisionExplanation.id == decision_id).first()
    if exp is None:
        raise HTTPException(status_code=404, detail="Decision explanation not found.")
    redact = authorize_decision_access(db, exp, current_user)
    return serialize_explanation(exp, redact_for_recruiter=redact)


@router.get("/decisions/{decision_id}/explanation")
def get_decision_explanation_payload(
    decision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = db.query(GovernanceDecisionExplanation).filter(GovernanceDecisionExplanation.id == decision_id).first()
    if exp is None:
        raise HTTPException(status_code=404, detail="Decision explanation not found.")
    redact = authorize_decision_access(db, exp, current_user)
    reviews = (
        db.query(GovernanceReviewCase)
        .filter(
            GovernanceReviewCase.institution_id == exp.institution_id,
            GovernanceReviewCase.related_decision_id == exp.id,
        )
        .all()
    )
    payload = serialize_explanation(exp, redact_for_recruiter=redact)
    payload["linked_reviews"] = [serialize_review_case(db, r) for r in reviews]
    return payload


@router.get("/entities/{entity_type}/{entity_id}/history")
def get_entity_governance_history(
    entity_type: str,
    entity_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "student")),
):
    inst_id = current_user.institution_id
    sync_existing_audit_streams(db, institution_id=inst_id)
    exps = (
        db.query(GovernanceDecisionExplanation)
        .filter(
            GovernanceDecisionExplanation.institution_id == inst_id,
            GovernanceDecisionExplanation.entity_type == entity_type,
            GovernanceDecisionExplanation.entity_id == entity_id,
        )
        .all()
    )
    if current_user.role == "student":
        for e in exps:
            authorize_decision_access(db, e, current_user)
        if not exps and entity_id != current_user.id:
            raise HTTPException(status_code=403, detail="Students can view history only for their own entities.")

    events = (
        db.query(GovernanceAuditEvent)
        .filter(
            GovernanceAuditEvent.institution_id == inst_id,
            GovernanceAuditEvent.entity_type == entity_type,
            GovernanceAuditEvent.entity_id == entity_id,
        )
        .order_by(GovernanceAuditEvent.sequence_num.asc())
        .all()
    )
    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "explanations": [serialize_explanation(e) for e in exps],
        "audit_events": [serialize_audit_event(ev) for ev in events],
    }


# ─────────────────────── 3. FAIRNESS MONITORING ───────────────────────


@router.get("/fairness/dashboard")
def get_fairness_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    runs = (
        db.query(GovernanceFairnessRun)
        .filter(GovernanceFairnessRun.institution_id == inst_id)
        .order_by(GovernanceFairnessRun.created_at.desc())
        .limit(20)
        .all()
    )
    alerts = (
        db.query(GovernanceFairnessAlert)
        .filter(GovernanceFairnessAlert.institution_id == inst_id)
        .order_by(GovernanceFairnessAlert.created_at.desc())
        .limit(30)
        .all()
    )
    policy = get_or_create_active_policy(db, inst_id)
    return {
        "policy": serialize_policy(policy),
        "latest_run": serialize_fairness_run(runs[0]) if runs else None,
        "runs": [serialize_fairness_run(r) for r in runs],
        "alerts": [serialize_fairness_alert(a) for a in alerts],
    }


@router.post("/fairness/analyze")
def trigger_fairness_analysis(
    payload: FairnessAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return run_fairness_analysis(
        db,
        institution_id=current_user.institution_id,
        actor_user=current_user,
        outcome_metric=payload.outcome_metric,
        grouping_attribute=payload.grouping_attribute,
        reference_group=payload.reference_group,
        min_sample_size=payload.min_sample_size,
        disparity_threshold=payload.disparity_threshold,
        include_synthetic_demo=payload.include_synthetic_demo,
    )


@router.get("/fairness/reports")
def list_fairness_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    runs = (
        db.query(GovernanceFairnessRun)
        .filter(GovernanceFairnessRun.institution_id == current_user.institution_id)
        .order_by(GovernanceFairnessRun.created_at.desc())
        .all()
    )
    return [serialize_fairness_run(r) for r in runs]


@router.get("/fairness/reports/{report_id}")
def get_fairness_report_detail(
    report_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    run = db.query(GovernanceFairnessRun).filter(GovernanceFairnessRun.id == report_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Fairness report not found.")
    enforce_tenant_isolation(current_user.institution_id, run.institution_id)
    alerts = db.query(GovernanceFairnessAlert).filter(GovernanceFairnessAlert.run_id == run.id).all()
    out = serialize_fairness_run(run)
    out["alerts"] = [serialize_fairness_alert(a) for a in alerts]
    return out


@router.get("/fairness/alerts")
def list_fairness_alerts(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    q = db.query(GovernanceFairnessAlert).filter(
        GovernanceFairnessAlert.institution_id == current_user.institution_id
    )
    if status:
        q = q.filter(GovernanceFairnessAlert.status == status)
    return [serialize_fairness_alert(a) for a in q.order_by(GovernanceFairnessAlert.created_at.desc()).all()]


@router.post("/fairness/alerts/{alert_id}/review")
def review_fairness_alert_endpoint(
    alert_id: str,
    payload: FairnessAlertReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return review_fairness_alert(
        db,
        institution_id=current_user.institution_id,
        alert_id=alert_id,
        actor_user=current_user,
        status=payload.status,
        review_note=payload.review_note,
    )


# ─────────────────────── 4. AUDIT TRAIL & INTEGRITY VERIFICATION ───────────────────────


@router.get("/audit/events")
def list_audit_events(
    action: str | None = Query(default=None),
    source_module: str | None = Query(default=None),
    actor_role: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sync: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    if sync:
        sync_existing_audit_streams(db, institution_id=inst_id)

    q = db.query(GovernanceAuditEvent).filter(GovernanceAuditEvent.institution_id == inst_id)
    if action:
        q = q.filter(GovernanceAuditEvent.action.ilike(f"%{action}%"))
    if source_module:
        q = q.filter(GovernanceAuditEvent.source_module == source_module)
    if actor_role:
        q = q.filter(GovernanceAuditEvent.actor_role == actor_role)
    if entity_type:
        q = q.filter(GovernanceAuditEvent.entity_type == entity_type)

    rows = q.order_by(GovernanceAuditEvent.sequence_num.desc()).all()
    if search:
        s_low = search.strip().lower()
        rows = [
            r
            for r in rows
            if s_low in r.action.lower()
            or s_low in r.entity_id.lower()
            or s_low in (r.reason or "").lower()
            or s_low in r.integrity_hash.lower()
        ]
    sliced = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "items": [serialize_audit_event(e) for e in sliced],
    }


@router.get("/audit/events/{event_id}")
def get_audit_event_detail(
    event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    evt = db.query(GovernanceAuditEvent).filter(GovernanceAuditEvent.id == event_id).first()
    if evt is None:
        raise HTTPException(status_code=404, detail="Audit event not found.")
    enforce_tenant_isolation(current_user.institution_id, evt.institution_id)
    return serialize_audit_event(evt)


@router.post("/audit/verify-chain")
def verify_audit_chain_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    sync_existing_audit_streams(db, institution_id=current_user.institution_id)
    return verify_audit_chain(
        db,
        institution_id=current_user.institution_id,
        checked_by_user_id=current_user.id,
    )


@router.get("/audit/integrity-reports")
def list_integrity_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(GovernanceAuditIntegrityCheck)
        .filter(GovernanceAuditIntegrityCheck.institution_id == current_user.institution_id)
        .order_by(GovernanceAuditIntegrityCheck.checked_at.desc())
        .limit(20)
        .all()
    )
    return [serialize_integrity_check(r) for r in rows]


# ─────────────────────── 5. REVIEWS & APPEALS ───────────────────────


@router.get("/reviews")
def list_governance_reviews(
    status: str | None = Query(default=None),
    trigger_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "student")),
):
    q = db.query(GovernanceReviewCase).filter(
        GovernanceReviewCase.institution_id == current_user.institution_id
    )
    if current_user.role == "student":
        q = q.filter(GovernanceReviewCase.student_id == current_user.id)
    if status:
        q = q.filter(GovernanceReviewCase.status == status)
    if trigger_type:
        q = q.filter(GovernanceReviewCase.trigger_type == trigger_type)
    rows = q.order_by(GovernanceReviewCase.created_at.desc()).all()
    return [serialize_review_case(db, r) for r in rows]


@router.post("/reviews", status_code=201)
def create_governance_review(
    payload: GovernanceReviewCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return create_review_case(
        db,
        institution_id=current_user.institution_id,
        actor_user=current_user,
        trigger_type=payload.trigger_type,
        priority=payload.priority,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        title=payload.title,
        description=payload.description,
        related_decision_id=payload.related_decision_id,
        student_id=payload.student_id,
        evidence_references=payload.evidence_references,
    )


@router.post("/appeals", status_code=201)
def submit_student_appeal(
    payload: StudentAppealCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    return create_review_case(
        db,
        institution_id=current_user.institution_id,
        actor_user=current_user,
        trigger_type="STUDENT_APPEAL",
        priority="HIGH",
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        title=payload.title,
        description=payload.description,
        related_decision_id=payload.related_decision_id,
        student_id=current_user.id,
        evidence_references=payload.evidence_references,
    )


@router.get("/reviews/{review_id}")
def get_review_detail(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "student")),
):
    case = db.query(GovernanceReviewCase).filter(GovernanceReviewCase.id == review_id).first()
    if case is None:
        raise HTTPException(status_code=404, detail="Review case not found.")
    enforce_tenant_isolation(current_user.institution_id, case.institution_id)
    if current_user.role == "student" and case.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Students may view only their own appeals.")
    return serialize_review_case(db, case)


@router.post("/reviews/{review_id}/assign")
def assign_review_endpoint(
    review_id: str,
    payload: ReviewAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return assign_review_case(
        db,
        institution_id=current_user.institution_id,
        review_id=review_id,
        actor_admin=current_user,
        assigned_reviewer_id=payload.assigned_reviewer_id,
    )


@router.post("/reviews/{review_id}/comments")
def comment_on_review_endpoint(
    review_id: str,
    payload: ReviewCommentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "student")),
):
    return add_review_comment(
        db,
        institution_id=current_user.institution_id,
        review_id=review_id,
        actor_user=current_user,
        comment=payload.comment,
    )


@router.post("/reviews/{review_id}/resolve")
def resolve_review_endpoint(
    review_id: str,
    payload: ReviewResolveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return resolve_review_case(
        db,
        institution_id=current_user.institution_id,
        review_id=review_id,
        actor_admin=current_user,
        status=payload.status,
        resolution=payload.resolution,
        resolution_reason=payload.resolution_reason,
        new_decision_ref=payload.new_decision_ref,
    )
