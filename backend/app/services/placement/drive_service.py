"""Placement Drive Management, JD Ingestion, Approval State Machine, and Versioning Service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.drive_management_models import (
    PlacementAuditLog,
    PlacementDriveApproval,
    PlacementDriveDocument,
    PlacementDriveVersion,
    SelectionStage,
)
from app.models.eligibility_models import PlacementDrive, PlacementDriveRuleSet
from app.models.entities import User
from app.models.gap_models import Company, JobDescription
from app.services.eligibility.rule_validator import validate_rule_spec
from app.services.eligibility.workflow import _persist_rule_set_version, evaluate_drive_for_cohort
from app.services.gap.jd_parser import JobIngestionError, persist_job_description_with_requirements
from app.services.placement.company_service import assert_recruiter_company_access
from app.services.placement.notifications import notify_cohort_students

DRIVE_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"PENDING_APPROVAL", "APPROVED", "CANCELLED", "ARCHIVED"},
    "PENDING_APPROVAL": {"APPROVED", "DRAFT", "CANCELLED"},
    "APPROVED": {"PUBLISHED", "APPLICATION_OPEN", "CANCELLED"},
    "PUBLISHED": {"APPLICATION_OPEN", "APPLICATION_CLOSED", "CANCELLED"},
    "APPLICATION_OPEN": {"APPLICATION_CLOSED", "IN_PROGRESS", "CANCELLED"},
    "APPLICATION_CLOSED": {"APPLICATION_OPEN", "IN_PROGRESS", "COMPLETED", "ARCHIVED", "CANCELLED"},
    "IN_PROGRESS": {"COMPLETED", "CANCELLED", "ARCHIVED"},
    "COMPLETED": {"ARCHIVED"},
    "CANCELLED": {"ARCHIVED"},
    "ARCHIVED": set(),
    # Legacy eligibility aliases preserved for full backward compatibility
    "OPEN": {"APPLICATION_CLOSED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "CLOSED"},
    "CLOSED": {"APPLICATION_OPEN", "COMPLETED", "ARCHIVED"},
}

STUDENT_VISIBLE_DRIVE_STATUSES = {
    "PUBLISHED",
    "APPLICATION_OPEN",
    "APPLICATION_CLOSED",
    "IN_PROGRESS",
    "COMPLETED",
    "OPEN",
    "CLOSED",
}

APPLY_OPEN_DRIVE_STATUSES = {"PUBLISHED", "APPLICATION_OPEN", "OPEN"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_managed_drive(
    db: Session,
    creator: User,
    *,
    company_id: str,
    title: str,
    role_title: str,
    description: str | None = None,
    raw_jd_text: str | None = None,
    job_location: str | None = None,
    work_mode: str | None = None,
    employment_type: str | None = None,
    opportunity_type: str | None = None,
    eligible_batches: list[int] | None = None,
    eligible_branches: list[str] | None = None,
    required_skills: list[str] | None = None,
    compensation_range: str | None = None,
    openings_count: int | None = None,
    application_open_at: datetime | None = None,
    application_deadline: datetime | None = None,
    drive_schedule: str | None = None,
    policy_allow_insufficient_data_apply: bool = False,
    rules: list[dict[str, Any]] | None = None,
    stages: list[dict[str, Any]] | None = None,
    submit_for_approval: bool = False,
) -> PlacementDrive:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company or company.institution_id != creator.institution_id:
        raise LookupError("Company not found in your institution.")
    if not company.is_active:
        raise ValueError("Cannot create a drive for a deactivated company.")

    assert_recruiter_company_access(db, creator, company.id, required_perm="can_manage_drives")

    open_dt = _as_utc(application_open_at)
    dead_dt = _as_utc(application_deadline)
    if open_dt and dead_dt and open_dt >= dead_dt:
        raise ValueError("application_open_at must be strictly earlier than application_deadline.")

    # Optional JD ingestion through Industry Skill Gap Analysis Agent
    jd_id: str | None = None
    extracted_skill_names: list[str] = []
    if raw_jd_text and raw_jd_text.strip():
        try:
            jd, _, req_rows, _ = persist_job_description_with_requirements(
                db=db,
                actor=creator,
                title=title.strip(),
                role_category=role_title.strip(),
                raw_description=raw_jd_text.strip(),
                company_name=company.name,
                source_type="RECRUITER_SUBMITTED" if creator.role == "recruiter" else "TNP_ADMIN_SUBMITTED",
            )
            jd_id = jd.id
            extracted_skill_names = [
                (r.skill.canonical_name if r.skill else r.original_term) for r in req_rows
            ]
        except JobIngestionError:
            # Allow descriptive JDs without strict technical skill keyword failure unless desired
            pass

    recruiter_skills = [s.strip() for s in (required_skills or []) if s.strip()]
    merged_skills = list(dict.fromkeys([*recruiter_skills, *extracted_skill_names]))

    # Never publish automatically without authorization
    initial_status = "PENDING_APPROVAL" if submit_for_approval else "DRAFT"

    drive = PlacementDrive(
        institution_id=creator.institution_id,
        company_id=company.id,
        job_description_id=jd_id,
        title=title.strip(),
        company_name=company.name,
        role_title=role_title.strip(),
        description=(description or raw_jd_text or "").strip() or None,
        job_location=job_location.strip() if job_location else None,
        work_mode=work_mode.upper() if work_mode else None,
        employment_type=employment_type.upper() if employment_type else None,
        opportunity_type=opportunity_type.upper() if opportunity_type else None,
        eligible_batches=eligible_batches or [],
        eligible_branches=eligible_branches or [],
        required_skills=merged_skills,
        compensation_range=compensation_range.strip() if compensation_range else None,
        openings_count=openings_count,
        application_open_at=open_dt,
        application_deadline=dead_dt,
        drive_schedule=drive_schedule.strip() if drive_schedule else None,
        policy_allow_insufficient_data_apply=policy_allow_insufficient_data_apply,
        drive_status=initial_status,
        active_version=1,
        created_by_user_id=creator.id,
        created_by_role=creator.role,
    )
    db.add(drive)
    db.flush()

    # Authoritative Eligibility Rule Set (from caller rules; if empty, derive safely from batches/branches/skills or fail cleanly)
    raw_rules = list(rules or [])
    if not raw_rules:
        if eligible_batches:
            raw_rules.append(
                {"field_key": "graduation_year", "operator": "IN", "target_value": eligible_batches, "is_mandatory": True}
            )
        if eligible_branches:
            raw_rules.append(
                {"field_key": "branch", "operator": "IN", "target_value": eligible_branches, "is_mandatory": True}
            )
        if recruiter_skills:
            raw_rules.append(
                {"field_key": "required_skills", "operator": "IN", "target_value": recruiter_skills, "is_mandatory": True}
            )
    if not raw_rules:
        raise ValueError("Configure at least one eligibility rule, eligible batch, branch, or required skill.")

    validated_rules = [validate_rule_spec(r) for r in raw_rules]
    _persist_rule_set_version(
        db=db,
        drive=drive,
        actor=creator,
        version_number=1,
        status="ACTIVE" if creator.role == "tnp_admin" else "DRAFT",
        approval_status="APPROVED" if creator.role == "tnp_admin" else "PENDING",
        allow_conditional=True,
        group_logic="AND",
        validated_rules=validated_rules,
        groups=[],
        change_reason="Initial placement drive configuration",
    )

    stage_specs = stages or [
        {"stage_name": "Application Review", "stage_type": "APPLICATION_REVIEW", "is_mandatory": True},
        {"stage_name": "Technical Interview", "stage_type": "TECHNICAL_INTERVIEW", "is_mandatory": True},
        {"stage_name": "Offer Release", "stage_type": "OFFER", "is_mandatory": True},
    ]
    for idx, st in enumerate(stage_specs, start=1):
        db.add(
            SelectionStage(
                drive_id=drive.id,
                stage_order=idx,
                stage_name=str(st["stage_name"]).strip()[:120],
                stage_type=str(st.get("stage_type") or "INTERVIEW").upper(),
                is_mandatory=bool(st.get("is_mandatory", True)),
            )
        )

    db.add(
        PlacementDriveVersion(
            drive_id=drive.id,
            version_number=1,
            snapshot={
                "title": drive.title,
                "role_title": drive.role_title,
                "status": drive.drive_status,
                "compensation_range": drive.compensation_range,
                "required_skills": drive.required_skills,
            },
            changed_by_user_id=creator.id,
            change_reason="Initial creation",
        )
    )
    if submit_for_approval:
        db.add(
            PlacementDriveApproval(
                drive_id=drive.id,
                action="SUBMITTED",
                actor_user_id=creator.id,
                actor_role=creator.role,
                notes="Submitted for T&P Admin approval.",
            )
        )
    db.add(
        PlacementAuditLog(
            institution_id=creator.institution_id,
            entity_type="PlacementDrive",
            entity_id=drive.id,
            actor_user_id=creator.id,
            actor_role=creator.role,
            action="DRIVE_CREATED",
            details={"company": company.name, "role": drive.role_title, "status": drive.drive_status},
        )
    )
    db.commit()
    db.refresh(drive)
    return drive


def update_drive_and_jd(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    *,
    title: str | None = None,
    description: str | None = None,
    raw_jd_text: str | None = None,
    job_location: str | None = None,
    work_mode: str | None = None,
    compensation_range: str | None = None,
    openings_count: int | None = None,
    application_deadline: datetime | None = None,
    required_skills: list[str] | None = None,
    change_reason: str = "Updated placement drive details",
) -> PlacementDrive:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_manage_drives")

    if title:
        drive.title = title.strip()
    if description is not None:
        drive.description = description.strip() or None
    if job_location is not None:
        drive.job_location = job_location.strip() or None
    if work_mode is not None:
        drive.work_mode = work_mode.upper()
    if compensation_range is not None:
        drive.compensation_range = compensation_range.strip() or None
    if openings_count is not None:
        drive.openings_count = openings_count
    if application_deadline is not None:
        dead_dt = _as_utc(application_deadline)
        open_dt = _as_utc(drive.application_open_at)
        if open_dt and dead_dt and open_dt >= dead_dt:
            raise ValueError("application_deadline must be later than application_open_at.")
        drive.application_deadline = dead_dt

    extracted_names: list[str] = []
    if raw_jd_text and raw_jd_text.strip():
        try:
            jd, _, req_rows, _ = persist_job_description_with_requirements(
                db=db,
                actor=actor,
                title=drive.title,
                role_category=drive.role_title,
                raw_description=raw_jd_text.strip(),
                company_name=drive.company_name,
                existing_jd_id=drive.job_description_id,
            )
            drive.job_description_id = jd.id
            drive.description = jd.raw_description
            extracted_names = [
                (r.skill.canonical_name if r.skill else r.original_term) for r in req_rows
            ]
        except JobIngestionError:
            drive.description = raw_jd_text.strip()

    if required_skills is not None or extracted_names:
        base = required_skills if required_skills is not None else list(drive.required_skills or [])
        drive.required_skills = list(dict.fromkeys([*base, *extracted_names]))

    max_v = (
        db.query(PlacementDriveVersion)
        .filter(PlacementDriveVersion.drive_id == drive.id)
        .count()
    )
    db.add(
        PlacementDriveVersion(
            drive_id=drive.id,
            version_number=max_v + 1,
            snapshot={
                "title": drive.title,
                "description": drive.description,
                "compensation_range": drive.compensation_range,
                "required_skills": drive.required_skills,
                "application_deadline": drive.application_deadline.isoformat() if drive.application_deadline else None,
            },
            changed_by_user_id=actor.id,
            change_reason=change_reason,
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="PlacementDrive",
            entity_id=drive.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="DRIVE_UPDATED",
            details={"reason": change_reason, "version": max_v + 1},
        )
    )
    db.commit()
    db.refresh(drive)
    return drive


def transition_drive_status(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    target_status: str,
    notes: str | None = None,
) -> PlacementDrive:
    target = target_status.strip().upper()
    current = drive.drive_status.upper()
    if target not in DRIVE_STATUS_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid drive state transition: '{current}' -> '{target}'.")

    # Recruiter can only submit DRAFT -> PENDING_APPROVAL (or cancel own drive); Admin approves/publishes/opens
    if target in {"APPROVED", "PUBLISHED", "APPLICATION_OPEN"} and actor.role != "tnp_admin":
        raise PermissionError("Only T&P Administrators can approve, publish, or open placement drives.")
    if actor.role == "recruiter":
        assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_manage_drives")

    drive.drive_status = target

    # When T&P Admin approves or publishes, ensure the latest rule set is activated seamlessly
    if target in {"APPROVED", "PUBLISHED", "APPLICATION_OPEN"}:
        active_rs = (
            db.query(PlacementDriveRuleSet)
            .filter(
                PlacementDriveRuleSet.drive_id == drive.id,
                PlacementDriveRuleSet.status == "ACTIVE",
            )
            .first()
        )
        if not active_rs:
            draft_rs = (
                db.query(PlacementDriveRuleSet)
                .filter(PlacementDriveRuleSet.drive_id == drive.id)
                .order_by(PlacementDriveRuleSet.version_number.desc())
                .first()
            )
            if draft_rs:
                draft_rs.status = "ACTIVE"
                draft_rs.approval_status = "APPROVED"
                draft_rs.approved_by_user_id = actor.id
                drive.active_version = draft_rs.version_number

    db.add(
        PlacementDriveApproval(
            drive_id=drive.id,
            action=target,
            actor_user_id=actor.id,
            actor_role=actor.role,
            notes=notes,
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="PlacementDrive",
            entity_id=drive.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=f"DRIVE_{target}",
            details={"from": current, "to": target, "notes": notes},
        )
    )
    db.flush()

    if target in {"PUBLISHED", "APPLICATION_OPEN"}:
        notify_cohort_students(
            db,
            institution_id=drive.institution_id,
            event_type="DRIVE_PUBLISHED" if target == "PUBLISHED" else "APPLICATION_OPEN",
            title=f"{drive.company_name} — {drive.role_title}",
            message=f"Placement drive '{drive.title}' is now {target.replace('_', ' ').lower()}. Check your eligibility to apply.",
            entity_type="PlacementDrive",
            entity_id=drive.id,
        )

    db.commit()

    # Auto-evaluate cohort upon publishing/opening so students immediately see statuses
    if target in {"PUBLISHED", "APPLICATION_OPEN"} and actor.role == "tnp_admin":
        try:
            evaluate_drive_for_cohort(db, drive, actor=actor)
        except ValueError:
            pass

    db.refresh(drive)
    return drive


def save_drive_document(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    *,
    filename: str,
    mime_type: str,
    file_bytes: bytes | None,
    document_type: str = "JOB_DESCRIPTION",
    storage_backend: str = "database",
    storage_object_key: str | None = None,
) -> PlacementDriveDocument:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_manage_drives")
    if file_bytes and len(file_bytes) > 5_242_880:
        raise ValueError("Uploaded document exceeds 5 MB limit.")
    doc = PlacementDriveDocument(
        drive_id=drive.id,
        title=filename[:200],
        document_type=document_type.upper(),
        storage_backend=storage_backend,
        storage_object_key=storage_object_key,
        file_bytes=file_bytes,
        mime_type=mime_type[:120],
        uploaded_by_user_id=actor.id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def serialize_managed_drive(db: Session, drive: PlacementDrive) -> dict[str, Any]:
    jd = db.query(JobDescription).filter(JobDescription.id == drive.job_description_id).first() if drive.job_description_id else None
    stages = (
        db.query(SelectionStage)
        .filter(SelectionStage.drive_id == drive.id)
        .order_by(SelectionStage.stage_order.asc())
        .all()
    )
    approvals = (
        db.query(PlacementDriveApproval)
        .filter(PlacementDriveApproval.drive_id == drive.id)
        .order_by(PlacementDriveApproval.created_at.desc())
        .all()
    )
    return {
        "id": drive.id,
        "company_id": drive.company_id,
        "company_name": drive.company_name,
        "title": drive.title,
        "role_title": drive.role_title,
        "description": drive.description,
        "job_description_id": drive.job_description_id,
        "jd_version": jd.current_version if jd else None,
        "job_location": drive.job_location,
        "work_mode": drive.work_mode,
        "employment_type": drive.employment_type,
        "opportunity_type": drive.opportunity_type,
        "eligible_batches": drive.eligible_batches or [],
        "eligible_branches": drive.eligible_branches or [],
        "required_skills": drive.required_skills or [],
        "compensation_range": drive.compensation_range,
        "openings_count": drive.openings_count,
        "application_open_at": drive.application_open_at.isoformat() if drive.application_open_at else None,
        "application_deadline": drive.application_deadline.isoformat() if drive.application_deadline else None,
        "drive_schedule": drive.drive_schedule,
        "policy_allow_insufficient_data_apply": drive.policy_allow_insufficient_data_apply,
        "drive_status": drive.drive_status,
        "active_version": drive.active_version,
        "created_by_role": drive.created_by_role,
        "created_at": drive.created_at.isoformat() if drive.created_at else None,
        "selection_stages": [
            {"id": s.id, "order": s.stage_order, "name": s.stage_name, "type": s.stage_type, "is_mandatory": s.is_mandatory}
            for s in stages
        ],
        "approvals": [
            {"action": a.action, "actor_role": a.actor_role, "notes": a.notes, "at": a.created_at.isoformat() if a.created_at else None}
            for a in approvals
        ],
    }
