from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.assessment_models import AssessmentAttempt, InterviewSession
from app.models.drive_management_models import (
    CompanyRecruiterMembership,
    PlacementOffer,
    RecruiterAccount,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityAppeal, EligibilityEvaluation, PlacementDrive
from app.models.entities import User
from app.models.gap_models import Company
from app.models.tnp_models import (
    MockDriveCampaign,
    MockDriveParticipant,
    TnpAdminActivityLog,
    TnpAnnouncement,
    TnpAnnouncementRecipient,
    TnpReportExport,
    TnpStudentRemark,
)
from app.schemas.placement import ManagedDriveCreateRequest
from app.schemas.tnp import (
    EligibilityDecisionRequest,
    MockDriveCreateRequest,
    MockDriveFeedbackRequest,
    RecruiterApprovalRequest,
    TnpAnnouncementPreviewRequest,
    TnpAnnouncementSendRequest,
    TnpRemarkCreateRequest,
    TnpReportGenerateRequest,
    TnpSettingsUpdateRequest,
)
from app.services.eligibility.evaluator import serialize_evaluation_report
from app.services.eligibility.workflow import (
    create_non_destructive_override,
    request_missing_documents,
    review_student_appeal,
)
from app.services.gap.analytics import compute_industry_and_cohort_analytics
from app.services.learning.roadmap_engine import compute_cohort_learning_analytics
from app.services.placement.company_service import serialize_company_detail
from app.services.placement.drive_service import (
    create_managed_drive,
    serialize_managed_drive,
    transition_drive_status,
)
from app.services.tnp.dashboard_service import (
    compute_placement_outcomes,
    compute_tnp_dashboard,
    get_or_create_tnp_profile,
    get_student_dossier,
    list_students_and_readiness,
    log_tnp_activity,
)
from app.services.tnp.operations_service import (
    build_placement_calendar,
    create_mock_drive_and_assign,
    generate_tnp_report,
    preview_announcement_recipients,
    render_tnp_report_csv,
    render_tnp_report_pdf,
    send_bulk_announcement,
)

router = APIRouter(prefix="/api/tnp", tags=["tnp-dashboard"])


# ─────────────────────── 1. MAIN DASHBOARD & OVERVIEWS ───────────────────────

@router.get("/dashboard")
def get_tnp_dashboard(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    role_title: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_tnp_dashboard(
        db,
        current_user.institution_id,
        batch=batch,
        branch=branch,
        company_id=company_id,
        drive_id=drive_id,
        role_title=role_title,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/dashboard/placement-overview")
def get_tnp_placement_overview(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    dash = compute_tnp_dashboard(db, current_user.institution_id, batch=batch, branch=branch)
    return {
        "placement_overview": dash["placement_overview"],
        "metric_definitions": dash["metric_definitions"],
    }


@router.get("/dashboard/student-readiness")
def get_tnp_student_readiness_overview(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    dash = compute_tnp_dashboard(db, current_user.institution_id, batch=batch, branch=branch)
    return {"student_readiness_overview": dash["student_readiness_overview"]}


@router.get("/dashboard/recruitment-pipeline")
def get_tnp_recruitment_pipeline_overview(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    dash = compute_tnp_dashboard(
        db,
        current_user.institution_id,
        batch=batch,
        branch=branch,
        company_id=company_id,
        drive_id=drive_id,
    )
    return {
        "recruitment_overview": dash["recruitment_overview"],
        "pipeline_breakdown": dash["pipeline_breakdown"],
    }


# ─────────────────────── 2. STUDENT MANAGEMENT & READINESS ───────────────────────

@router.get("/students")
def list_tnp_students(
    q: str | None = Query(default=None),
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    min_cgpa: float | None = Query(default=None, ge=0.0, le=10.0),
    min_completeness: float | None = Query(default=None, ge=0.0, le=100.0),
    verification_status: str | None = Query(default=None),
    has_assessments: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return list_students_and_readiness(
        db,
        current_user.institution_id,
        q=q,
        batch=batch,
        branch=branch,
        min_cgpa=min_cgpa,
        min_completeness=min_completeness,
        verification_status=verification_status,
        has_assessments=has_assessments,
        page=page,
        page_size=page_size,
    )


@router.get("/students/{student_id}")
def get_tnp_student_detail(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        return get_student_dossier(db, current_user.institution_id, student_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/students/{student_id}/readiness")
def get_tnp_student_readiness(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        dossier = get_student_dossier(db, current_user.institution_id, student_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "student": dossier["basic"],
        "indicators": {
            "profile_completeness_pct": dossier["basic"]["completeness_percentage"],
            "skills_count": len(dossier["skills"]),
            "verified_profiles_count": sum(1 for p in dossier["external_profiles"] if p["verification_status"] == "VERIFIED"),
            "assessments_count": len(dossier["assessments"]),
            "learning_paths": dossier["learning_paths"],
            "eligibility_results": [{"drive_id": e["drive_id"], "status": e["effective_status"]} for e in dossier["eligibility"]],
        },
    }


@router.get("/students/{student_id}/placement-history")
def get_tnp_student_placement_history(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        dossier = get_student_dossier(db, current_user.institution_id, student_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"applications": dossier["applications"], "offers": dossier["offers"]}


@router.post("/students/{student_id}/remarks", status_code=201)
def add_tnp_student_remark(
    student_id: str,
    payload: TnpRemarkCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    stu = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not stu:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(current_user.institution_id, stu.institution_id)

    prof = get_or_create_tnp_profile(db, current_user)
    if not prof.can_manage_students:
        raise HTTPException(status_code=403, detail="Lacks student management permission.")

    rm = TnpStudentRemark(
        institution_id=current_user.institution_id,
        student_id=stu.id,
        author_user_id=current_user.id,
        remark_type=payload.remark_type.strip().upper(),
        visibility=payload.visibility.strip().upper(),
        content=payload.content.strip(),
        status="OPEN",
    )
    db.add(rm)
    db.flush()
    log_tnp_activity(
        db,
        admin=current_user,
        action="TNP_STUDENT_REMARK_ADDED",
        entity_type="TnpStudentRemark",
        entity_id=rm.id,
        new_value={"student_id": stu.id, "type": rm.remark_type, "visibility": rm.visibility},
        reason=rm.content[:160],
    )
    db.commit()
    return {"remark": {"id": rm.id, "remark_type": rm.remark_type, "visibility": rm.visibility, "content": rm.content}}


# ─────────────────────── 3. COMPANIES, RECRUITERS & DRIVES ───────────────────────

@router.get("/companies")
def list_tnp_companies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = db.query(Company).filter(Company.institution_id == current_user.institution_id).order_by(Company.name.asc()).all()
    items = []
    for c in rows:
        det = serialize_company_detail(db, c)
        c_drives = db.query(PlacementDrive).filter(PlacementDrive.company_id == c.id).all()
        dids = [d.id for d in c_drives]
        apps_cnt = db.query(StudentApplication).filter(StudentApplication.drive_id.in_(dids)).count() if dids else 0
        acc_cnt = db.query(PlacementOffer).filter(PlacementOffer.drive_id.in_(dids), PlacementOffer.offer_status == "ACCEPTED").count() if dids else 0
        det["active_drives_count"] = sum(1 for d in c_drives if d.drive_status in {"PUBLISHED", "APPLICATION_OPEN", "OPEN", "IN_PROGRESS"})
        det["completed_drives_count"] = sum(1 for d in c_drives if d.drive_status == "COMPLETED")
        det["applications_count"] = apps_cnt
        det["offers_accepted_count"] = acc_cnt
        items.append(det)
    return {"companies": items}


@router.get("/companies/{company_id}")
def get_tnp_company(
    company_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    c = db.query(Company).filter(Company.id == company_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Company not found.")
    enforce_tenant_isolation(current_user.institution_id, c.institution_id)
    return {"company": serialize_company_detail(db, c)}


@router.get("/recruiters")
def list_tnp_recruiters(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(CompanyRecruiterMembership, User, Company, RecruiterAccount)
        .join(User, User.id == CompanyRecruiterMembership.user_id)
        .join(Company, Company.id == CompanyRecruiterMembership.company_id)
        .outerjoin(RecruiterAccount, RecruiterAccount.user_id == User.id)
        .filter(CompanyRecruiterMembership.institution_id == current_user.institution_id)
        .all()
    )
    return {
        "recruiters": [
            {
                "membership_id": m.id,
                "user_id": u.id,
                "full_name": u.full_name,
                "email": u.email,
                "company_id": c.id,
                "company_name": c.name,
                "role_in_company": m.role_in_company,
                "title": acc.title if acc else None,
                "is_active": m.is_active and (acc.is_active if acc else True),
            }
            for m, u, c, acc in rows
        ]
    }


@router.patch("/recruiters/{membership_id}/approval")
def approve_or_toggle_recruiter(
    membership_id: str,
    payload: RecruiterApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    m = db.query(CompanyRecruiterMembership).filter(CompanyRecruiterMembership.id == membership_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Recruiter membership not found.")
    enforce_tenant_isolation(current_user.institution_id, m.institution_id)
    prev = m.is_active
    m.is_active = payload.is_active
    log_tnp_activity(
        db,
        admin=current_user,
        action="RECRUITER_APPROVAL_UPDATED",
        entity_type="CompanyRecruiterMembership",
        entity_id=m.id,
        previous_value={"is_active": prev},
        new_value={"is_active": m.is_active},
        reason=payload.reason or "T&P updated recruiter status",
    )
    db.commit()
    return {"membership_id": m.id, "is_active": m.is_active}


@router.get("/drives")
def list_tnp_drives(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    drives = (
        db.query(PlacementDrive)
        .filter(PlacementDrive.institution_id == current_user.institution_id)
        .order_by(PlacementDrive.created_at.desc())
        .all()
    )
    return {"drives": [serialize_managed_drive(db, d) for d in drives]}


@router.post("/drives", status_code=201)
def create_tnp_drive(
    payload: ManagedDriveCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        drv = create_managed_drive(
            db,
            current_user,
            company_id=payload.company_id,
            title=payload.title,
            role_title=payload.role_title,
            description=payload.description,
            raw_jd_text=payload.raw_jd_text,
            job_location=payload.job_location,
            work_mode=payload.work_mode,
            employment_type=payload.employment_type,
            opportunity_type=payload.opportunity_type,
            eligible_batches=payload.eligible_batches,
            eligible_branches=payload.eligible_branches,
            required_skills=payload.required_skills,
            compensation_range=payload.compensation_range,
            openings_count=payload.openings_count,
            application_open_at=payload.application_open_at,
            application_deadline=payload.application_deadline,
            drive_schedule=payload.drive_schedule,
            policy_allow_insufficient_data_apply=payload.policy_allow_insufficient_data_apply,
            rules=[r.model_dump() for r in payload.rules],
            stages=[s.model_dump() for s in payload.stages],
            submit_for_approval=payload.submit_for_approval,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": serialize_managed_drive(db, drv)}


@router.get("/drives/{drive_id}")
def get_tnp_drive(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    d = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, d.institution_id)
    return {"drive": serialize_managed_drive(db, d)}


@router.post("/drives/{drive_id}/approve")
def approve_tnp_drive(
    drive_id: str,
    publish: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    d = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, d.institution_id)
    try:
        updated = transition_drive_status(db, current_user, d, "APPROVED", notes="Approved via T&P Console")
        if publish:
            updated = transition_drive_status(db, current_user, updated, "PUBLISHED", notes="Published via T&P Console")
        log_tnp_activity(
            db,
            admin=current_user,
            action="TNP_DRIVE_APPROVED",
            entity_type="PlacementDrive",
            entity_id=updated.id,
            new_value={"status": updated.drive_status},
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": serialize_managed_drive(db, updated)}


@router.post("/drives/{drive_id}/reject")
def reject_tnp_drive(
    drive_id: str,
    reason: str = Query(default="Returned to draft / cancelled by T&P Admin"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    d = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, d.institution_id)
    try:
        target = "DRAFT" if d.drive_status == "PENDING_APPROVAL" else "CANCELLED"
        updated = transition_drive_status(db, current_user, d, target, notes=reason)
        log_tnp_activity(
            db,
            admin=current_user,
            action="TNP_DRIVE_REJECTED",
            entity_type="PlacementDrive",
            entity_id=updated.id,
            new_value={"status": updated.drive_status},
            reason=reason,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": serialize_managed_drive(db, updated)}


# ─────────────────────── 4. ELIGIBILITY REVIEW CENTER ───────────────────────

@router.get("/eligibility/reviews")
def list_tnp_eligibility_reviews(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    q = (
        db.query(EligibilityEvaluation)
        .filter(
            EligibilityEvaluation.institution_id == current_user.institution_id,
            EligibilityEvaluation.is_latest.is_(True),
        )
    )
    if status:
        q = q.filter(EligibilityEvaluation.status == status.upper())
    else:
        q = q.filter(EligibilityEvaluation.status.in_(["INSUFFICIENT_DATA", "PENDING_REVIEW", "CONDITIONALLY_ELIGIBLE"]))

    evals = q.order_by(EligibilityEvaluation.evaluated_at.desc()).limit(60).all()
    appeals = (
        db.query(EligibilityAppeal)
        .filter(EligibilityAppeal.institution_id == current_user.institution_id)
        .order_by(EligibilityAppeal.created_at.desc())
        .limit(40)
        .all()
    )
    return {
        "reviews": [serialize_evaluation_report(db, ev) for ev in evals],
        "appeals": [
            {
                "id": a.id,
                "evaluation_id": a.evaluation_id,
                "student_id": a.student_id,
                "reason": a.reason,
                "status": a.status,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in appeals
        ],
    }


@router.get("/eligibility/reviews/{evaluation_id}")
def get_tnp_eligibility_review(
    evaluation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation record not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)
    return {"evaluation": serialize_evaluation_report(db, ev)}


@router.post("/eligibility/reviews/{evaluation_id}/decision")
def apply_tnp_eligibility_decision(
    evaluation_id: str,
    payload: EligibilityDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation record not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)

    prof = get_or_create_tnp_profile(db, current_user)
    if not prof.can_override_eligibility:
        raise HTTPException(status_code=403, detail="Lacks eligibility review override permissions.")

    d_type = payload.decision_type.strip().upper()
    try:
        if d_type == "OVERRIDE":
            if not payload.new_status:
                raise ValueError("new_status is required for OVERRIDE.")
            ov = create_non_destructive_override(
                db,
                ev,
                admin=current_user,
                new_status=payload.new_status,
                reason=payload.reason,
                evidence_reference=payload.evidence_reference,
            )
            log_tnp_activity(
                db,
                admin=current_user,
                action="TNP_ELIGIBILITY_OVERRIDDEN",
                entity_type="EligibilityEvaluation",
                entity_id=ev.id,
                previous_value={"status": ev.status},
                new_value={"status": ov.new_status},
                reason=payload.reason,
            )
            db.commit()
            return {"status": "OVERRIDE_RECORDED", "new_status": ov.new_status}
        elif d_type == "REQUEST_DOCUMENTS":
            rq = request_missing_documents(
                db,
                ev,
                admin=current_user,
                requested_items=payload.requested_items or ["Academic Transcript / Certificate"],
                notes=payload.reason,
            )
            log_tnp_activity(
                db,
                admin=current_user,
                action="TNP_DOCUMENTS_REQUESTED",
                entity_type="EligibilityReviewRequest",
                entity_id=rq.id,
                reason=payload.reason,
            )
            db.commit()
            return {"status": "DOCUMENTS_REQUESTED", "request_id": rq.id}
        elif d_type == "REVIEW_APPEAL":
            if not payload.appeal_id or not payload.appeal_decision:
                raise ValueError("appeal_id and appeal_decision are required for REVIEW_APPEAL.")
            ap = db.query(EligibilityAppeal).filter(EligibilityAppeal.id == payload.appeal_id).first()
            if not ap:
                raise HTTPException(status_code=404, detail="Appeal not found.")
            enforce_tenant_isolation(current_user.institution_id, ap.institution_id)
            updated_ap = review_student_appeal(
                db,
                ap,
                admin=current_user,
                decision=payload.appeal_decision,
                decision_reason=payload.reason,
                override_status=payload.new_status,
            )
            return {"status": "APPEAL_REVIEWED", "appeal_status": updated_ap.status}
        else:
            raise ValueError("Unsupported decision_type.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ─────────────────────── 5. ANALYTICS: ASSESSMENTS, PIPELINE, OUTCOMES, GAPS & LEARNING ───────────────────────

@router.get("/assessments/overview")
def get_tnp_assessments_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    attempts = (
        db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.institution_id == current_user.institution_id)
        .all()
    )
    completed = [a for a in attempts if a.status == "SUBMITTED"]
    in_prog = [a for a in attempts if a.status in {"IN_PROGRESS", "STARTED"}]
    by_type: dict[str, list[float]] = {}
    for a in completed:
        if a.percentage is not None:
            by_type.setdefault(a.assessment_type, []).append(float(a.percentage))
    interview_scores = [
        float(s.overall_score_out_of_10)
        for s in db.query(InterviewSession)
        .join(AssessmentAttempt, AssessmentAttempt.id == InterviewSession.attempt_id)
        .filter(
            AssessmentAttempt.institution_id == current_user.institution_id,
            InterviewSession.overall_score_out_of_10.isnot(None),
        )
        .all()
    ]
    return {
        "total_attempts": len(attempts),
        "completed_attempts": len(completed),
        "pending_or_interrupted_attempts": len(in_prog),
        "completion_rate_pct": round((len(completed) / len(attempts)) * 100.0, 1) if attempts else None,
        "average_by_type_pct": {k: round(sum(v) / len(v), 1) for k, v in by_type.items()},
        "avg_interview_score_out_of_10": round(sum(interview_scores) / len(interview_scores), 2) if interview_scores else None,
    }


@router.get("/placement/pipeline")
def get_tnp_placement_pipeline(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    dash = compute_tnp_dashboard(
        db,
        current_user.institution_id,
        batch=batch,
        branch=branch,
        company_id=company_id,
        drive_id=drive_id,
    )
    return {
        "application_stage_counts": dash["pipeline_breakdown"],
        "unique_student_funnel": {
            "applied": dash["placement_overview"]["applied_unique_students"],
            "shortlisted": dash["placement_overview"]["shortlisted_unique_students"],
            "selected": dash["placement_overview"]["selected_unique_students"],
            "offers_released": dash["placement_overview"]["offers_released_unique_students"],
            "officially_placed": dash["placement_overview"]["placed_accepted_unique_students"],
        },
    }


@router.get("/placement/outcomes")
def get_tnp_placement_outcomes(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    company_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_placement_outcomes(
        db,
        current_user.institution_id,
        batch=batch,
        branch=branch,
        company_id=company_id,
    )


@router.get("/skill-gaps")
def get_tnp_cohort_skill_gaps(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    role: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_industry_and_cohort_analytics(
        db,
        current_user.institution_id,
        department=branch,
        graduation_year=batch,
        role_category=role,
    )


@router.get("/learning-progress")
def get_tnp_cohort_learning_progress(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_cohort_learning_analytics(
        db,
        institution_id=current_user.institution_id,
        department=branch,
        graduation_year=batch,
    )


# ─────────────────────── 6. MOCK PLACEMENT DRIVES (ISOLATED) ───────────────────────

@router.get("/mock-drives")
def list_mock_drives(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    camps = (
        db.query(MockDriveCampaign)
        .filter(MockDriveCampaign.institution_id == current_user.institution_id)
        .order_by(MockDriveCampaign.created_at.desc())
        .all()
    )
    items = []
    for c in camps:
        parts = db.query(MockDriveParticipant).filter(MockDriveParticipant.campaign_id == c.id).all()
        items.append(
            {
                "id": c.id,
                "title": c.title,
                "target_role": c.target_role,
                "company_simulation_label": c.company_simulation_label,
                "required_skills": c.required_skills,
                "include_aptitude": c.include_aptitude,
                "include_coding": c.include_coding,
                "include_interview": c.include_interview,
                "scheduled_at": c.scheduled_at.isoformat() if c.scheduled_at else None,
                "status": c.status,
                "is_mock": True,
                "participants_count": len(parts),
                "completed_count": sum(1 for p in parts if p.participation_status == "COMPLETED"),
            }
        )
    return {"mock_drives": items}


@router.post("/mock-drives", status_code=201)
def create_mock_drive_endpoint(
    payload: MockDriveCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    camp, assigned = create_mock_drive_and_assign(
        db,
        current_user,
        title=payload.title,
        target_role=payload.target_role,
        company_simulation_label=payload.company_simulation_label,
        required_skills=payload.required_skills,
        eligible_batches=payload.eligible_batches,
        eligible_branches=payload.eligible_branches,
        include_aptitude=payload.include_aptitude,
        include_coding=payload.include_coding,
        include_interview=payload.include_interview,
        scheduled_at=payload.scheduled_at,
        student_ids=payload.student_ids,
    )
    return {
        "mock_drive": {
            "id": camp.id,
            "title": camp.title,
            "is_mock": True,
            "assigned_participants": assigned,
        }
    }


@router.get("/mock-drives/{campaign_id}")
def get_mock_drive_detail(
    campaign_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    c = db.query(MockDriveCampaign).filter(MockDriveCampaign.id == campaign_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Mock drive not found.")
    enforce_tenant_isolation(current_user.institution_id, c.institution_id)
    parts = (
        db.query(MockDriveParticipant, User)
        .join(User, User.id == MockDriveParticipant.student_id)
        .filter(MockDriveParticipant.campaign_id == c.id)
        .all()
    )
    return {
        "mock_drive": {"id": c.id, "title": c.title, "target_role": c.target_role, "is_mock": True},
        "participants": [
            {
                "id": p.id,
                "student_id": u.id,
                "student_name": u.full_name,
                "participation_status": p.participation_status,
                "mock_score": p.mock_score,
                "interviewer_feedback": p.interviewer_feedback,
                "aptitude_attempt_id": p.aptitude_attempt_id,
                "coding_attempt_id": p.coding_attempt_id,
                "interview_attempt_id": p.interview_attempt_id,
            }
            for p, u in parts
        ],
    }


@router.patch("/mock-drives/{campaign_id}/participants/{participant_id}")
def update_mock_drive_participant(
    campaign_id: str,
    participant_id: str,
    payload: MockDriveFeedbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    c = db.query(MockDriveCampaign).filter(MockDriveCampaign.id == campaign_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Mock drive not found.")
    enforce_tenant_isolation(current_user.institution_id, c.institution_id)
    p = db.query(MockDriveParticipant).filter(MockDriveParticipant.id == participant_id, MockDriveParticipant.campaign_id == c.id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Participant not found.")
    p.participation_status = payload.participation_status.strip().upper()
    p.interviewer_feedback = payload.interviewer_feedback.strip() if payload.interviewer_feedback else p.interviewer_feedback
    p.mock_score = payload.mock_score if payload.mock_score is not None else p.mock_score
    db.commit()
    return {"participant_id": p.id, "participation_status": p.participation_status, "mock_score": p.mock_score}


# ─────────────────────── 7. BULK ANNOUNCEMENTS, CALENDAR, REPORTS & SETTINGS ───────────────────────

@router.post("/announcements/preview")
def preview_tnp_announcement(
    payload: TnpAnnouncementPreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        recs = preview_announcement_recipients(db, current_user.institution_id, payload.target_type, payload.target_criteria)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "target_type": payload.target_type.upper(),
        "recipient_count": len(recs),
        "sample_recipients": [{"id": s.id, "full_name": s.full_name} for s in recs[:10]],
    }


@router.post("/announcements", status_code=201)
def send_tnp_announcement(
    payload: TnpAnnouncementSendRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        ann = send_bulk_announcement(
            db,
            current_user,
            title=payload.title,
            message=payload.message,
            target_type=payload.target_type,
            target_criteria=payload.target_criteria,
            confirmed=payload.confirmed,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "announcement": {
            "id": ann.id,
            "title": ann.title,
            "target_type": ann.target_type,
            "recipient_count": ann.recipient_count,
            "delivered_in_app_count": ann.delivered_in_app_count,
            "email_status_summary": ann.email_status_summary,
        }
    }


@router.get("/announcements")
def list_tnp_announcements(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(TnpAnnouncement)
        .filter(TnpAnnouncement.institution_id == current_user.institution_id)
        .order_by(TnpAnnouncement.created_at.desc())
        .all()
    )
    return {
        "announcements": [
            {
                "id": a.id,
                "title": a.title,
                "message": a.message,
                "target_type": a.target_type,
                "recipient_count": a.recipient_count,
                "delivered_in_app_count": a.delivered_in_app_count,
                "email_status_summary": a.email_status_summary,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ]
    }


@router.get("/announcements/{announcement_id}/delivery")
def get_tnp_announcement_delivery(
    announcement_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ann = db.query(TnpAnnouncement).filter(TnpAnnouncement.id == announcement_id).first()
    if not ann:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    enforce_tenant_isolation(current_user.institution_id, ann.institution_id)
    recs = db.query(TnpAnnouncementRecipient).filter(TnpAnnouncementRecipient.announcement_id == ann.id).all()
    return {
        "announcement_id": ann.id,
        "recipient_count": ann.recipient_count,
        "delivered_in_app_count": ann.delivered_in_app_count,
        "deliveries": [
            {"student_id": r.student_id, "in_app_status": r.in_app_status, "email_status": r.email_status}
            for r in recs
        ],
    }


@router.get("/calendar")
def get_tnp_calendar(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return build_placement_calendar(
        db,
        current_user.institution_id,
        company_id=company_id,
        drive_id=drive_id,
        event_type=event_type,
        start_date=start_date,
        end_date=end_date,
    )


@router.post("/reports/generate", status_code=201)
def generate_tnp_report_endpoint(
    payload: TnpReportGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        rep = generate_tnp_report(
            db,
            current_user,
            report_type=payload.report_type,
            title=payload.title,
            graduation_year=payload.graduation_year,
            branch=payload.branch,
            academic_year=payload.academic_year,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "report": {
            "id": rep.id,
            "report_type": rep.report_type,
            "title": rep.title,
            "filters_json": rep.filters_json,
            "created_at": rep.created_at.isoformat() if rep.created_at else None,
        }
    }


@router.get("/reports")
def list_tnp_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(TnpReportExport)
        .filter(TnpReportExport.institution_id == current_user.institution_id)
        .order_by(TnpReportExport.created_at.desc())
        .all()
    )
    return {
        "reports": [
            {
                "id": r.id,
                "report_type": r.report_type,
                "title": r.title,
                "filters_json": r.filters_json,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/reports/{report_id}")
def get_tnp_report_detail(
    report_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    r = db.query(TnpReportExport).filter(TnpReportExport.id == report_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found.")
    enforce_tenant_isolation(current_user.institution_id, r.institution_id)
    return {
        "id": r.id,
        "report_type": r.report_type,
        "title": r.title,
        "filters_json": r.filters_json,
        "metric_definitions": r.metric_definitions,
        "report_payload": r.report_payload,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/reports/{report_id}/export")
def export_tnp_report_endpoint(
    report_id: str,
    format: str = Query(default="csv", description="csv | pdf"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    r = db.query(TnpReportExport).filter(TnpReportExport.id == report_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found.")
    enforce_tenant_isolation(current_user.institution_id, r.institution_id)

    prof = get_or_create_tnp_profile(db, current_user)
    if not prof.can_export_reports:
        raise HTTPException(status_code=403, detail="Export permission denied.")

    fmt = format.strip().lower()
    if fmt == "pdf":
        pdf_bytes = render_tnp_report_pdf(r)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="tnp_report_{r.id}.pdf"'},
        )
    csv_text = render_tnp_report_csv(r)
    return StreamingResponse(
        iter([csv_text]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="tnp_report_{r.id}.csv"'},
    )


@router.get("/audit-logs")
def list_tnp_audit_logs(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    logs = (
        db.query(TnpAdminActivityLog)
        .filter(TnpAdminActivityLog.institution_id == current_user.institution_id)
        .order_by(TnpAdminActivityLog.created_at.desc())
        .limit(60)
        .all()
    )
    return {
        "audit_logs": [
            {
                "id": l.id,
                "actor_user_id": l.actor_user_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "entity_type": l.entity_type,
                "entity_id": l.entity_id,
                "previous_value": l.previous_value,
                "new_value": l.new_value,
                "reason": l.reason,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]
    }


@router.get("/settings")
def get_tnp_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    p = get_or_create_tnp_profile(db, current_user)
    db.commit()
    return {
        "profile": {
            "user_id": current_user.id,
            "full_name": current_user.full_name,
            "email": current_user.email,
            "designation": p.designation,
            "department": p.department,
            "phone": p.phone,
            "can_manage_students": p.can_manage_students,
            "can_manage_drives": p.can_manage_drives,
            "can_override_eligibility": p.can_override_eligibility,
            "can_send_announcements": p.can_send_announcements,
            "can_export_reports": p.can_export_reports,
            "preferences_json": p.preferences_json,
        }
    }


@router.patch("/settings")
def update_tnp_settings(
    payload: TnpSettingsUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    p = get_or_create_tnp_profile(db, current_user)
    if payload.designation is not None:
        p.designation = payload.designation.strip() or None
    if payload.department is not None:
        p.department = payload.department.strip() or None
    if payload.phone is not None:
        p.phone = payload.phone.strip() or None
    if payload.preferences_json is not None:
        p.preferences_json = payload.preferences_json
    log_tnp_activity(
        db,
        admin=current_user,
        action="TNP_SETTINGS_UPDATED",
        entity_type="TnpAdminProfile",
        entity_id=p.id,
        new_value={"designation": p.designation, "department": p.department},
    )
    db.commit()
    return {"status": "UPDATED", "designation": p.designation, "department": p.department}
