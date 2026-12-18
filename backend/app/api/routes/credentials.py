from __future__ import annotations

from io import BytesIO
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    bearer_scheme,
    decode_access_token,
    enforce_tenant_isolation,
    get_current_user,
    require_roles,
)
from app.models.assessment_models import AssessmentAttempt
from app.models.credentials_models import (
    AccreditationPack,
    CredentialIssuer,
    ReportExportRecord,
    VerifiableCredentialRecord,
)
from app.models.eligibility_models import EligibilityEvaluation
from app.models.entities import StudentPlatformAccount, User
from app.models.learning_models import LearningPath
from app.models.skill_models import Skill, StudentSkill
from app.schemas.credentials import (
    AccreditationPackApproveRequest,
    AccreditationPackCreateRequest,
    CredentialIssueRequest,
    CredentialRevokeRequest,
    CredentialVerifyPayloadRequest,
    CredentialVisibilityRequest,
    InstitutionalReportCreateRequest,
    StudentReportCreateRequest,
)
from app.services.credentials.crypto_service import (
    ensure_institution_issuer,
    serialize_public_issuer,
)
from app.services.credentials.report_service import (
    approve_accreditation_pack,
    generate_accreditation_pack,
    generate_institutional_placement_report,
    generate_student_readiness_report,
    render_accreditation_pdf,
    render_accreditation_xlsx,
    render_report_csv,
    render_report_pdf,
    render_report_xlsx,
    serialize_accreditation_pack,
    serialize_report_export,
)
from app.services.credentials.vc_service import (
    issue_verifiable_credential,
    render_credential_certificate_pdf,
    revoke_credential,
    serialize_credential,
    verify_credential_by_id,
    verify_submitted_vc_payload,
)

reports_router = APIRouter(prefix="/api/reports", tags=["reports"])
accreditation_router = APIRouter(prefix="/api/accreditation", tags=["accreditation"])
credentials_router = APIRouter(prefix="/api/credentials", tags=["verifiable-credentials"])


def _optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        uid = payload.get("sub")
        if not uid:
            return None
        return db.query(User).filter(User.id == uid, User.is_active.is_(True)).first()
    except HTTPException:
        return None


def _get_student_in_scope(db: Session, student_id: str, actor: User) -> User:
    if actor.role == "student" and actor.id != student_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Students can only access their own reports and credentials.",
        )
    if actor.role == "recruiter":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiters cannot export private student development reports.",
        )
    student = (
        db.query(User)
        .filter(User.id == student_id, User.role == "student", User.is_active.is_(True))
        .first()
    )
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(actor.institution_id, student.institution_id)
    return student


# ─────────────────────── 1. STUDENT & INSTITUTIONAL REPORTS ───────────────────────


@reports_router.get("/catalog")
def list_report_catalog(
    student_id: Optional[str] = Query(default=None),
    report_category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    q = db.query(ReportExportRecord).filter(
        ReportExportRecord.institution_id == current_user.institution_id
    )
    if current_user.role == "student":
        q = q.filter(
            ReportExportRecord.report_category == "STUDENT_READINESS",
            ReportExportRecord.student_id == current_user.id,
        )
    else:
        if student_id:
            q = q.filter(ReportExportRecord.student_id == student_id)
        if report_category:
            q = q.filter(ReportExportRecord.report_category == report_category)

    rows = q.order_by(ReportExportRecord.created_at.desc()).limit(50).all()
    return {
        "reports": [serialize_report_export(r) for r in rows],
        "count": len(rows),
    }


@reports_router.post("/student/{student_id}")
def create_student_report(
    student_id: str,
    body: StudentReportCreateRequest = StudentReportCreateRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    student = _get_student_in_scope(db, student_id, current_user)
    rec = generate_student_readiness_report(
        db,
        student=student,
        actor=current_user,
        include_unverified_skills=body.include_unverified_skills,
    )
    return serialize_report_export(rec)


@reports_router.get("/student/{student_id}/export")
def export_student_report(
    student_id: str,
    report_id: Optional[str] = Query(default=None),
    format: str = Query(default="pdf", pattern="^(pdf|csv|xlsx|json)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    student = _get_student_in_scope(db, student_id, current_user)
    if report_id:
        rec = (
            db.query(ReportExportRecord)
            .filter(
                ReportExportRecord.id == report_id,
                ReportExportRecord.institution_id == student.institution_id,
                ReportExportRecord.student_id == student.id,
            )
            .first()
        )
        if not rec:
            raise HTTPException(status_code=404, detail="Report record not found.")
    else:
        rec = generate_student_readiness_report(db, student=student, actor=current_user)

    return _stream_report_file(rec, format=format, filename_prefix=f"student_readiness_{student.id[:8]}")


@reports_router.post("/institutional")
def create_institutional_report(
    body: InstitutionalReportCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rec = generate_institutional_placement_report(
        db,
        admin=current_user,
        report_category=body.report_category,
        title=body.title,
        graduation_year=body.graduation_year,
        department=body.department,
        include_synthetic_demo=body.include_synthetic_demo,
    )
    return serialize_report_export(rec)


@reports_router.get("/institutional/{report_id}/export")
def export_institutional_report(
    report_id: str,
    format: str = Query(default="pdf", pattern="^(pdf|csv|xlsx|json)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rec = (
        db.query(ReportExportRecord)
        .filter(
            ReportExportRecord.id == report_id,
            ReportExportRecord.institution_id == current_user.institution_id,
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Institutional report not found.")
    return _stream_report_file(rec, format=format, filename_prefix=f"institutional_{rec.id[:8]}")


def _stream_report_file(rec: ReportExportRecord, *, format: str, filename_prefix: str):
    if format == "json":
        return JSONResponse(
            content=serialize_report_export(rec),
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.json"'},
        )
    if format == "csv":
        csv_text = render_report_csv(rec)
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.csv"'},
        )
    if format == "xlsx":
        xlsx_bytes = render_report_xlsx(rec)
        return StreamingResponse(
            BytesIO(xlsx_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.xlsx"'},
        )
    pdf_bytes = render_report_pdf(rec)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.pdf"'},
    )


# ─────────────────────── 2. ACCREDITATION EVIDENCE PACKS ───────────────────────


@accreditation_router.get("/packs")
def list_accreditation_packs(
    framework: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    q = db.query(AccreditationPack).filter(
        AccreditationPack.institution_id == current_user.institution_id
    )
    if framework:
        q = q.filter(AccreditationPack.framework == framework)
    rows = q.order_by(AccreditationPack.created_at.desc()).limit(40).all()
    return {"packs": [serialize_accreditation_pack(p) for p in rows], "count": len(rows)}


@accreditation_router.post("/packs")
def create_accreditation_pack(
    body: AccreditationPackCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    pack = generate_accreditation_pack(
        db,
        admin=current_user,
        framework=body.framework,
        academic_year=body.academic_year,
        title=body.title,
        include_synthetic_demo=body.include_synthetic_demo,
    )
    return serialize_accreditation_pack(pack)


@accreditation_router.post("/packs/{pack_id}/approve")
def approve_pack(
    pack_id: str,
    body: AccreditationPackApproveRequest = AccreditationPackApproveRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    pack = approve_accreditation_pack(
        db,
        institution_id=current_user.institution_id,
        pack_id=pack_id,
        actor_admin=current_user,
        approval_note=body.approval_note,
    )
    return serialize_accreditation_pack(pack)


@accreditation_router.get("/packs/{pack_id}/export")
def export_accreditation_pack(
    pack_id: str,
    format: str = Query(default="pdf", pattern="^(pdf|xlsx|json)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    pack = (
        db.query(AccreditationPack)
        .filter(
            AccreditationPack.id == pack_id,
            AccreditationPack.institution_id == current_user.institution_id,
        )
        .first()
    )
    if not pack:
        raise HTTPException(status_code=404, detail="Accreditation pack not found.")
    fname = f"accreditation_{pack.framework.lower()}_{pack.academic_year}_{pack.id[:8]}"
    if format == "json":
        return JSONResponse(
            content=serialize_accreditation_pack(pack),
            headers={"Content-Disposition": f'attachment; filename="{fname}.json"'},
        )
    if format == "xlsx":
        xlsx_bytes = render_accreditation_xlsx(pack)
        return StreamingResponse(
            BytesIO(xlsx_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'},
        )
    pdf_bytes = render_accreditation_pdf(pack)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}.pdf"'},
    )


# ─────────────────────── 3. OPEN BADGES 3.0 & W3C VERIFIABLE CREDENTIALS ───────────────────────


@credentials_router.get("/issuer")
def get_institution_issuer(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issuer = ensure_institution_issuer(db, current_user.institution_id)
    return serialize_public_issuer(issuer)


@credentials_router.get("/eligible-sources/{student_id}")
def get_eligible_credential_sources(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    student = _get_student_in_scope(db, student_id, current_user)
    inst_id = current_user.institution_id

    verified_skills = (
        db.query(StudentSkill)
        .filter(
            StudentSkill.student_id == student.id,
            StudentSkill.institution_id == inst_id,
            StudentSkill.evidence_status == "VERIFIED",
            StudentSkill.proficiency_level != "INSUFFICIENT_EVIDENCE",
            StudentSkill.is_active.is_(True),
        )
        .all()
    )
    sk_names = {
        s.id: s.canonical_name
        for s in db.query(Skill).filter(Skill.id.in_([x.skill_id for x in verified_skills])).all()
    } if verified_skills else {}

    verified_platforms = (
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.student_id == student.id,
            StudentPlatformAccount.institution_id == inst_id,
            StudentPlatformAccount.verification_status == "VERIFIED",
        )
        .all()
    )
    assessments = (
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.student_id == student.id,
            AssessmentAttempt.institution_id == inst_id,
            AssessmentAttempt.status == "SUBMITTED",
        )
        .all()
    )
    learning_paths = (
        db.query(LearningPath)
        .filter(
            LearningPath.student_id == student.id,
            LearningPath.institution_id == inst_id,
        )
        .all()
    )
    elig_rows = (
        db.query(EligibilityEvaluation)
        .filter(
            EligibilityEvaluation.student_id == student.id,
            EligibilityEvaluation.institution_id == inst_id,
            EligibilityEvaluation.status == "ELIGIBLE",
        )
        .all()
    )

    items = []
    for sk in verified_skills:
        items.append(
            {
                "achievement_type": "VERIFIED_SKILL",
                "source_entity_id": sk.id,
                "label": f"{sk_names.get(sk.skill_id, sk.skill_id)} ({sk.proficiency_level})",
            }
        )
    for acc in verified_platforms:
        items.append(
            {
                "achievement_type": "PLATFORM_VERIFICATION",
                "source_entity_id": acc.id,
                "label": f"{acc.platform.title()} @{acc.username} (Score {acc.verification_score})",
            }
        )
    for att in assessments:
        if att.percentage and float(att.percentage) >= 60.0:
            items.append(
                {
                    "achievement_type": "ASSESSMENT_MASTERY",
                    "source_entity_id": att.id,
                    "label": f"{att.assessment_type} ({round(float(att.percentage), 1)}%)",
                }
            )
    for lp in learning_paths:
        if lp.overall_progress_pct and float(lp.overall_progress_pct) >= 80.0:
            items.append(
                {
                    "achievement_type": "LEARNING_COMPLETION",
                    "source_entity_id": lp.id,
                    "label": f"{lp.target_role} ({round(float(lp.overall_progress_pct), 1)}%)",
                }
            )
    for ev in elig_rows:
        items.append(
            {
                "achievement_type": "PLACEMENT_READINESS",
                "source_entity_id": ev.id,
                "label": f"Eligible Evaluation {ev.id[:8]} ({ev.status})",
            }
        )

    return {"student_id": student.id, "student_name": student.full_name, "eligible_sources": items}


@credentials_router.get("")
def list_credentials(
    student_id: Optional[str] = Query(default=None),
    achievement_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    q = db.query(VerifiableCredentialRecord).filter(
        VerifiableCredentialRecord.institution_id == current_user.institution_id
    )
    if current_user.role == "student":
        q = q.filter(VerifiableCredentialRecord.student_id == current_user.id)
    elif current_user.role == "recruiter":
        q = q.filter(
            VerifiableCredentialRecord.is_public_shareable.is_(True),
            VerifiableCredentialRecord.status == "ISSUED",
        )
        if student_id:
            q = q.filter(VerifiableCredentialRecord.student_id == student_id)
    else:
        if student_id:
            q = q.filter(VerifiableCredentialRecord.student_id == student_id)

    if achievement_type:
        q = q.filter(VerifiableCredentialRecord.achievement_type == achievement_type)

    rows = q.order_by(VerifiableCredentialRecord.issued_at.desc()).limit(100).all()
    stu_ids = {r.student_id for r in rows}
    stu_map = (
        {s.id: s for s in db.query(User).filter(User.id.in_(stu_ids)).all()} if stu_ids else {}
    )
    return {
        "credentials": [serialize_credential(r, student=stu_map.get(r.student_id)) for r in rows],
        "count": len(rows),
    }


@credentials_router.post("/issue")
def issue_credential_endpoint(
    body: CredentialIssueRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return issue_verifiable_credential(
        db,
        institution_id=current_user.institution_id,
        actor_admin=current_user,
        student_id=body.student_id,
        achievement_type=body.achievement_type,
        source_entity_id=body.source_entity_id,
        expires_at=body.expires_at,
        is_public_shareable=body.is_public_shareable,
    )


@credentials_router.post("/{credential_id}/revoke")
def revoke_credential_endpoint(
    credential_id: str,
    body: CredentialRevokeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return revoke_credential(
        db,
        institution_id=current_user.institution_id,
        credential_id=credential_id,
        actor_admin=current_user,
        reason=body.reason,
    )


@credentials_router.patch("/{credential_id}/visibility")
def update_credential_visibility(
    credential_id: str,
    body: CredentialVisibilityRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rec = (
        db.query(VerifiableCredentialRecord)
        .filter(
            VerifiableCredentialRecord.id == credential_id,
            VerifiableCredentialRecord.institution_id == current_user.institution_id,
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Credential not found.")
    if rec.student_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Students can only update shareability on their own credentials.",
        )
    rec.is_public_shareable = body.is_public_shareable
    db.commit()
    db.refresh(rec)
    return serialize_credential(rec, student=current_user)


def _authorize_credential_download(
    db: Session, credential_id: str, actor: User
) -> VerifiableCredentialRecord:
    rec = (
        db.query(VerifiableCredentialRecord)
        .filter(VerifiableCredentialRecord.id == credential_id)
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Verifiable credential not found.")
    enforce_tenant_isolation(actor.institution_id, rec.institution_id)
    if actor.role == "student" and rec.student_id != actor.id:
        raise HTTPException(status_code=403, detail="Cannot download another student's credential.")
    if actor.role == "recruiter" and not rec.is_public_shareable:
        raise HTTPException(status_code=403, detail="Student has marked this credential private.")
    return rec


@credentials_router.get("/{credential_id}/jsonld")
def download_credential_jsonld(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    rec = _authorize_credential_download(db, credential_id, current_user)
    return Response(
        content=json.dumps(rec.credential_json, indent=2),
        media_type="application/ld+json",
        headers={
            "Content-Disposition": f'attachment; filename="credential_{rec.id[:8]}.jsonld"'
        },
    )


@credentials_router.get("/{credential_id}/pdf")
def download_credential_pdf(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    rec = _authorize_credential_download(db, credential_id, current_user)
    student = db.query(User).filter(User.id == rec.student_id).first()
    issuer = db.query(CredentialIssuer).filter(CredentialIssuer.id == rec.issuer_id).first()
    pdf_bytes = render_credential_certificate_pdf(rec, student, issuer)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="badge_{rec.id[:8]}.pdf"'},
    )


@credentials_router.get("/verify/{credential_id}")
def verify_credential_public(
    credential_id: str,
    db: Session = Depends(get_db),
    actor: Optional[User] = Depends(_optional_user),
):
    return verify_credential_by_id(
        db,
        credential_id=credential_id,
        verifier_role=actor.role if actor else "anonymous",
        verifier_user_id=actor.id if actor else None,
    )


@credentials_router.post("/verify-payload")
def verify_credential_payload_public(
    body: CredentialVerifyPayloadRequest,
    db: Session = Depends(get_db),
    actor: Optional[User] = Depends(_optional_user),
):
    return verify_submitted_vc_payload(
        db,
        credential_json=body.credential_json,
        verifier_role=actor.role if actor else "anonymous",
        verifier_user_id=actor.id if actor else None,
    )
