import asyncio
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.entities import (
    ProfileEvidence,
    ProfileSyncRun,
    ProfileVerificationHistory,
    StudentPlatformAccount,
    User,
    VerificationAuditLog,
    VerificationReview,
)
from app.models.enums import VerificationStage, VerificationStatus
from app.schemas.verification import AppealRequest, VerificationRunRequest
from app.services.orchestrator import run_verification_orchestrator
from app.services.pdf_export import (
    render_consolidated_report_pdf,
    render_individual_report_pdf,
)
from app.services.reports import (
    build_consolidated_student_report,
    build_individual_report_payload,
)

router = APIRouter(prefix="/api/verification", tags=["verification"])


@router.post("/run")
async def start_verification_run(
    payload: VerificationRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    if payload.idempotency_key:
        existing_run = (
            db.query(ProfileSyncRun)
            .filter(
                ProfileSyncRun.idempotency_key == payload.idempotency_key,
                ProfileSyncRun.student_id == current_user.id,
            )
            .first()
        )
        if existing_run:
            return {
                "run_id": existing_run.id,
                "status": existing_run.status,
                "total_profiles": existing_run.total_profiles,
                "completed_profiles": existing_run.completed_profiles,
                "failed_profiles": existing_run.failed_profiles,
                "profile_progress": existing_run.profile_progress,
                "idempotent_replay": True,
            }

    query = db.query(StudentPlatformAccount).filter(
        StudentPlatformAccount.student_id == current_user.id
    )
    if payload.profile_ids:
        query = query.filter(StudentPlatformAccount.id.in_(payload.profile_ids))
    else:
        query = query.filter(
            StudentPlatformAccount.verification_status.in_(
                [VerificationStatus.PENDING.value, VerificationStatus.VERIFICATION_FAILED.value]
            )
        )

    accounts = query.all()
    if not accounts:
        # If no pending profiles, allow running across all student profiles when profile_ids not passed
        if not payload.profile_ids:
            accounts = (
                db.query(StudentPlatformAccount)
                .filter(StudentPlatformAccount.student_id == current_user.id)
                .all()
            )
        if not accounts:
            raise HTTPException(status_code=400, detail="No profiles available for verification.")

    profile_ids = [a.id for a in accounts]
    initial_progress = {
        pid: {"stage": VerificationStage.WAITING.value, "status": "PENDING"} for pid in profile_ids
    }
    run = ProfileSyncRun(
        institution_id=current_user.institution_id,
        student_id=current_user.id,
        triggered_by_user_id=current_user.id,
        idempotency_key=payload.idempotency_key,
        status="PENDING",
        total_profiles=len(profile_ids),
        completed_profiles=0,
        failed_profiles=0,
        profile_progress=initial_progress,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if payload.sync:
        finished_run = await run_verification_orchestrator(
            db_session_factory=SessionLocal,
            run_id=run.id,
            student_id=current_user.id,
            profile_ids=profile_ids,
        )
        return {
            "run_id": finished_run.id,
            "status": finished_run.status,
            "total_profiles": finished_run.total_profiles,
            "completed_profiles": finished_run.completed_profiles,
            "failed_profiles": finished_run.failed_profiles,
            "profile_progress": finished_run.profile_progress,
        }

    asyncio.create_task(
        run_verification_orchestrator(
            db_session_factory=SessionLocal,
            run_id=run.id,
            student_id=current_user.id,
            profile_ids=profile_ids,
        )
    )
    return {
        "run_id": run.id,
        "status": run.status,
        "total_profiles": run.total_profiles,
        "completed_profiles": run.completed_profiles,
        "failed_profiles": run.failed_profiles,
        "profile_progress": run.profile_progress,
    }


@router.get("/status/{run_id}")
def get_verification_run_status(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    run = db.query(ProfileSyncRun).filter(ProfileSyncRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Verification run not found.")
    enforce_tenant_isolation(current_user.institution_id, run.institution_id)
    if current_user.role == "student" and run.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's verification run.")
    return {
        "run_id": run.id,
        "status": run.status,
        "total_profiles": run.total_profiles,
        "completed_profiles": run.completed_profiles,
        "failed_profiles": run.failed_profiles,
        "profile_progress": run.profile_progress,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def _load_authorized_account(db: Session, profile_id: str, current_user: User) -> StudentPlatformAccount:
    acc = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == profile_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")
    enforce_tenant_isolation(current_user.institution_id, acc.institution_id)
    if current_user.role == "student" and acc.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's profile.")
    return acc


@router.get("/profiles/{profile_id}/report")
def get_individual_profile_report(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    acc = _load_authorized_account(db, profile_id, current_user)
    # Enrich with latest history snapshot if available
    latest_hist = (
        db.query(ProfileVerificationHistory)
        .filter(ProfileVerificationHistory.profile_account_id == acc.id)
        .order_by(ProfileVerificationHistory.recorded_at.desc())
        .first()
    )
    snap = latest_hist.snapshot if latest_hist else {}
    report = build_individual_report_payload(
        db,
        acc,
        scoring_breakdown=snap.get("breakdown"),
        mandatory_checks=snap.get("mandatory_checks"),
        activity_summary=snap.get("activity_summary"),
    )
    evidence = (
        db.query(ProfileEvidence)
        .filter(ProfileEvidence.profile_account_id == acc.id)
        .order_by(ProfileEvidence.collected_at.desc())
        .limit(12)
        .all()
    )
    report["evidence_items"] = [
        {
            "id": e.id,
            "evidence_type": e.evidence_type,
            "source_url": e.source_url,
            "reliability": e.reliability,
            "collected_successfully": e.collected_successfully,
            "raw_payload": e.raw_payload,
            "error_detail": e.error_detail,
            "collected_at": e.collected_at.isoformat() if e.collected_at else None,
        }
        for e in evidence
    ]
    return report


@router.get("/profiles/{profile_id}/report/pdf")
def download_individual_report_pdf(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    report = get_individual_profile_report(profile_id, db, current_user)
    pdf_bytes = render_individual_report_pdf(report)
    filename = f"skillbridge_{report['platform']}_{report.get('username') or profile_id[:8]}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/student/report")
def get_student_consolidated_report(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    return build_consolidated_student_report(db, current_user)


@router.get("/student/report/pdf")
def download_student_consolidated_pdf(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    report = build_consolidated_student_report(db, current_user)
    pdf_bytes = render_consolidated_report_pdf(report)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="skillbridge_consolidated_report.pdf"'},
    )


@router.post("/profiles/{profile_id}/recheck")
async def recheck_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    acc = _load_authorized_account(db, profile_id, current_user)
    run = ProfileSyncRun(
        institution_id=acc.institution_id,
        student_id=acc.student_id,
        triggered_by_user_id=current_user.id,
        status="PENDING",
        total_profiles=1,
        profile_progress={acc.id: {"stage": VerificationStage.WAITING.value, "status": "PENDING"}},
    )
    db.add(run)
    db.add(
        VerificationAuditLog(
            institution_id=acc.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="PROFILE_RECHECK_TRIGGERED",
            entity_type="student_platform_account",
            entity_id=acc.id,
            reason="Manual re-verification requested.",
        )
    )
    db.commit()
    db.refresh(run)

    finished = await run_verification_orchestrator(
        db_session_factory=SessionLocal,
        run_id=run.id,
        student_id=acc.student_id,
        profile_ids=[acc.id],
    )
    db.refresh(acc)
    return {
        "run_id": finished.id,
        "profile_id": acc.id,
        "verification_status": acc.verification_status,
        "verification_score": acc.verification_score,
        "ownership_status": acc.ownership_status,
    }


@router.post("/profiles/{profile_id}/appeal", status_code=201)
def submit_appeal(
    profile_id: str,
    payload: AppealRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    acc = _load_authorized_account(db, profile_id, current_user)
    prev_status = acc.verification_status
    acc.verification_status = VerificationStatus.NEEDS_REVIEW.value

    review = VerificationReview(
        institution_id=acc.institution_id,
        profile_account_id=acc.id,
        requested_by_user_id=current_user.id,
        review_type="STUDENT_APPEAL",
        status="PENDING",
        student_notes=payload.reason,
        supporting_evidence_url=payload.supporting_evidence_url,
        previous_profile_status=prev_status,
    )
    db.add(review)
    db.add(
        VerificationAuditLog(
            institution_id=acc.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="STUDENT_APPEAL_SUBMITTED",
            entity_type="student_platform_account",
            entity_id=acc.id,
            previous_state={"status": prev_status},
            new_state={"status": VerificationStatus.NEEDS_REVIEW.value},
            reason=payload.reason,
        )
    )
    db.commit()
    db.refresh(review)
    return {"review_id": review.id, "status": review.status, "profile_status": acc.verification_status}


@router.get("/profiles/{profile_id}/history")
def get_profile_verification_history(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    acc = _load_authorized_account(db, profile_id, current_user)
    rows = (
        db.query(ProfileVerificationHistory)
        .filter(ProfileVerificationHistory.profile_account_id == acc.id)
        .order_by(ProfileVerificationHistory.recorded_at.desc())
        .all()
    )
    return {
        "profile_id": acc.id,
        "history": [
            {
                "id": h.id,
                "verification_status": h.verification_status,
                "verification_level": h.verification_level,
                "verification_score": h.verification_score,
                "evidence_coverage": h.evidence_coverage,
                "ownership_status": h.ownership_status,
                "rule_version": h.rule_version,
                "explanation": h.explanation,
                "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
            }
            for h in rows
        ],
    }
