from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.drive_management_models import (
    ApplicationStatusHistory,
    CompanyRecruiterMembership,
    InterviewSchedule,
    Notification,
    NotificationDeliveryLog,
    PlacementAuditLog,
    PlacementOffer,
    RecruiterAccount,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import (
    ProfileMetric,
    ShowcasePermission,
    StudentPlatformAccount,
    User,
)
from app.models.gap_models import Company
from app.models.recruiter_portal_models import RecruiterFeedback, RecruiterSavedSearch
from app.models.skill_models import Skill, StudentAcademicDetail
from app.schemas.placement import (
    CompanyUpdateRequest,
    InterviewScheduleCreateRequest,
    InterviewScheduleUpdateRequest,
    ManagedDriveCreateRequest,
    ManagedDriveUpdateRequest,
    OfferCreateReleaseRequest,
)
from app.schemas.recruiter_portal import (
    ApplicationStatusTransitionRequest,
    CandidateCompareRequest,
    RecruiterAccountUpdateRequest,
    RecruiterFeedbackSubmitRequest,
    SavedSearchCreateRequest,
)
from app.services.eligibility.evaluator import serialize_evaluation_report
from app.services.placement.application_service import (
    create_or_release_offer,
    schedule_interview,
    update_application_selection_stage,
    update_interview_schedule,
)
from app.services.placement.company_service import (
    assert_recruiter_company_access,
    serialize_company_detail,
)
from app.services.placement.drive_service import (
    create_managed_drive,
    serialize_managed_drive,
    update_drive_and_jd,
)
from app.services.recruiter.portal_service import (
    compare_drive_candidates,
    compute_recruiter_analytics,
    compute_recruiter_dashboard,
    discover_candidates,
    get_recruiter_candidate_profile,
    get_recruiter_context,
    submit_or_update_feedback,
)
from app.services.skills.project_analyzer import sanitize_optional_url

router = APIRouter(prefix="/api/recruiter", tags=["recruiter"])


def _authorize_company_or_403(db: Session, user: User, company_id: str | None, perm: str | None = None) -> None:
    try:
        assert_recruiter_company_access(db, user, company_id, required_perm=perm)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ─────────────────────── 1. EXISTING SHOWCASE & ELIGIBILITY ENDPOINTS (PRESERVED) ───────────────────────

@router.get("/students")
def list_recruiter_eligible_students(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    """List institution students with ONLY backend-permitted showcase profiles."""
    students = (
        db.query(User)
        .filter(
            User.institution_id == current_user.institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        .order_by(User.full_name.asc())
        .all()
    )
    permitted_rows = (
        db.query(ShowcasePermission, StudentPlatformAccount)
        .join(StudentPlatformAccount, StudentPlatformAccount.id == ShowcasePermission.profile_account_id)
        .filter(
            ShowcasePermission.institution_id == current_user.institution_id,
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .all()
    )
    by_student: dict[str, list[dict]] = {}
    for perm, acc in permitted_rows:
        by_student.setdefault(perm.student_id, []).append(
            {
                "profile_id": acc.id,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "verification_status": acc.verification_status,
                "verification_score": acc.verification_score,
                "showcase_as_verified": perm.showcase_as_verified,
                "visibility_label": perm.visibility_label,
            }
        )
    result = []
    for s in students:
        showcased = by_student.get(s.id, [])
        result.append(
            {
                "student_id": s.id,
                "full_name": s.full_name,
                "department": s.department,
                "graduation_year": s.graduation_year,
                "student_roll_no": s.student_roll_no,
                "is_synthetic_demo": s.is_synthetic_demo,
                "showcased_profiles_count": len(showcased),
                "verified_platforms": [p["platform"] for p in showcased if p["showcase_as_verified"]],
            }
        )
    return {"students": result}


@router.get("/students/{student_id}/profiles")
def get_student_showcased_profiles(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    student = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(current_user.institution_id, student.institution_id)

    rows = (
        db.query(StudentPlatformAccount, ShowcasePermission)
        .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(
            StudentPlatformAccount.student_id == student.id,
            StudentPlatformAccount.institution_id == current_user.institution_id,
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .order_by(StudentPlatformAccount.verification_score.desc())
        .all()
    )
    profiles = []
    for acc, perm in rows:
        metrics = (
            db.query(ProfileMetric)
            .filter(ProfileMetric.profile_account_id == acc.id, ProfileMetric.collected_successfully.is_(True))
            .order_by(ProfileMetric.collected_at.desc())
            .all()
        )
        dedup_metrics = {}
        for m in metrics:
            if m.metric_name not in dedup_metrics:
                dedup_metrics[m.metric_name] = {
                    "metric_name": m.metric_name,
                    "metric_value": m.metric_value,
                    "metric_unit": m.metric_unit,
                    "normalized_score": m.normalized_score,
                }
        profiles.append(
            {
                "profile_id": acc.id,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "verification_status": acc.verification_status,
                "verification_level": acc.verification_level,
                "verification_score": acc.verification_score,
                "evidence_coverage": acc.evidence_coverage,
                "ownership_verified": acc.ownership_status in ("VERIFIED", "MANUAL_VERIFIED"),
                "showcase_as_verified": perm.showcase_as_verified,
                "visibility_label": perm.visibility_label,
                "policy_note": perm.policy_reason,
                "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
                "metrics": list(dedup_metrics.values()),
            }
        )
    return {
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "department": student.department,
            "graduation_year": student.graduation_year,
            "student_roll_no": student.student_roll_no,
            "is_synthetic_demo": student.is_synthetic_demo,
        },
        "profiles": profiles,
        "count": len(profiles),
    }


@router.get("/profiles/{profile_id}")
def get_single_showcased_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    row = (
        db.query(StudentPlatformAccount, ShowcasePermission)
        .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(StudentPlatformAccount.id == profile_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Profile not found.")
    acc, perm = row
    enforce_tenant_isolation(current_user.institution_id, acc.institution_id)
    if not perm.can_showcase_to_recruiter:
        raise HTTPException(
            status_code=403,
            detail="Access denied: this student profile is not permitted for recruiter showcase.",
        )
    return {
        "profile_id": acc.id,
        "student_id": acc.student_id,
        "platform": acc.platform,
        "username": acc.username,
        "url": acc.normalized_url,
        "verification_status": acc.verification_status,
        "verification_level": acc.verification_level,
        "verification_score": acc.verification_score,
        "evidence_coverage": acc.evidence_coverage,
        "showcase_as_verified": perm.showcase_as_verified,
        "visibility_label": perm.visibility_label,
        "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
    }


@router.get("/drives/{drive_id}/eligible-candidates")
def list_recruiter_eligible_drive_candidates(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    if drive.company_id:
        _authorize_company_or_403(db, current_user, drive.company_id)

    evals = (
        db.query(EligibilityEvaluation, User)
        .join(User, User.id == EligibilityEvaluation.student_id)
        .filter(EligibilityEvaluation.drive_id == drive.id, EligibilityEvaluation.is_latest.is_(True))
        .all()
    )
    cleared = []
    for ev, st in evals:
        rep = serialize_evaluation_report(db, ev, drive=drive, student=st)
        if rep["effective_status"] not in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
            continue
        cleared.append(
            {
                "student_id": st.id,
                "full_name": st.full_name,
                "department": st.department,
                "graduation_year": st.graduation_year,
                "eligibility_status": rep["effective_status"],
                "rule_set_version": rep["rule_set_version"],
                "passed_rules_count": rep["counts"]["passed"],
            }
        )
    return {
        "drive_id": drive.id,
        "company_name": drive.company_name,
        "role_title": drive.role_title,
        "eligible_candidates": cleared,
        "count": len(cleared),
    }


# ─────────────────────── 2. RECRUITER DASHBOARD & ANALYTICS ───────────────────────

@router.get("/dashboard")
def recruiter_dashboard_endpoint(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    role_title: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        return compute_recruiter_dashboard(
            db,
            current_user,
            company_id=company_id,
            drive_id=drive_id,
            role_title=role_title,
            start_date=start_date,
            end_date=end_date,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/analytics")
def recruiter_analytics_endpoint(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        return compute_recruiter_analytics(
            db,
            current_user,
            company_id=company_id,
            drive_id=drive_id,
            start_date=start_date,
            end_date=end_date,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ─────────────────────── 3. COMPANY WORKSPACE ───────────────────────

@router.get("/companies")
def list_recruiter_companies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "companies": [
            {
                **serialize_company_detail(db, comp),
                "my_permissions": {
                    "role_in_company": mem.role_in_company,
                    "can_manage_drives": mem.can_manage_drives,
                    "can_shortlist": mem.can_shortlist,
                    "can_schedule_interviews": mem.can_schedule_interviews,
                    "can_release_offers": mem.can_release_offers,
                },
            }
            for mem, comp in ctx["memberships"]
        ]
    }


@router.get("/companies/{company_id}")
def get_recruiter_company(
    company_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    comp = db.query(Company).filter(Company.id == company_id).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Company not found.")
    enforce_tenant_isolation(current_user.institution_id, comp.institution_id)
    _authorize_company_or_403(db, current_user, comp.id)
    return {"company": serialize_company_detail(db, comp)}


@router.patch("/companies/{company_id}")
def update_recruiter_company(
    company_id: str,
    payload: CompanyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    comp = db.query(Company).filter(Company.id == company_id).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Company not found.")
    enforce_tenant_isolation(current_user.institution_id, comp.institution_id)
    _authorize_company_or_403(db, current_user, comp.id, perm="can_manage_drives")

    # Recruiters may update descriptive fields but NOT verification_status or name
    if payload.industry is not None:
        comp.industry = payload.industry.strip() or None
    if payload.website_url is not None:
        try:
            comp.website_url = sanitize_optional_url(payload.website_url) if payload.website_url else None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.careers_url is not None:
        try:
            comp.careers_url = sanitize_optional_url(payload.careers_url) if payload.careers_url else None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.description is not None:
        comp.description = payload.description.strip() or None
    if payload.location is not None:
        comp.location = payload.location.strip() or None
    if payload.contact_email is not None:
        comp.contact_email = str(payload.contact_email).lower()
    if payload.contact_phone is not None:
        comp.contact_phone = payload.contact_phone.strip() or None

    db.add(
        PlacementAuditLog(
            institution_id=comp.institution_id,
            entity_type="Company",
            entity_id=comp.id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="RECRUITER_COMPANY_UPDATED",
            details={"company": comp.name},
        )
    )
    db.commit()
    return {"company": serialize_company_detail(db, comp)}


# ─────────────────────── 4. PLACEMENT DRIVES ───────────────────────

@router.get("/drives")
def list_recruiter_drives(
    company_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    c_ids = ctx["company_ids"]
    if company_id:
        _authorize_company_or_403(db, current_user, company_id)
        c_ids = [company_id]
    if not c_ids:
        return {"drives": []}
    drives = (
        db.query(PlacementDrive)
        .filter(PlacementDrive.institution_id == current_user.institution_id, PlacementDrive.company_id.in_(c_ids))
        .order_by(PlacementDrive.created_at.desc())
        .all()
    )
    return {"drives": [serialize_managed_drive(db, d) for d in drives]}


@router.get("/drives/{drive_id}")
def get_recruiter_drive(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    _authorize_company_or_403(db, current_user, drive.company_id)
    return {"drive": serialize_managed_drive(db, drive)}


@router.post("/drives", status_code=201)
def create_recruiter_drive(
    payload: ManagedDriveCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        drive = create_managed_drive(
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
    return {"drive": serialize_managed_drive(db, drive)}


@router.patch("/drives/{drive_id}")
def update_recruiter_drive(
    drive_id: str,
    payload: ManagedDriveUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        updated = update_drive_and_jd(
            db,
            current_user,
            drive,
            title=payload.title,
            description=payload.description,
            raw_jd_text=payload.raw_jd_text,
            job_location=payload.job_location,
            work_mode=payload.work_mode,
            compensation_range=payload.compensation_range,
            openings_count=payload.openings_count,
            application_deadline=payload.application_deadline,
            required_skills=payload.required_skills,
            change_reason=payload.change_reason,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": serialize_managed_drive(db, updated)}


# ─────────────────────── 5. CANDIDATE DISCOVERY, PROFILE & COMPARISON ───────────────────────

@router.get("/skills-catalog")
def list_recruiter_skills_catalog(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    skills = db.query(Skill).order_by(Skill.canonical_name.asc()).all()
    return {"skills": [{"id": s.id, "canonical_name": s.canonical_name} for s in skills]}


@router.get("/candidates")
def discover_recruiter_candidates(
    batch: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    min_cgpa: float | None = Query(default=None, ge=0.0, le=10.0),
    target_role: str | None = Query(default=None),
    skill_ids: str | None = Query(default=None, description="Comma-separated normalized skill IDs"),
    min_proficiency: str | None = Query(default=None),
    verified_github: bool = Query(default=False),
    verified_coding: bool = Query(default=False),
    has_projects: bool = Query(default=False),
    has_certifications: bool = Query(default=False),
    has_assessments: bool = Query(default=False),
    drive_id: str | None = Query(default=None),
    eligibility_status: str | None = Query(default=None),
    application_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    parsed_skills = [s.strip() for s in skill_ids.split(",")] if skill_ids else None
    try:
        return discover_candidates(
            db,
            current_user,
            batch=batch,
            branch=branch,
            min_cgpa=min_cgpa,
            target_role=target_role,
            skill_ids=parsed_skills,
            min_proficiency=min_proficiency,
            verified_github=verified_github,
            verified_coding=verified_coding,
            has_projects=has_projects,
            has_certifications=has_certifications,
            has_assessments=has_assessments,
            drive_id=drive_id,
            eligibility_status=eligibility_status,
            application_status=application_status,
            search_query=q,
            page=page,
            page_size=page_size,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/drives/{drive_id}/candidates")
def discover_drive_candidates(
    drive_id: str,
    eligibility_status: str | None = Query(default=None),
    application_status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        return discover_candidates(
            db,
            current_user,
            drive_id=drive_id,
            eligibility_status=eligibility_status,
            application_status=application_status,
            page=page,
            page_size=page_size,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# IMPORTANT: static /candidates/compare must precede /candidates/{student_id}
@router.post("/candidates/compare")
def compare_candidates_endpoint(
    payload: CandidateCompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        return compare_drive_candidates(
            db,
            current_user,
            drive_id=payload.drive_id,
            student_ids=payload.student_ids,
            weights=payload.weights,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/candidates/{student_id}")
def get_candidate_detail_endpoint(
    student_id: str,
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        return get_recruiter_candidate_profile(db, current_user, student_id, drive_id=drive_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/saved-searches")
def list_saved_searches(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    rows = (
        db.query(RecruiterSavedSearch)
        .filter(RecruiterSavedSearch.recruiter_user_id == current_user.id)
        .order_by(RecruiterSavedSearch.created_at.desc())
        .all()
    )
    return {
        "saved_searches": [
            {"id": s.id, "name": s.name, "filters_json": s.filters_json, "created_at": s.created_at.isoformat()}
            for s in rows
        ]
    }


@router.post("/saved-searches", status_code=201)
def save_search_endpoint(
    payload: SavedSearchCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    row = RecruiterSavedSearch(
        institution_id=current_user.institution_id,
        recruiter_user_id=current_user.id,
        name=payload.name.strip(),
        filters_json=payload.filters_json,
    )
    db.add(row)
    db.commit()
    return {"saved_search": {"id": row.id, "name": row.name, "filters_json": row.filters_json}}


# ─────────────────────── 6. APPLICATIONS & FEEDBACK ───────────────────────

@router.get("/applications")
def list_recruiter_applications(
    drive_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    c_ids = ctx["company_ids"]
    if not c_ids:
        return {"applications": []}

    q = (
        db.query(StudentApplication, User, PlacementDrive, StudentAcademicDetail)
        .join(User, User.id == StudentApplication.student_id)
        .join(PlacementDrive, PlacementDrive.id == StudentApplication.drive_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(
            StudentApplication.institution_id == current_user.institution_id,
            PlacementDrive.company_id.in_(c_ids),
        )
    )
    if drive_id:
        drv = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
        if not drv:
            raise HTTPException(status_code=404, detail="Drive not found.")
        _authorize_company_or_403(db, current_user, drv.company_id)
        q = q.filter(StudentApplication.drive_id == drive_id)
    if status:
        q = q.filter(StudentApplication.status == status.upper())

    rows = q.order_by(StudentApplication.applied_at.desc()).all()
    items = []
    for app, stu, drv, acad in rows:
        ev = (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id == drv.id,
                EligibilityEvaluation.student_id == stu.id,
                EligibilityEvaluation.is_latest.is_(True),
            )
            .first()
        )
        items.append(
            {
                "id": app.id,
                "drive_id": drv.id,
                "company_name": drv.company_name,
                "role_title": drv.role_title,
                "student_id": stu.id,
                "student_name": stu.full_name,
                "department": acad.department if acad else stu.department,
                "graduation_year": acad.graduation_year if acad else stu.graduation_year,
                "cgpa": acad.cgpa if acad else None,
                "status": app.status,
                "current_stage": app.current_stage,
                "eligibility_status": ev.status if ev else "UNAVAILABLE",
                "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                "recruiter_feedback": app.recruiter_feedback,
                "rejection_reason": app.rejection_reason,
            }
        )
    return {"applications": items}


@router.get("/applications/{application_id}")
def get_recruiter_application_detail(
    application_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    app_row = db.query(StudentApplication).filter(StudentApplication.id == application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == app_row.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    _authorize_company_or_403(db, current_user, drive.company_id)

    hist = (
        db.query(ApplicationStatusHistory)
        .filter(ApplicationStatusHistory.application_id == app_row.id)
        .order_by(ApplicationStatusHistory.recorded_at.asc())
        .all()
    )
    fbs = (
        db.query(RecruiterFeedback)
        .filter(RecruiterFeedback.application_id == app_row.id)
        .order_by(RecruiterFeedback.updated_at.desc())
        .all()
    )
    return {
        "application": {
            "id": app_row.id,
            "drive_id": app_row.drive_id,
            "student_id": app_row.student_id,
            "status": app_row.status,
            "current_stage": app_row.current_stage,
            "cover_note": app_row.cover_note,
            "recruiter_feedback": app_row.recruiter_feedback,
            "rejection_reason": app_row.rejection_reason,
            "applied_at": app_row.applied_at.isoformat() if app_row.applied_at else None,
            "history": [
                {
                    "previous_status": h.previous_status,
                    "new_status": h.new_status,
                    "actor_role": h.actor_role,
                    "reason": h.reason,
                    "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
                }
                for h in hist
            ],
            "feedback_records": [
                {
                    "id": f.id,
                    "interview_stage": f.interview_stage,
                    "scores": f.scores_json,
                    "overall_recommendation": f.overall_recommendation,
                    "strengths": f.strengths,
                    "improvement_areas": f.improvement_areas,
                    "interview_notes": f.interview_notes,
                    "visible_to_student": f.visible_to_student,
                    "version": f.version,
                }
                for f in fbs
            ],
        }
    }


@router.patch("/applications/{application_id}/status")
def transition_application_status_endpoint(
    application_id: str,
    payload: ApplicationStatusTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Confirmation is required for consequential status changes.")
    app_row = db.query(StudentApplication).filter(StudentApplication.id == application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == app_row.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        updated = update_application_selection_stage(
            db,
            current_user,
            drive,
            app_row,
            new_status=payload.new_status,
            stage_name=payload.stage_name,
            feedback=payload.feedback,
            rejection_reason=payload.rejection_reason,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "application": {
            "id": updated.id,
            "status": updated.status,
            "current_stage": updated.current_stage,
            "recruiter_feedback": updated.recruiter_feedback,
            "rejection_reason": updated.rejection_reason,
        }
    }


@router.post("/applications/{application_id}/feedback", status_code=201)
def submit_feedback_endpoint(
    application_id: str,
    payload: RecruiterFeedbackSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        fb = submit_or_update_feedback(
            db,
            current_user,
            application_id,
            interview_stage=payload.interview_stage,
            scores=payload.scores.model_dump(),
            overall_recommendation=payload.overall_recommendation,
            schedule_id=payload.schedule_id,
            strengths=payload.strengths,
            improvement_areas=payload.improvement_areas,
            interview_notes=payload.interview_notes,
            visible_to_student=payload.visible_to_student,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "feedback": {
            "id": fb.id,
            "application_id": fb.application_id,
            "interview_stage": fb.interview_stage,
            "scores": fb.scores_json,
            "overall_recommendation": fb.overall_recommendation,
            "visible_to_student": fb.visible_to_student,
            "version": fb.version,
        }
    }


@router.get("/feedback")
def list_recruiter_feedback(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    c_ids = ctx["company_ids"]
    if not c_ids:
        return {"feedback": []}
    q = (
        db.query(RecruiterFeedback, User, PlacementDrive)
        .join(User, User.id == RecruiterFeedback.student_id)
        .join(PlacementDrive, PlacementDrive.id == RecruiterFeedback.drive_id)
        .filter(
            RecruiterFeedback.institution_id == current_user.institution_id,
            RecruiterFeedback.company_id.in_(c_ids),
        )
    )
    if drive_id:
        q = q.filter(RecruiterFeedback.drive_id == drive_id)
    rows = q.order_by(RecruiterFeedback.updated_at.desc()).all()
    return {
        "feedback": [
            {
                "id": fb.id,
                "application_id": fb.application_id,
                "drive_id": fb.drive_id,
                "company_name": drv.company_name,
                "role_title": drv.role_title,
                "student_id": stu.id,
                "student_name": stu.full_name,
                "interview_stage": fb.interview_stage,
                "scores": fb.scores_json,
                "overall_recommendation": fb.overall_recommendation,
                "strengths": fb.strengths,
                "improvement_areas": fb.improvement_areas,
                "interview_notes": fb.interview_notes,
                "visible_to_student": fb.visible_to_student,
                "version": fb.version,
                "updated_at": fb.updated_at.isoformat() if fb.updated_at else None,
            }
            for fb, stu, drv in rows
        ]
    }


# ─────────────────────── 7. INTERVIEWS, OFFERS, NOTIFICATIONS & ACCOUNT ───────────────────────

@router.get("/interviews")
def list_recruiter_interviews(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    c_ids = ctx["company_ids"]
    if not c_ids:
        return {"interviews": []}
    q = (
        db.query(InterviewSchedule, PlacementDrive, User)
        .join(PlacementDrive, PlacementDrive.id == InterviewSchedule.drive_id)
        .join(User, User.id == InterviewSchedule.student_id)
        .filter(
            InterviewSchedule.institution_id == current_user.institution_id,
            PlacementDrive.company_id.in_(c_ids),
        )
    )
    if drive_id:
        q = q.filter(InterviewSchedule.drive_id == drive_id)
    rows = q.order_by(InterviewSchedule.start_datetime.asc()).all()
    return {
        "interviews": [
            {
                "id": sc.id,
                "drive_id": sc.drive_id,
                "company_name": drv.company_name,
                "role_title": drv.role_title,
                "application_id": sc.application_id,
                "student_id": sc.student_id,
                "student_name": stu.full_name,
                "round_name": sc.round_name,
                "interview_type": sc.interview_type,
                "start_datetime": sc.start_datetime.isoformat() if sc.start_datetime else None,
                "end_datetime": sc.end_datetime.isoformat() if sc.end_datetime else None,
                "timezone_name": sc.timezone_name,
                "interviewer_name": sc.interviewer_name,
                "location_or_link": sc.location_or_link,
                "schedule_status": sc.schedule_status,
                "assessment_attempt_id": sc.assessment_attempt_id,
            }
            for sc, drv, stu in rows
        ]
    }


@router.post("/interviews", status_code=201)
def create_recruiter_interview(
    payload: InterviewScheduleCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    app_row = db.query(StudentApplication).filter(StudentApplication.id == payload.application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == app_row.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        sc = schedule_interview(
            db,
            current_user,
            drive,
            app_row,
            round_name=payload.round_name,
            interview_type=payload.interview_type,
            start_datetime=payload.start_datetime,
            end_datetime=payload.end_datetime,
            timezone_name=payload.timezone_name,
            interviewer_name=payload.interviewer_name,
            interviewer_email=str(payload.interviewer_email) if payload.interviewer_email else None,
            location_or_link=payload.location_or_link,
            instructions=payload.instructions,
            link_assessment_type=payload.link_assessment_type,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"interview": {"id": sc.id, "schedule_status": sc.schedule_status, "round_name": sc.round_name}}


@router.patch("/interviews/{interview_id}")
def update_recruiter_interview(
    interview_id: str,
    payload: InterviewScheduleUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    sc = db.query(InterviewSchedule).filter(InterviewSchedule.id == interview_id).first()
    if not sc:
        raise HTTPException(status_code=404, detail="Interview schedule not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == sc.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        updated = update_interview_schedule(
            db,
            current_user,
            drive,
            sc,
            schedule_status=payload.schedule_status,
            start_datetime=payload.start_datetime,
            end_datetime=payload.end_datetime,
            location_or_link=payload.location_or_link,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"interview": {"id": updated.id, "schedule_status": updated.schedule_status}}


@router.get("/offers")
def list_recruiter_offers(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    try:
        ctx = get_recruiter_context(db, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    c_ids = ctx["company_ids"]
    if not c_ids:
        return {"offers": []}
    q = (
        db.query(PlacementOffer, User, PlacementDrive)
        .join(User, User.id == PlacementOffer.student_id)
        .join(PlacementDrive, PlacementDrive.id == PlacementOffer.drive_id)
        .filter(
            PlacementOffer.institution_id == current_user.institution_id,
            PlacementDrive.company_id.in_(c_ids),
        )
    )
    if drive_id:
        q = q.filter(PlacementOffer.drive_id == drive_id)
    rows = q.order_by(PlacementOffer.created_at.desc()).all()
    return {
        "offers": [
            {
                "id": off.id,
                "application_id": off.application_id,
                "drive_id": off.drive_id,
                "student_id": off.student_id,
                "student_name": stu.full_name,
                "company_name": off.company_name,
                "role_title": off.role_title,
                "compensation_details": off.compensation_details,
                "offer_status": off.offer_status,
                "offer_date": off.offer_date.isoformat() if off.offer_date else None,
                "expiration_date": off.expiration_date.isoformat() if off.expiration_date else None,
                "decision_at": off.decision_at.isoformat() if off.decision_at else None,
                "decision_note": off.student_decision_note,
            }
            for off, stu, _ in rows
        ]
    }


@router.post("/offers", status_code=201)
def create_recruiter_offer(
    payload: OfferCreateReleaseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    app_row = db.query(StudentApplication).filter(StudentApplication.id == payload.application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == app_row.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        off = create_or_release_offer(
            db,
            current_user,
            drive,
            app_row,
            compensation_details=payload.compensation_details,
            expiration_date=payload.expiration_date,
            supporting_document_url=payload.supporting_document_url,
            release_immediately=payload.release_immediately,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"offer": {"id": off.id, "offer_status": off.offer_status}}


@router.patch("/offers/{offer_id}")
def update_recruiter_offer_status(
    offer_id: str,
    offer_status: str = Query(description="RELEASED | WITHDRAWN | EXPIRED"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    off = db.query(PlacementOffer).filter(PlacementOffer.id == offer_id).first()
    if not off:
        raise HTTPException(status_code=404, detail="Offer not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == off.drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    _authorize_company_or_403(db, current_user, drive.company_id, perm="can_release_offers")

    target = offer_status.strip().upper()
    valid_targets = {
        "DRAFT": {"RELEASED", "WITHDRAWN"},
        "RELEASED": {"WITHDRAWN", "EXPIRED"},
    }
    if target not in valid_targets.get(off.offer_status, set()):
        raise HTTPException(status_code=400, detail=f"Invalid offer transition: {off.offer_status} -> {target}.")
    off.offer_status = target
    db.add(
        PlacementAuditLog(
            institution_id=off.institution_id,
            entity_type="PlacementOffer",
            entity_id=off.id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action=f"OFFER_{target}",
            details={"company": off.company_name},
        )
    )
    db.commit()
    return {"offer": {"id": off.id, "offer_status": off.offer_status}}


@router.get("/notifications")
def list_recruiter_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    rows = (
        db.query(Notification)
        .filter(Notification.recipient_user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "unread_count": sum(1 for n in rows if not n.is_read),
        "notifications": [
            {
                "id": n.id,
                "event_type": n.event_type,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
                "delivery_logs": [
                    {"channel": l.channel, "status": l.status, "detail": l.provider_detail}
                    for l in db.query(NotificationDeliveryLog)
                    .filter(NotificationDeliveryLog.notification_id == n.id)
                    .all()
                ],
            }
            for n in rows
        ],
    }


@router.patch("/notifications/{notification_id}/read")
def read_recruiter_notification(
    notification_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    n = db.query(Notification).filter(Notification.id == notification_id).first()
    if not n or n.recipient_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    n.is_read = True
    db.commit()
    return {"id": n.id, "is_read": True}


@router.get("/account")
def get_recruiter_account(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    acc = db.query(RecruiterAccount).filter(RecruiterAccount.user_id == current_user.id).first()
    logs = (
        db.query(PlacementAuditLog)
        .filter(PlacementAuditLog.actor_user_id == current_user.id)
        .order_by(PlacementAuditLog.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "account": {
            "user_id": current_user.id,
            "full_name": current_user.full_name,
            "email": current_user.email,
            "title": acc.title if acc else None,
            "phone": acc.phone if acc else None,
            "is_active": acc.is_active if acc else current_user.is_active,
        },
        "activity_logs": [
            {
                "id": l.id,
                "action": l.action,
                "entity_type": l.entity_type,
                "entity_id": l.entity_id,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
    }


@router.patch("/account")
def update_recruiter_account(
    payload: RecruiterAccountUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    acc = db.query(RecruiterAccount).filter(RecruiterAccount.user_id == current_user.id).first()
    if acc is None:
        acc = RecruiterAccount(institution_id=current_user.institution_id, user_id=current_user.id)
        db.add(acc)
    if payload.title is not None:
        acc.title = payload.title.strip() or None
    if payload.phone is not None:
        acc.phone = payload.phone.strip() or None
    db.commit()
    return {"account": {"user_id": current_user.id, "title": acc.title, "phone": acc.phone}}
