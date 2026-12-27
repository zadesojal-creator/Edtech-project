import csv
import io
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session
from app.services.skills.storage import (
    delete_object_bytes,
    fetch_object_bytes,
    store_object_bytes,
)

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    ApplicationDocument,
    ApplicationStatusHistory,
    CompanyRecruiterMembership,
    InterviewSchedule,
    Notification,
    NotificationDeliveryLog,
    OfferStatusHistory,
    PlacementAuditLog,
    PlacementDriveApproval,
    PlacementDriveDocument,
    PlacementDriveVersion,
    PlacementOffer,
    RecruiterAccount,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import ShowcasePermission, StudentPlatformAccount, User
from app.models.gap_models import Company, JobDescription
from app.models.skill_models import SkillEvidence, StudentAcademicDetail, StudentSkill
from app.schemas.placement import (
    ApplicationStageUpdateRequest,
    CompanyCreateRequest,
    CompanyUpdateRequest,
    CompanyVerifyToggleRequest,
    DriveTransitionRequest,
    InterviewScheduleCreateRequest,
    InterviewScheduleUpdateRequest,
    ManagedDriveCreateRequest,
    ManagedDriveUpdateRequest,
    OfferCreateReleaseRequest,
    OfferRespondRequest,
    RecruiterInviteRequest,
    RecruiterPermissionUpdateRequest,
    StudentApplyRequest,
    StudentWithdrawRequest,
)
from app.services.eligibility.evaluator import evaluate_student_for_drive, serialize_evaluation_report
from app.services.placement.application_service import (
    apply_to_drive,
    compute_placement_statistics,
    create_or_release_offer,
    respond_to_offer,
    schedule_interview,
    update_application_selection_stage,
    update_interview_schedule,
    withdraw_application,
)
from app.services.placement.company_service import (
    assert_recruiter_company_access,
    create_company,
    invite_recruiter_for_company,
    serialize_company_detail,
    verify_or_toggle_company,
)
from app.services.placement.drive_service import (
    STUDENT_VISIBLE_DRIVE_STATUSES,
    create_managed_drive,
    save_drive_document,
    serialize_managed_drive,
    transition_drive_status,
    update_drive_and_jd,
)
from app.services.skills.project_analyzer import sanitize_optional_url

router = APIRouter(prefix="/api/placement", tags=["placement-drive-management"])


def _get_company_or_404(db: Session, company_id: str, actor: User) -> Company:
    comp = db.query(Company).filter(Company.id == company_id).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Company not found.")
    enforce_tenant_isolation(actor.institution_id, comp.institution_id)
    return comp


def _get_drive_or_404(db: Session, drive_id: str, actor: User) -> PlacementDrive:
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(actor.institution_id, drive.institution_id)
    return drive


def _assert_drive_recruiter_access(db: Session, actor: User, drive: PlacementDrive, perm: str | None = None) -> None:
    if actor.role == "recruiter":
        try:
            assert_recruiter_company_access(db, actor, drive.company_id, required_perm=perm)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc


# ─────────────────────── 1. COMPANY MANAGEMENT ───────────────────────

@router.get("/companies")
def list_companies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    q = db.query(Company).filter(Company.institution_id == current_user.institution_id)
    if current_user.role == "recruiter":
        m_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(
                CompanyRecruiterMembership.user_id == current_user.id,
                CompanyRecruiterMembership.is_active.is_(True),
            )
            .all()
        ]
        if not m_ids:
            return {"companies": []}
        q = q.filter(Company.id.in_(m_ids))
    elif current_user.role == "student":
        q = q.filter(Company.is_active.is_(True), Company.verification_status == "VERIFIED")
    rows = q.order_by(Company.name.asc()).all()
    return {"companies": [serialize_company_detail(db, c) for c in rows]}


@router.post("/companies", status_code=201)
def create_company_endpoint(
    payload: CompanyCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        comp = create_company(
            db,
            current_user,
            name=payload.name,
            industry=payload.industry,
            website_url=payload.website_url,
            careers_url=payload.careers_url,
            description=payload.description,
            location=payload.location,
            contact_email=str(payload.contact_email) if payload.contact_email else None,
            contact_phone=payload.contact_phone,
            contacts=[c.model_dump() for c in payload.contacts],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"company": serialize_company_detail(db, comp)}


@router.patch("/companies/{company_id}")
def update_company_endpoint(
    company_id: str,
    payload: CompanyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    comp = _get_company_or_404(db, company_id, current_user)
    if current_user.role == "recruiter":
        try:
            assert_recruiter_company_access(db, current_user, comp.id, required_perm="can_manage_drives")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    if payload.name is not None:
        comp.name = payload.name.strip()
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
            action="COMPANY_UPDATED",
            details={"name": comp.name},
        )
    )
    db.commit()
    db.refresh(comp)
    return {"company": serialize_company_detail(db, comp)}


@router.patch("/companies/{company_id}/verify")
def verify_toggle_company_endpoint(
    company_id: str,
    payload: CompanyVerifyToggleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    comp = _get_company_or_404(db, company_id, current_user)
    try:
        updated = verify_or_toggle_company(
            db,
            current_user,
            comp,
            verification_status=payload.verification_status,
            is_active=payload.is_active,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"company": serialize_company_detail(db, updated)}


# ─────────────────────── 2. RECRUITER MANAGEMENT ───────────────────────

@router.get("/recruiters")
def list_recruiters(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    memberships = (
        db.query(CompanyRecruiterMembership, User, Company, RecruiterAccount)
        .join(User, User.id == CompanyRecruiterMembership.user_id)
        .join(Company, Company.id == CompanyRecruiterMembership.company_id)
        .outerjoin(RecruiterAccount, RecruiterAccount.user_id == User.id)
        .filter(CompanyRecruiterMembership.institution_id == current_user.institution_id)
        .order_by(Company.name.asc(), User.full_name.asc())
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
                "title": acc.title if acc else None,
                "phone": acc.phone if acc else None,
                "role_in_company": m.role_in_company,
                "is_active": m.is_active and u.is_active,
                "can_manage_drives": m.can_manage_drives,
                "can_shortlist": m.can_shortlist,
                "can_schedule_interviews": m.can_schedule_interviews,
                "can_release_offers": m.can_release_offers,
            }
            for m, u, c, acc in memberships
        ]
    }


@router.post("/recruiters/invite", status_code=201)
def invite_recruiter_endpoint(
    payload: RecruiterInviteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        res = invite_recruiter_for_company(
            db,
            current_user,
            email=str(payload.email),
            full_name=payload.full_name,
            password=payload.password,
            company_id=payload.company_id,
            title=payload.title,
            phone=payload.phone,
            role_in_company=payload.role_in_company,
            can_manage_drives=payload.can_manage_drives,
            can_shortlist=payload.can_shortlist,
            can_schedule_interviews=payload.can_schedule_interviews,
            can_release_offers=payload.can_release_offers,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"recruiter": res}


@router.patch("/recruiters/{membership_id}")
def update_recruiter_permissions(
    membership_id: str,
    payload: RecruiterPermissionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    m = db.query(CompanyRecruiterMembership).filter(CompanyRecruiterMembership.id == membership_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Recruiter membership not found.")
    enforce_tenant_isolation(current_user.institution_id, m.institution_id)

    for field in ("is_active", "role_in_company", "can_manage_drives", "can_shortlist", "can_schedule_interviews", "can_release_offers"):
        val = getattr(payload, field)
        if val is not None:
            setattr(m, field, val)

    db.add(
        PlacementAuditLog(
            institution_id=m.institution_id,
            entity_type="CompanyRecruiterMembership",
            entity_id=m.id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="RECRUITER_PERMISSIONS_UPDATED",
            details=payload.model_dump(exclude_none=True),
        )
    )
    db.commit()
    return {
        "membership_id": m.id,
        "is_active": m.is_active,
        "role_in_company": m.role_in_company,
        "can_manage_drives": m.can_manage_drives,
        "can_shortlist": m.can_shortlist,
        "can_schedule_interviews": m.can_schedule_interviews,
        "can_release_offers": m.can_release_offers,
    }


# ─────────────────────── 3. PLACEMENT DRIVES ───────────────────────

@router.get("/drives")
def list_managed_drives(
    company_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == current_user.institution_id)
    if current_user.role == "recruiter":
        c_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(
                CompanyRecruiterMembership.user_id == current_user.id,
                CompanyRecruiterMembership.is_active.is_(True),
            )
            .all()
        ]
        if not c_ids:
            return {"drives": []}
        q = q.filter(PlacementDrive.company_id.in_(c_ids))
    elif current_user.role == "student":
        q = q.filter(PlacementDrive.drive_status.in_(list(STUDENT_VISIBLE_DRIVE_STATUSES)))

    if company_id:
        q = q.filter(PlacementDrive.company_id == company_id)
    if status:
        q = q.filter(PlacementDrive.drive_status == status.upper())

    drives = q.order_by(PlacementDrive.created_at.desc()).all()
    items = [serialize_managed_drive(db, d) for d in drives]

    if current_user.role == "student":
        apps = {
            a.drive_id: a
            for a in db.query(StudentApplication)
            .filter(StudentApplication.student_id == current_user.id)
            .all()
        }
        evals = {
            e.drive_id: e
            for e in db.query(EligibilityEvaluation)
            .filter(EligibilityEvaluation.student_id == current_user.id, EligibilityEvaluation.is_latest.is_(True))
            .all()
        }
        drives_by_id = {d.id: d for d in drives}
        for item in items:
            app = apps.get(item["id"])
            ev = evals.get(item["id"])
            if ev is None and item["id"] in drives_by_id:
                try:
                    ev = evaluate_student_for_drive(db, current_user, drives_by_id[item["id"]], actor=current_user)
                except ValueError:
                    ev = None
            item["my_application"] = (
                {
                    "id": app.id,
                    "status": app.status,
                    "current_stage": app.current_stage,
                    "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                    "recruiter_feedback": app.recruiter_feedback,
                    "rejection_reason": app.rejection_reason,
                }
                if app
                else None
            )
            item["my_eligibility"] = serialize_evaluation_report(db, ev) if ev else None

    return {"drives": items}


@router.post("/drives", status_code=201)
def create_managed_drive_endpoint(
    payload: ManagedDriveCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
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
def update_managed_drive_endpoint(
    drive_id: str,
    payload: ManagedDriveUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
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


@router.post("/drives/{drive_id}/transition")
def transition_drive_endpoint(
    drive_id: str,
    payload: DriveTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    try:
        updated = transition_drive_status(db, current_user, drive, payload.target_status, notes=payload.notes)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": serialize_managed_drive(db, updated)}


@router.get("/drives/{drive_id}/history")
def get_drive_history(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    _assert_drive_recruiter_access(db, current_user, drive)
    versions = (
        db.query(PlacementDriveVersion)
        .filter(PlacementDriveVersion.drive_id == drive.id)
        .order_by(PlacementDriveVersion.version_number.desc())
        .all()
    )
    approvals = (
        db.query(PlacementDriveApproval)
        .filter(PlacementDriveApproval.drive_id == drive.id)
        .order_by(PlacementDriveApproval.created_at.desc())
        .all()
    )
    docs = (
        db.query(PlacementDriveDocument)
        .filter(PlacementDriveDocument.drive_id == drive.id)
        .order_by(PlacementDriveDocument.created_at.desc())
        .all()
    )
    return {
        "drive_id": drive.id,
        "versions": [
            {
                "version_number": v.version_number,
                "change_reason": v.change_reason,
                "snapshot": v.snapshot,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in versions
        ],
        "approvals": [
            {
                "id": a.id,
                "action": a.action,
                "actor_role": a.actor_role,
                "notes": a.notes,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in approvals
        ],
        "documents": [
            {
                "id": d.id,
                "file_name": d.title,
                "document_type": d.document_type,
                "size_bytes": len(d.file_bytes or b""),
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
    }


@router.post("/drives/{drive_id}/documents", status_code=201)
async def upload_drive_document(
    drive_id: str,
    document_type: str = Form(default="JOB_DESCRIPTION"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    max_bytes = 5_242_880
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(status_code=400, detail="Document exceeds 5 MB upload limit.")
    orig_name = file.filename or "document.pdf"
    ext = "." + orig_name.rsplit(".", 1)[-1].lower() if "." in orig_name else ".pdf"
    mime = file.content_type or "application/pdf"
    storage_backend, storage_object_key, db_bytes = await store_object_bytes(
        prefix=f"{current_user.institution_id}/drives",
        owner_id=drive.id,
        file_extension=ext,
        mime_type=mime,
        file_bytes=raw,
    )
    try:
        doc = save_drive_document(
            db,
            current_user,
            drive,
            filename=orig_name,
            mime_type=mime,
            file_bytes=db_bytes,
            document_type=document_type,
            storage_backend=storage_backend,
            storage_object_key=storage_object_key,
        )
    except PermissionError as exc:
        if storage_backend == "supabase":
            await delete_object_bytes(storage_backend=storage_backend, storage_object_key=storage_object_key)
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        if storage_backend == "supabase":
            await delete_object_bytes(storage_backend=storage_backend, storage_object_key=storage_object_key)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "document": {
            "id": doc.id,
            "file_name": doc.title,
            "document_type": doc.document_type,
            "storage_backend": doc.storage_backend,
            "size_bytes": len(raw),
        }
    }


@router.get("/drives/{drive_id}/documents/{doc_id}/download")
async def download_drive_document(
    drive_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    doc = (
        db.query(PlacementDriveDocument)
        .filter(PlacementDriveDocument.id == doc_id, PlacementDriveDocument.drive_id == drive.id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    content = await fetch_object_bytes(
        storage_backend=doc.storage_backend,
        storage_object_key=doc.storage_object_key,
        db_file_bytes=doc.file_bytes,
    )
    if content is None:
        raise HTTPException(status_code=404, detail="Document bytes are unavailable.")
    safe_name = doc.title.replace('"', "").replace("\n", "").replace("\r", "")
    return Response(
        content=content,
        media_type=doc.mime_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.delete("/drives/{drive_id}/documents/{doc_id}")
async def delete_drive_document(
    drive_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    doc = (
        db.query(PlacementDriveDocument)
        .filter(PlacementDriveDocument.id == doc_id, PlacementDriveDocument.drive_id == drive.id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    await delete_object_bytes(
        storage_backend=doc.storage_backend,
        storage_object_key=doc.storage_object_key,
    )
    db.delete(doc)
    db.commit()
    return {"status": "deleted", "id": doc_id}


# ─────────────────────── 4. STUDENT APPLICATIONS & SHORTLISTING ───────────────────────

@router.post("/drives/{drive_id}/apply", status_code=201)
def student_apply_endpoint(
    drive_id: str,
    payload: StudentApplyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    try:
        app_row = apply_to_drive(
            db,
            current_user,
            drive,
            cover_note=payload.cover_note,
            document_name=payload.document_name,
            document_url=payload.document_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "application": {
            "id": app_row.id,
            "drive_id": app_row.drive_id,
            "status": app_row.status,
            "current_stage": app_row.current_stage,
            "applied_at": app_row.applied_at.isoformat() if app_row.applied_at else None,
        }
    }


@router.post("/applications/{application_id}/withdraw")
def student_withdraw_endpoint(
    application_id: str,
    payload: StudentWithdrawRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    app_row = db.query(StudentApplication).filter(StudentApplication.id == application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    if app_row.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="You can only withdraw your own application.")
    try:
        updated = withdraw_application(db, current_user, app_row, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"application_id": updated.id, "status": updated.status}


@router.get("/student/applications")
def list_my_applications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rows = (
        db.query(StudentApplication, PlacementDrive)
        .join(PlacementDrive, PlacementDrive.id == StudentApplication.drive_id)
        .filter(StudentApplication.student_id == current_user.id)
        .order_by(StudentApplication.applied_at.desc())
        .all()
    )
    items = []
    for app, drive in rows:
        hist = (
            db.query(ApplicationStatusHistory)
            .filter(ApplicationStatusHistory.application_id == app.id)
            .order_by(ApplicationStatusHistory.recorded_at.asc())
            .all()
        )
        items.append(
            {
                "id": app.id,
                "drive_id": drive.id,
                "drive_title": drive.title,
                "company_name": drive.company_name,
                "role_title": drive.role_title,
                "status": app.status,
                "current_stage": app.current_stage,
                "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                "recruiter_feedback": app.recruiter_feedback,
                "rejection_reason": app.rejection_reason,
                "history": [
                    {
                        "previous_status": h.previous_status,
                        "new_status": h.new_status,
                        "reason": h.reason,
                        "created_at": h.recorded_at.isoformat() if h.recorded_at else None,
                    }
                    for h in hist
                ],
            }
        )
    return {"applications": items}


@router.get("/drives/{drive_id}/applications")
def list_drive_applications(
    drive_id: str,
    eligibility_status: str | None = Query(default=None),
    application_status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    _assert_drive_recruiter_access(db, current_user, drive)

    q = (
        db.query(StudentApplication, User, StudentAcademicDetail)
        .join(User, User.id == StudentApplication.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(StudentApplication.drive_id == drive.id)
    )
    if application_status:
        q = q.filter(StudentApplication.status == application_status.upper())

    rows = q.order_by(StudentApplication.applied_at.desc()).all()
    items = []
    for app, stu, acad in rows:
        ev = (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id == drive.id,
                EligibilityEvaluation.student_id == stu.id,
                EligibilityEvaluation.is_latest.is_(True),
            )
            .first()
        )
        eff_elig = ev.status if ev else "UNAVAILABLE"
        if eligibility_status and eff_elig != eligibility_status.upper():
            continue

        # Only expose backend-permitted showcase profiles to recruiters
        permitted_profiles = (
            db.query(ShowcasePermission, StudentPlatformAccount)
            .join(StudentPlatformAccount, StudentPlatformAccount.id == ShowcasePermission.profile_account_id)
            .filter(
                ShowcasePermission.student_id == stu.id,
                ShowcasePermission.can_showcase_to_recruiter.is_(True),
            )
            .all()
        )
        skills = (
            db.query(StudentSkill)
            .filter(StudentSkill.student_id == stu.id, StudentSkill.is_active.is_(True))
            .all()
        )
        assessments = (
            db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.student_id == stu.id, AssessmentAttempt.status == "SUBMITTED")
            .order_by(AssessmentAttempt.submitted_at.desc())
            .limit(5)
            .all()
        )
        items.append(
            {
                "id": app.id,
                "drive_id": app.drive_id,
                "student_id": stu.id,
                "student_name": stu.full_name,
                "student_email": stu.email if current_user.role == "tnp_admin" else None,
                "department": (acad.department if acad else stu.department),
                "graduation_year": (acad.graduation_year if acad else stu.graduation_year),
                "cgpa": acad.cgpa if acad else None,
                "status": app.status,
                "current_stage": app.current_stage,
                "eligibility_status": eff_elig,
                "recruiter_feedback": app.recruiter_feedback,
                "rejection_reason": app.rejection_reason,
                "cover_note": app.cover_note,
                "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                "showcased_profiles": [
                    {
                        "platform": acc.platform,
                        "url": acc.normalized_url,
                        "verification_status": acc.verification_status,
                        "verification_score": acc.verification_score,
                    }
                    for _, acc in permitted_profiles
                ],
                "verified_skills": [
                    {
                        "skill": sk.skill.canonical_name if sk.skill else sk.skill_id,
                        "proficiency": sk.proficiency_level,
                        "evidence_status": sk.evidence_status,
                    }
                    for sk in skills[:10]
                ],
                "recent_assessments": [
                    {
                        "type": a.assessment_type,
                        "score": a.total_score,
                        "max_score": a.max_score,
                        "percentage": a.percentage,
                    }
                    for a in assessments
                ],
            }
        )
    return {"drive_id": drive.id, "applications": items}


@router.patch("/applications/{application_id}/stage")
def update_application_stage_endpoint(
    application_id: str,
    payload: ApplicationStageUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    app_row = db.query(StudentApplication).filter(StudentApplication.id == application_id).first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    drive = _get_drive_or_404(db, app_row.drive_id, current_user)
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


@router.get("/drives/{drive_id}/applications/export")
def export_drive_applicants_csv(
    drive_id: str,
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    _assert_drive_recruiter_access(db, current_user, drive)

    q = (
        db.query(StudentApplication, User, StudentAcademicDetail)
        .join(User, User.id == StudentApplication.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(StudentApplication.drive_id == drive.id)
    )
    if status:
        q = q.filter(StudentApplication.status == status.upper())
    rows = q.all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Application ID", "Student Name", "Branch", "Batch", "CGPA", "Status", "Current Stage"])
    for app, stu, acad in rows:
        writer.writerow(
            [
                app.id,
                stu.full_name,
                acad.department if acad else stu.department,
                acad.graduation_year if acad else stu.graduation_year,
                acad.cgpa if acad else "",
                app.status,
                app.current_stage or "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="drive_{drive.id}_applicants.csv"'},
    )


# ─────────────────────── 5. INTERVIEW & ASSESSMENT SCHEDULING ───────────────────────

@router.get("/schedules")
def list_schedules(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    q = db.query(InterviewSchedule, PlacementDrive, User).join(
        PlacementDrive, PlacementDrive.id == InterviewSchedule.drive_id
    ).join(User, User.id == InterviewSchedule.student_id).filter(
        InterviewSchedule.institution_id == current_user.institution_id
    )
    if current_user.role == "student":
        q = q.filter(InterviewSchedule.student_id == current_user.id)
    elif current_user.role == "recruiter":
        c_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(CompanyRecruiterMembership.user_id == current_user.id, CompanyRecruiterMembership.is_active.is_(True))
            .all()
        ]
        if not c_ids:
            return {"schedules": []}
        q = q.filter(PlacementDrive.company_id.in_(c_ids))
    if drive_id:
        q = q.filter(InterviewSchedule.drive_id == drive_id)

    rows = q.order_by(InterviewSchedule.start_datetime.asc()).all()
    return {
        "schedules": [
            {
                "id": sc.id,
                "drive_id": sc.drive_id,
                "company_name": d.company_name,
                "role_title": d.role_title,
                "application_id": sc.application_id,
                "student_id": sc.student_id,
                "student_name": stu.full_name,
                "round_name": sc.round_name,
                "interview_type": sc.interview_type,
                "start_datetime": sc.start_datetime.isoformat() if sc.start_datetime else None,
                "end_datetime": sc.end_datetime.isoformat() if sc.end_datetime else None,
                "timezone_name": sc.timezone_name,
                "interviewer_name": sc.interviewer_name,
                "interviewer_email": sc.interviewer_email,
                "location_or_link": sc.location_or_link,
                "instructions": sc.instructions,
                "schedule_status": sc.schedule_status,
                "assessment_attempt_id": sc.assessment_attempt_id,
            }
            for sc, d, stu in rows
        ]
    }


@router.post("/drives/{drive_id}/schedules", status_code=201)
def create_interview_schedule_endpoint(
    drive_id: str,
    payload: InterviewScheduleCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    app_row = (
        db.query(StudentApplication)
        .filter(StudentApplication.id == payload.application_id, StudentApplication.drive_id == drive.id)
        .first()
    )
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found in this drive.")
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
    return {
        "schedule": {
            "id": sc.id,
            "round_name": sc.round_name,
            "interview_type": sc.interview_type,
            "schedule_status": sc.schedule_status,
            "assessment_attempt_id": sc.assessment_attempt_id,
            "start_datetime": sc.start_datetime.isoformat() if sc.start_datetime else None,
            "end_datetime": sc.end_datetime.isoformat() if sc.end_datetime else None,
        }
    }


@router.patch("/schedules/{schedule_id}")
def update_interview_schedule_endpoint(
    schedule_id: str,
    payload: InterviewScheduleUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    sc = db.query(InterviewSchedule).filter(InterviewSchedule.id == schedule_id).first()
    if not sc:
        raise HTTPException(status_code=404, detail="Interview schedule not found.")
    drive = _get_drive_or_404(db, sc.drive_id, current_user)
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
    return {
        "schedule": {
            "id": updated.id,
            "schedule_status": updated.schedule_status,
            "start_datetime": updated.start_datetime.isoformat() if updated.start_datetime else None,
            "end_datetime": updated.end_datetime.isoformat() if updated.end_datetime else None,
            "location_or_link": updated.location_or_link,
        }
    }


# ─────────────────────── 6. OFFER MANAGEMENT ───────────────────────

@router.get("/offers")
def list_offers(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    q = (
        db.query(PlacementOffer, User, PlacementDrive)
        .join(User, User.id == PlacementOffer.student_id)
        .join(PlacementDrive, PlacementDrive.id == PlacementOffer.drive_id)
        .filter(PlacementOffer.institution_id == current_user.institution_id)
    )
    if current_user.role == "student":
        q = q.filter(PlacementOffer.student_id == current_user.id, PlacementOffer.offer_status != "DRAFT")
    elif current_user.role == "recruiter":
        c_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(CompanyRecruiterMembership.user_id == current_user.id, CompanyRecruiterMembership.is_active.is_(True))
            .all()
        ]
        if not c_ids:
            return {"offers": []}
        q = q.filter(PlacementDrive.company_id.in_(c_ids))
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
                "supporting_document_url": off.supporting_document_url,
            }
            for off, stu, _ in rows
        ]
    }


@router.post("/drives/{drive_id}/offers", status_code=201)
def create_release_offer_endpoint(
    drive_id: str,
    payload: OfferCreateReleaseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = _get_drive_or_404(db, drive_id, current_user)
    app_row = (
        db.query(StudentApplication)
        .filter(StudentApplication.id == payload.application_id, StudentApplication.drive_id == drive.id)
        .first()
    )
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found in this drive.")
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
    return {
        "offer": {
            "id": off.id,
            "offer_status": off.offer_status,
            "company_name": off.company_name,
            "role_title": off.role_title,
            "compensation_details": off.compensation_details,
        }
    }


@router.post("/offers/{offer_id}/respond")
def student_respond_offer_endpoint(
    offer_id: str,
    payload: OfferRespondRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    off = db.query(PlacementOffer).filter(PlacementOffer.id == offer_id).first()
    if not off:
        raise HTTPException(status_code=404, detail="Offer not found.")
    if off.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="You can only respond to your own placement offer.")
    try:
        updated = respond_to_offer(db, current_user, off, decision=payload.decision, note=payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "offer": {
            "id": updated.id,
            "offer_status": updated.offer_status,
            "decision_at": updated.decision_at.isoformat() if updated.decision_at else None,
        }
    }


@router.get("/offers/{offer_id}/history")
def get_offer_history(
    offer_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    off = db.query(PlacementOffer).filter(PlacementOffer.id == offer_id).first()
    if not off:
        raise HTTPException(status_code=404, detail="Offer not found.")
    enforce_tenant_isolation(current_user.institution_id, off.institution_id)
    if current_user.role == "student" and off.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    hist = (
        db.query(OfferStatusHistory)
        .filter(OfferStatusHistory.offer_id == off.id)
        .order_by(OfferStatusHistory.recorded_at.asc())
        .all()
    )
    return {
        "offer_id": off.id,
        "history": [
            {
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "notes": h.notes,
                "created_at": h.recorded_at.isoformat() if h.recorded_at else None,
            }
            for h in hist
        ],
    }


# ─────────────────────── 7. NOTIFICATIONS & ANALYTICS ───────────────────────

@router.get("/notifications")
def list_my_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    rows = (
        db.query(Notification)
        .filter(Notification.recipient_user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    items = []
    unread_count = 0
    for n in rows:
        if not n.is_read:
            unread_count += 1
        logs = (
            db.query(NotificationDeliveryLog)
            .filter(NotificationDeliveryLog.notification_id == n.id)
            .all()
        )
        items.append(
            {
                "id": n.id,
                "event_type": n.event_type,
                "title": n.title,
                "message": n.message,
                "entity_type": n.entity_type,
                "entity_id": n.entity_id,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
                "delivery_logs": [
                    {"channel": l.channel, "status": l.status, "detail": l.provider_detail}
                    for l in logs
                ],
            }
        )
    return {"unread_count": unread_count, "notifications": items}


@router.patch("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    n = db.query(Notification).filter(Notification.id == notification_id).first()
    if not n or n.recipient_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    n.is_read = True
    db.commit()
    return {"id": n.id, "is_read": True}


@router.get("/stats")
def get_placement_statistics(
    company_id: str | None = Query(default=None),
    drive_id: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    branch: str | None = Query(default=None),
    application_status: str | None = Query(default=None),
    offer_status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    stats = compute_placement_statistics(
        db,
        current_user.institution_id,
        company_id=company_id,
        drive_id=drive_id,
        graduation_year=graduation_year,
        branch=branch,
        application_status=application_status,
        offer_status=offer_status,
    )
    audit_logs = (
        db.query(PlacementAuditLog)
        .filter(PlacementAuditLog.institution_id == current_user.institution_id)
        .order_by(PlacementAuditLog.created_at.desc())
        .limit(40)
        .all()
    )
    stats["recent_audit_logs"] = [
        {
            "id": a.id,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "actor_role": a.actor_role,
            "action": a.action,
            "details": a.details,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in audit_logs
    ]
    return stats
