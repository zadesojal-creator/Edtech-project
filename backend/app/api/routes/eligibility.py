import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.eligibility_models import (
    EligibilityAppeal,
    EligibilityAuditLog,
    EligibilityEvaluation,
    EligibilityReviewRequest,
    EligibilityRuleVersion,
    PlacementDrive,
    PlacementDriveRuleSet,
)
from app.models.entities import User
from app.models.skill_models import StudentAcademicDetail
from app.schemas.eligibility import (
    AppealReviewRequest,
    AppealSubmitRequest,
    DocumentRequestCreate,
    EvaluateStudentRequest,
    OverrideCreateRequest,
    PlacementDriveCreateRequest,
    ReviewRequestRespond,
    RulePreviewRequest,
    RuleVersionCreateRequest,
)
from app.services.eligibility.evaluator import evaluate_student_for_drive, serialize_evaluation_report
from app.services.eligibility.rule_validator import ALLOWED_FIELD_CATALOG, ALLOWED_OPERATORS
from app.services.eligibility.workflow import (
    activate_rule_version,
    create_new_rule_version,
    create_non_destructive_override,
    create_placement_drive_with_rules,
    evaluate_drive_for_cohort,
    preview_rules_on_cohort,
    request_missing_documents,
    respond_to_review_request,
    review_student_appeal,
    submit_student_appeal,
)
from app.services.placement.drive_service import STUDENT_VISIBLE_DRIVE_STATUSES

router = APIRouter(prefix="/api/eligibility", tags=["placement-eligibility"])


def _serialize_drive(drive: PlacementDrive, db: Session) -> dict:
    active_rs = (
        db.query(PlacementDriveRuleSet)
        .filter(
            PlacementDriveRuleSet.drive_id == drive.id,
            PlacementDriveRuleSet.status == "ACTIVE",
        )
        .order_by(PlacementDriveRuleSet.version_number.desc())
        .first()
    )
    return {
        "id": drive.id,
        "title": drive.title,
        "company_name": drive.company_name,
        "role_title": drive.role_title,
        "description": drive.description,
        "application_deadline": drive.application_deadline.isoformat() if drive.application_deadline else None,
        "drive_status": drive.drive_status,
        "active_version": drive.active_version,
        "created_by_role": drive.created_by_role,
        "created_at": drive.created_at.isoformat() if drive.created_at else None,
        "active_rule_set": (
            {
                "id": active_rs.id,
                "version_number": active_rs.version_number,
                "status": active_rs.status,
                "approval_status": active_rs.approval_status,
                "allow_conditional": active_rs.allow_conditional,
                "group_logic": active_rs.group_logic,
                "rules": [
                    {
                        "id": r.id,
                        "rule_code": r.rule_code,
                        "group_key": r.group_key,
                        "category": r.category,
                        "criterion_label": r.criterion_label,
                        "field_key": r.field_key,
                        "operator": r.operator,
                        "target_value": r.target_value,
                        "is_mandatory": r.is_mandatory,
                        "allow_conditional": r.allow_conditional,
                        "requires_verified": r.requires_verified,
                        "conditional_note": r.conditional_note,
                    }
                    for r in active_rs.rules
                ],
            }
            if active_rs
            else None
        ),
    }


@router.get("/rule-metadata")
def get_rule_schema_metadata(
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    return {
        "operators": sorted(ALLOWED_OPERATORS),
        "fields": [
            {"field_key": k, "expected_type": v[0], "category": v[1], "label": v[2]}
            for k, v in ALLOWED_FIELD_CATALOG.items()
        ],
    }


@router.get("/drives")
def list_placement_drives(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == current_user.institution_id)
    if current_user.role == "student":
        q = q.filter(PlacementDrive.drive_status.in_(list(STUDENT_VISIBLE_DRIVE_STATUSES)))
    drives = q.order_by(PlacementDrive.created_at.desc()).all()
    return {"drives": [_serialize_drive(d, db) for d in drives]}


@router.post("/drives", status_code=201)
def create_drive_endpoint(
    payload: PlacementDriveCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    try:
        drive, rs = create_placement_drive_with_rules(
            db=db,
            creator=current_user,
            title=payload.title,
            company_name=payload.company_name,
            role_title=payload.role_title,
            description=payload.description,
            application_deadline=payload.application_deadline,
            drive_status=payload.drive_status,
            rules=[r.model_dump() for r in payload.rules],
            groups=[g.model_dump() for g in payload.groups],
            allow_conditional=payload.allow_conditional,
            group_logic=payload.group_logic,
            change_reason=payload.change_reason,
            activate_immediately=payload.activate_immediately,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive": _serialize_drive(drive, db), "rule_set_id": rs.id, "rule_set_status": rs.status}


@router.post("/drives/preview")
def preview_drive_rules_endpoint(
    payload: RulePreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        return preview_rules_on_cohort(
            db=db,
            institution_id=current_user.institution_id,
            rules=[r.model_dump() for r in payload.rules],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/drives/{drive_id}/rules", status_code=201)
def update_drive_rules_endpoint(
    drive_id: str,
    payload: RuleVersionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        rs = create_new_rule_version(
            db=db,
            drive=drive,
            actor=current_user,
            rules=[r.model_dump() for r in payload.rules],
            groups=[g.model_dump() for g in payload.groups],
            allow_conditional=payload.allow_conditional,
            group_logic=payload.group_logic,
            change_reason=payload.change_reason,
            activate_immediately=payload.activate_immediately,
            re_evaluate_existing=payload.re_evaluate_existing,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "drive_id": drive.id,
        "rule_set_id": rs.id,
        "version_number": rs.version_number,
        "status": rs.status,
    }


@router.get("/drives/{drive_id}/versions")
def get_drive_rule_versions(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter", "student")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)

    versions = (
        db.query(EligibilityRuleVersion)
        .filter(EligibilityRuleVersion.drive_id == drive.id)
        .order_by(EligibilityRuleVersion.version_number.desc())
        .all()
    )
    rule_sets = (
        db.query(PlacementDriveRuleSet)
        .filter(PlacementDriveRuleSet.drive_id == drive.id)
        .order_by(PlacementDriveRuleSet.version_number.desc())
        .all()
    )
    rs_map = {rs.id: rs for rs in rule_sets}
    return {
        "drive_id": drive.id,
        "active_version": drive.active_version,
        "versions": [
            {
                "rule_set_id": v.rule_set_id,
                "version_number": v.version_number,
                "status": rs_map[v.rule_set_id].status if v.rule_set_id in rs_map else "UNKNOWN",
                "approval_status": rs_map[v.rule_set_id].approval_status if v.rule_set_id in rs_map else "UNKNOWN",
                "change_reason": v.change_reason,
                "effective_date": v.effective_date.isoformat() if v.effective_date else None,
                "rules_snapshot": v.rules_snapshot,
            }
            for v in versions
        ],
    }


@router.post("/drives/{drive_id}/rule-sets/{rule_set_id}/activate")
def activate_rule_version_endpoint(
    drive_id: str,
    rule_set_id: str,
    re_evaluate: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    rs = (
        db.query(PlacementDriveRuleSet)
        .filter(PlacementDriveRuleSet.id == rule_set_id, PlacementDriveRuleSet.drive_id == drive.id)
        .first()
    )
    if not rs:
        raise HTTPException(status_code=404, detail="Rule set version not found.")

    activated = activate_rule_version(db, drive, rs, current_user, re_evaluate_existing=re_evaluate)
    return {
        "drive_id": drive.id,
        "activated_version": activated.version_number,
        "status": activated.status,
    }


@router.post("/drives/{drive_id}/evaluate")
def evaluate_single_student_endpoint(
    drive_id: str,
    payload: EvaluateStudentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)

    if current_user.role == "student":
        if payload.student_id and payload.student_id != current_user.id:
            raise HTTPException(status_code=403, detail="Students can only evaluate their own eligibility.")
        target_student = current_user
    else:
        if not payload.student_id:
            raise HTTPException(status_code=400, detail="student_id is required for admin single evaluation.")
        target_student = db.query(User).filter(User.id == payload.student_id, User.role == "student").first()
        if not target_student:
            raise HTTPException(status_code=404, detail="Target student not found.")
        enforce_tenant_isolation(current_user.institution_id, target_student.institution_id)

    try:
        ev = evaluate_student_for_drive(db, target_student, drive, actor=current_user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_evaluation_report(db, ev, drive=drive, student=target_student)


@router.post("/drives/{drive_id}/evaluate-cohort")
def evaluate_complete_drive_endpoint(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)
    try:
        reports = evaluate_drive_for_cohort(db, drive, actor=current_user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drive_id": drive.id, "evaluated_count": len(reports), "evaluations": reports}


@router.get("/student/drives")
def get_student_drives_and_eligibility(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    drives = (
        db.query(PlacementDrive)
        .filter(
            PlacementDrive.institution_id == current_user.institution_id,
            PlacementDrive.drive_status.in_(list(STUDENT_VISIBLE_DRIVE_STATUSES)),
        )
        .order_by(PlacementDrive.created_at.desc())
        .all()
    )

    appeals_by_eval = {
        a.evaluation_id: a
        for a in db.query(EligibilityAppeal)
        .filter(EligibilityAppeal.student_id == current_user.id)
        .order_by(EligibilityAppeal.created_at.desc())
        .all()
    }
    reviews_by_eval: dict[str, list[dict]] = {}
    for rq in (
        db.query(EligibilityReviewRequest)
        .filter(EligibilityReviewRequest.student_id == current_user.id)
        .order_by(EligibilityReviewRequest.created_at.desc())
        .all()
    ):
        reviews_by_eval.setdefault(rq.evaluation_id, []).append(
            {
                "id": rq.id,
                "request_type": rq.request_type,
                "requested_items": rq.requested_items,
                "notes": rq.notes,
                "status": rq.status,
                "student_response_note": rq.student_response_note,
                "submitted_document_url": rq.submitted_document_url,
            }
        )

    out = []
    for d in drives:
        latest_ev = (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id == d.id,
                EligibilityEvaluation.student_id == current_user.id,
                EligibilityEvaluation.is_latest.is_(True),
            )
            .first()
        )
        report = serialize_evaluation_report(db, latest_ev, drive=d, student=current_user) if latest_ev else None
        ap = appeals_by_eval.get(latest_ev.id) if latest_ev else None
        out.append(
            {
                "drive": _serialize_drive(d, db),
                "evaluation": report,
                "appeal": (
                    {
                        "id": ap.id,
                        "status": ap.status,
                        "reason": ap.reason,
                        "decision_reason": ap.decision_reason,
                        "created_at": ap.created_at.isoformat() if ap.created_at else None,
                    }
                    if ap
                    else None
                ),
                "review_requests": reviews_by_eval.get(latest_ev.id, []) if latest_ev else [],
            }
        )
    return {"items": out}


@router.get("/student/history")
def get_student_evaluation_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rows = (
        db.query(EligibilityEvaluation)
        .filter(EligibilityEvaluation.student_id == current_user.id)
        .order_by(EligibilityEvaluation.evaluated_at.desc())
        .limit(50)
        .all()
    )
    return {"history": [serialize_evaluation_report(db, r, student=current_user) for r in rows]}


@router.get("/evaluations/{evaluation_id}")
def get_single_evaluation_report(
    evaluation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Eligibility evaluation not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)
    if current_user.role == "student" and ev.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's eligibility report.")
    return serialize_evaluation_report(db, ev)


@router.get("/drives/{drive_id}/summary")
def get_drive_eligibility_summary(
    drive_id: str,
    status: str | None = Query(default=None),
    branch: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    min_cgpa: float | None = Query(default=None),
    max_cgpa: float | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)

    rows = (
        db.query(EligibilityEvaluation, User, StudentAcademicDetail)
        .join(User, User.id == EligibilityEvaluation.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(
            EligibilityEvaluation.drive_id == drive.id,
            EligibilityEvaluation.is_latest.is_(True),
        )
        .all()
    )

    counts = {
        "ELIGIBLE": 0,
        "NOT_ELIGIBLE": 0,
        "CONDITIONALLY_ELIGIBLE": 0,
        "INSUFFICIENT_DATA": 0,
        "PENDING_REVIEW": 0,
        "APPLICATION_CLOSED": 0,
    }
    filtered = []
    for ev, st, acad in rows:
        rep = serialize_evaluation_report(db, ev, drive=drive, student=st)
        eff = rep["effective_status"]
        counts[eff] = counts.get(eff, 0) + 1

        st_branch = (acad.department if acad else None) or st.department
        st_grad = (acad.graduation_year if acad else None) or st.graduation_year
        st_cgpa = acad.cgpa if acad else None

        if status and eff != status.upper():
            continue
        if branch and (not st_branch or branch.lower() not in st_branch.lower()):
            continue
        if graduation_year is not None and st_grad != graduation_year:
            continue
        if min_cgpa is not None and (st_cgpa is None or st_cgpa < min_cgpa):
            continue
        if max_cgpa is not None and (st_cgpa is None or st_cgpa > max_cgpa):
            continue

        rep["cgpa"] = st_cgpa
        rep["active_backlogs"] = acad.active_backlogs if acad else None
        filtered.append(rep)

    appeals = (
        db.query(EligibilityAppeal, User)
        .join(User, User.id == EligibilityAppeal.student_id)
        .filter(EligibilityAppeal.drive_id == drive.id)
        .order_by(EligibilityAppeal.created_at.desc())
        .all()
    )

    return {
        "drive": _serialize_drive(drive, db),
        "counts": counts,
        "total_evaluated": len(rows),
        "candidates": filtered,
        "appeals": [
            {
                "id": a.id,
                "evaluation_id": a.evaluation_id,
                "student_id": a.student_id,
                "student_name": u.full_name,
                "reason": a.reason,
                "supporting_evidence_url": a.supporting_evidence_url,
                "status": a.status,
                "decision_reason": a.decision_reason,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a, u in appeals
        ],
    }


@router.get("/drives/{drive_id}/export.csv")
def export_eligible_candidates_csv(
    drive_id: str,
    include_conditional: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)

    rows = (
        db.query(EligibilityEvaluation, User, StudentAcademicDetail)
        .join(User, User.id == EligibilityEvaluation.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(
            EligibilityEvaluation.drive_id == drive.id,
            EligibilityEvaluation.is_latest.is_(True),
        )
        .all()
    )

    allowed = {"ELIGIBLE"}
    if include_conditional:
        allowed.add("CONDITIONALLY_ELIGIBLE")

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["Student Name", "Email", "Roll No", "Branch", "Grad Year", "CGPA", "Effective Status", "Rule Version", "Has Override"]
    )
    for ev, st, acad in rows:
        rep = serialize_evaluation_report(db, ev, drive=drive, student=st)
        if rep["effective_status"] not in allowed:
            continue
        writer.writerow(
            [
                st.full_name,
                st.email,
                st.student_roll_no or "",
                (acad.department if acad else None) or st.department or "",
                (acad.graduation_year if acad else None) or st.graduation_year or "",
                acad.cgpa if (acad and acad.cgpa is not None) else "",
                rep["effective_status"],
                ev.rule_set_version,
                "Yes" if rep["has_admin_override"] else "No",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="eligible_{drive.company_name}_{drive.id[:8]}.csv"'},
    )


@router.post("/reviews/document-request", status_code=201)
def create_document_request_endpoint(
    payload: DocumentRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == payload.evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)
    req = request_missing_documents(
        db=db,
        evaluation=ev,
        admin_user=current_user,
        requested_items=payload.requested_items,
        notes=payload.notes,
        request_type=payload.request_type,
    )
    return {"id": req.id, "status": req.status, "requested_items": req.requested_items}


@router.post("/reviews/{review_id}/respond")
def respond_document_request_endpoint(
    review_id: str,
    payload: ReviewRequestRespond,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    req = db.query(EligibilityReviewRequest).filter(EligibilityReviewRequest.id == review_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Review request not found.")
    enforce_tenant_isolation(current_user.institution_id, req.institution_id)
    if req.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    try:
        updated = respond_to_review_request(
            db=db,
            req=req,
            student=current_user,
            response_note=payload.response_note,
            document_url=payload.document_url,
            document_name=payload.document_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": updated.id, "status": updated.status}


@router.post("/appeals", status_code=201)
def submit_appeal_endpoint(
    payload: AppealSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == payload.evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Eligibility evaluation not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)
    if ev.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Students can only appeal their own evaluations.")
    try:
        appeal = submit_student_appeal(
            db=db,
            evaluation=ev,
            student=current_user,
            reason=payload.reason,
            supporting_evidence_url=payload.supporting_evidence_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": appeal.id, "status": appeal.status, "reason": appeal.reason}


@router.post("/appeals/{appeal_id}/review")
def review_appeal_endpoint(
    appeal_id: str,
    payload: AppealReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    appeal = db.query(EligibilityAppeal).filter(EligibilityAppeal.id == appeal_id).first()
    if not appeal:
        raise HTTPException(status_code=404, detail="Appeal not found.")
    enforce_tenant_isolation(current_user.institution_id, appeal.institution_id)
    try:
        reviewed = review_student_appeal(
            db=db,
            appeal=appeal,
            admin_user=current_user,
            decision=payload.decision,
            decision_reason=payload.decision_reason,
            override_status=payload.override_status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": reviewed.id, "status": reviewed.status, "decision_reason": reviewed.decision_reason}


@router.post("/evaluations/{evaluation_id}/override")
def override_evaluation_endpoint(
    evaluation_id: str,
    payload: OverrideCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == evaluation_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    enforce_tenant_isolation(current_user.institution_id, ev.institution_id)
    try:
        create_non_destructive_override(
            db=db,
            evaluation=ev,
            admin_user=current_user,
            new_status=payload.new_status,
            reason=payload.reason,
            evidence_reference=payload.evidence_reference,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_evaluation_report(db, ev)


@router.get("/audit-logs")
def get_eligibility_audit_logs(
    drive_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    q = db.query(EligibilityAuditLog).filter(
        EligibilityAuditLog.institution_id == current_user.institution_id
    )
    if drive_id:
        q = q.filter(EligibilityAuditLog.drive_id == drive_id)
    rows = q.order_by(EligibilityAuditLog.created_at.desc()).limit(100).all()
    return {
        "logs": [
            {
                "id": l.id,
                "drive_id": l.drive_id,
                "evaluation_id": l.evaluation_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "details": l.details,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in rows
        ]
    }
