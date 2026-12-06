"""Rule versioning, cohort bulk evaluation, human review, appeals, and non-destructive overrides."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.eligibility_models import (
    EligibilityAppeal,
    EligibilityAuditLog,
    EligibilityEvaluation,
    EligibilityOverride,
    EligibilityReviewRequest,
    EligibilityRule,
    EligibilityRuleGroup,
    EligibilityRuleVersion,
    PlacementDrive,
    PlacementDriveRuleSet,
)
from app.models.entities import User
from app.models.skill_models import StudentAcademicDetail
from app.services.eligibility.evaluator import (
    collect_student_eligibility_facts,
    evaluate_student_for_drive,
    serialize_evaluation_report,
    _eval_single_rule,
)
from app.services.eligibility.rule_validator import validate_rule_spec
from app.services.skills.project_analyzer import sanitize_optional_url


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_placement_drive_with_rules(
    db: Session,
    creator: User,
    *,
    title: str,
    company_name: str,
    role_title: str,
    description: str | None,
    application_deadline: datetime | None,
    drive_status: str,
    rules: list[dict[str, Any]],
    groups: list[dict[str, Any]] | None = None,
    allow_conditional: bool = True,
    group_logic: str = "AND",
    change_reason: str = "Initial placement drive eligibility rule set",
    activate_immediately: bool = True,
) -> tuple[PlacementDrive, PlacementDriveRuleSet]:
    validated_rules = [validate_rule_spec(r) for r in rules]
    if not validated_rules:
        raise ValueError("At least one eligibility rule is required for a placement drive.")

    # Only T&P Admin can activate immediately; Recruiter submissions start as DRAFT pending approval unless admin activates
    effective_activate = activate_immediately and (creator.role == "tnp_admin")
    rs_status = "ACTIVE" if effective_activate else "DRAFT"
    approval_status = "APPROVED" if creator.role == "tnp_admin" else "PENDING"

    drive = PlacementDrive(
        institution_id=creator.institution_id,
        title=title.strip(),
        company_name=company_name.strip(),
        role_title=role_title.strip(),
        description=description.strip() if description else None,
        application_deadline=application_deadline,
        drive_status=drive_status.upper() if effective_activate else "DRAFT",
        active_version=1,
        created_by_user_id=creator.id,
        created_by_role=creator.role,
    )
    db.add(drive)
    db.flush()

    rule_set = _persist_rule_set_version(
        db=db,
        drive=drive,
        actor=creator,
        version_number=1,
        status=rs_status,
        approval_status=approval_status,
        allow_conditional=allow_conditional,
        group_logic=group_logic.upper(),
        validated_rules=validated_rules,
        groups=groups or [],
        change_reason=change_reason,
    )

    db.add(
        EligibilityAuditLog(
            institution_id=creator.institution_id,
            drive_id=drive.id,
            actor_user_id=creator.id,
            actor_role=creator.role,
            action="DRIVE_CREATED",
            details={
                "company_name": drive.company_name,
                "role_title": drive.role_title,
                "rule_count": len(validated_rules),
                "rule_set_status": rs_status,
            },
        )
    )
    db.commit()
    db.refresh(drive)
    db.refresh(rule_set)
    return drive, rule_set


def _persist_rule_set_version(
    db: Session,
    drive: PlacementDrive,
    actor: User,
    version_number: int,
    status: str,
    approval_status: str,
    allow_conditional: bool,
    group_logic: str,
    validated_rules: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    change_reason: str,
) -> PlacementDriveRuleSet:
    rs = PlacementDriveRuleSet(
        drive_id=drive.id,
        institution_id=drive.institution_id,
        version_number=version_number,
        status=status,
        allow_conditional=allow_conditional,
        group_logic=group_logic,
        change_reason=change_reason,
        created_by_user_id=actor.id,
        approved_by_user_id=actor.id if approval_status == "APPROVED" else None,
        approval_status=approval_status,
    )
    db.add(rs)
    db.flush()

    for g in groups:
        db.add(
            EligibilityRuleGroup(
                rule_set_id=rs.id,
                group_key=str(g["group_key"]).strip()[:64],
                label=str(g.get("label") or g["group_key"]).strip()[:200],
                logic_operator=str(g.get("logic_operator") or "AND").upper(),
                is_mandatory=bool(g.get("is_mandatory", True)),
            )
        )

    snapshot_list: list[dict[str, Any]] = []
    for idx, r in enumerate(validated_rules, start=1):
        rule_row = EligibilityRule(
            rule_set_id=rs.id,
            rule_code=r["rule_code"],
            group_key=r["group_key"],
            category=r["category"],
            criterion_label=r["criterion_label"],
            field_key=r["field_key"],
            operator=r["operator"],
            target_value=r["target_value"],
            is_mandatory=r["is_mandatory"],
            allow_conditional=r["allow_conditional"],
            requires_verified=r["requires_verified"],
            conditional_note=r["conditional_note"],
            source=actor.role.upper(),
            approval_status=approval_status,
            created_by=actor.id,
            rule_order=idx,
        )
        db.add(rule_row)
        snapshot_list.append({**r, "order": idx})

    db.add(
        EligibilityRuleVersion(
            drive_id=drive.id,
            rule_set_id=rs.id,
            version_number=version_number,
            rules_snapshot=snapshot_list,
            change_reason=change_reason,
            changed_by_user_id=actor.id,
        )
    )
    db.flush()
    return rs


def create_new_rule_version(
    db: Session,
    drive: PlacementDrive,
    actor: User,
    *,
    rules: list[dict[str, Any]],
    groups: list[dict[str, Any]] | None = None,
    allow_conditional: bool = True,
    group_logic: str = "AND",
    change_reason: str,
    activate_immediately: bool = False,
    re_evaluate_existing: bool = True,
) -> PlacementDriveRuleSet:
    """Create v(N+1) without deleting or overwriting previous rule versions."""
    validated_rules = [validate_rule_spec(r) for r in rules]
    if not validated_rules:
        raise ValueError("Rule set cannot be empty.")

    max_ver = max((rs.version_number for rs in drive.rule_sets), default=0)
    new_ver = max_ver + 1

    can_activate = activate_immediately and actor.role == "tnp_admin"
    rs_status = "ACTIVE" if can_activate else "DRAFT"
    approval = "APPROVED" if actor.role == "tnp_admin" else "PENDING"

    if can_activate:
        db.query(PlacementDriveRuleSet).filter(
            PlacementDriveRuleSet.drive_id == drive.id,
            PlacementDriveRuleSet.status == "ACTIVE",
        ).update({"status": "ARCHIVED"})
        drive.active_version = new_ver
        if drive.drive_status == "DRAFT":
            drive.drive_status = "OPEN"

    rs = _persist_rule_set_version(
        db=db,
        drive=drive,
        actor=actor,
        version_number=new_ver,
        status=rs_status,
        approval_status=approval,
        allow_conditional=allow_conditional,
        group_logic=group_logic.upper(),
        validated_rules=validated_rules,
        groups=groups or [],
        change_reason=change_reason,
    )

    db.add(
        EligibilityAuditLog(
            institution_id=drive.institution_id,
            drive_id=drive.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="RULE_VERSION_CREATED",
            details={"version_number": new_ver, "status": rs_status, "reason": change_reason},
        )
    )
    db.commit()

    if can_activate and re_evaluate_existing:
        evaluate_drive_for_cohort(db, drive, actor=actor)

    db.refresh(rs)
    return rs


def activate_rule_version(
    db: Session,
    drive: PlacementDrive,
    rule_set: PlacementDriveRuleSet,
    admin_user: User,
    re_evaluate_existing: bool = True,
) -> PlacementDriveRuleSet:
    db.query(PlacementDriveRuleSet).filter(
        PlacementDriveRuleSet.drive_id == drive.id,
        PlacementDriveRuleSet.status == "ACTIVE",
        PlacementDriveRuleSet.id != rule_set.id,
    ).update({"status": "ARCHIVED"})

    rule_set.status = "ACTIVE"
    rule_set.approval_status = "APPROVED"
    rule_set.approved_by_user_id = admin_user.id
    rule_set.effective_date = _utcnow()
    drive.active_version = rule_set.version_number
    if drive.drive_status == "DRAFT":
        drive.drive_status = "OPEN"

    db.add(
        EligibilityAuditLog(
            institution_id=drive.institution_id,
            drive_id=drive.id,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
            action="RULE_VERSION_ACTIVATED",
            details={"version_number": rule_set.version_number},
        )
    )
    db.commit()

    if re_evaluate_existing:
        evaluate_drive_for_cohort(db, drive, actor=admin_user)

    db.refresh(rule_set)
    return rule_set


def preview_rules_on_cohort(
    db: Session,
    institution_id: str,
    rules: list[dict[str, Any]],
) -> dict[str, Any]:
    """Dry-run rule validation & impact simulation on existing cohort WITHOUT modifying DB."""
    validated = [validate_rule_spec(r) for r in rules]
    temp_rules = [EligibilityRule(**{k: v for k, v in vr.items() if k in EligibilityRule.__table__.columns}) for vr in validated]

    students = (
        db.query(User)
        .filter(User.institution_id == institution_id, User.role == "student", User.is_active.is_(True))
        .all()
    )
    counts = {"ELIGIBLE": 0, "NOT_ELIGIBLE": 0, "INSUFFICIENT_DATA": 0, "PENDING_REVIEW": 0, "CONDITIONAL": 0}
    for st in students:
        facts = collect_student_eligibility_facts(db, st)
        outcomes = [_eval_single_rule(tr, facts)["outcome"] for tr in temp_rules if tr.is_mandatory]
        if "FAIL" in outcomes:
            counts["NOT_ELIGIBLE"] += 1
        elif "INSUFFICIENT_DATA" in outcomes:
            counts["INSUFFICIENT_DATA"] += 1
        elif "PENDING_REVIEW" in outcomes or "UNVERIFIED" in outcomes:
            counts["PENDING_REVIEW"] += 1
        elif "CONDITIONAL" in outcomes:
            counts["CONDITIONAL"] += 1
        else:
            counts["ELIGIBLE"] += 1
    return {"total_students_scanned": len(students), "projected_counts": counts}


def evaluate_drive_for_cohort(
    db: Session,
    drive: PlacementDrive,
    actor: User,
) -> list[dict[str, Any]]:
    students = (
        db.query(User)
        .filter(
            User.institution_id == drive.institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        .all()
    )
    reports = []
    for st in students:
        ev = evaluate_student_for_drive(db, st, drive, actor=actor)
        reports.append(serialize_evaluation_report(db, ev, drive=drive, student=st))
    return reports


def request_missing_documents(
    db: Session,
    evaluation: EligibilityEvaluation,
    admin_user: User,
    requested_items: list[str],
    notes: str,
    request_type: str = "DOCUMENT_REQUEST",
) -> EligibilityReviewRequest:
    req = EligibilityReviewRequest(
        institution_id=evaluation.institution_id,
        evaluation_id=evaluation.id,
        drive_id=evaluation.drive_id,
        student_id=evaluation.student_id,
        requested_by_user_id=admin_user.id,
        request_type=request_type,
        requested_items=[x.strip() for x in requested_items if x.strip()],
        notes=notes.strip(),
        status="OPEN",
    )
    db.add(req)
    db.add(
        EligibilityAuditLog(
            institution_id=evaluation.institution_id,
            drive_id=evaluation.drive_id,
            evaluation_id=evaluation.id,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
            action="DOCUMENT_REQUEST_CREATED",
            details={"requested_items": req.requested_items},
        )
    )
    db.commit()
    db.refresh(req)
    return req


def respond_to_review_request(
    db: Session,
    req: EligibilityReviewRequest,
    student: User,
    response_note: str,
    document_url: str | None = None,
    document_name: str | None = None,
) -> EligibilityReviewRequest:
    clean_url = sanitize_optional_url(document_url) if document_url else None
    req.student_response_note = response_note.strip()
    req.submitted_document_url = clean_url
    req.status = "SUBMITTED"

    if document_name:
        acad = (
            db.query(StudentAcademicDetail)
            .filter(StudentAcademicDetail.student_id == student.id)
            .first()
        )
        if not acad:
            acad = StudentAcademicDetail(institution_id=student.institution_id, student_id=student.id)
            db.add(acad)
        docs = list(acad.verified_documents or [])
        docs.append({"name": document_name.strip(), "url": clean_url, "status": "SUBMITTED"})
        acad.verified_documents = docs

    db.commit()
    db.refresh(req)
    return req


def submit_student_appeal(
    db: Session,
    evaluation: EligibilityEvaluation,
    student: User,
    reason: str,
    supporting_evidence_url: str | None = None,
) -> EligibilityAppeal:
    clean_url = sanitize_optional_url(supporting_evidence_url) if supporting_evidence_url else None
    appeal = EligibilityAppeal(
        institution_id=evaluation.institution_id,
        evaluation_id=evaluation.id,
        drive_id=evaluation.drive_id,
        student_id=student.id,
        reason=reason.strip(),
        supporting_evidence_url=clean_url,
        status="PENDING",
    )
    db.add(appeal)
    db.add(
        EligibilityAuditLog(
            institution_id=student.institution_id,
            drive_id=evaluation.drive_id,
            evaluation_id=evaluation.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="APPEAL_SUBMITTED",
            details={"reason": appeal.reason},
        )
    )
    db.commit()
    db.refresh(appeal)
    return appeal


def create_non_destructive_override(
    db: Session,
    evaluation: EligibilityEvaluation,
    admin_user: User,
    new_status: str,
    reason: str,
    evidence_reference: str | None = None,
) -> EligibilityOverride:
    """
    Record an authorized T&P Admin override WITHOUT altering the original deterministic
    `EligibilityEvaluation.status` or `EligibilityRuleResult` records.
    """
    valid_statuses = {"ELIGIBLE", "NOT_ELIGIBLE", "CONDITIONALLY_ELIGIBLE", "PENDING_REVIEW", "INSUFFICIENT_DATA"}
    target = new_status.strip().upper()
    if target not in valid_statuses:
        raise ValueError(f"Unsupported override status '{new_status}'.")

    # Deactivate prior overrides on the same evaluation
    db.query(EligibilityOverride).filter(
        EligibilityOverride.evaluation_id == evaluation.id,
        EligibilityOverride.is_active.is_(True),
    ).update({"is_active": False})

    ov = EligibilityOverride(
        institution_id=evaluation.institution_id,
        evaluation_id=evaluation.id,
        drive_id=evaluation.drive_id,
        student_id=evaluation.student_id,
        rule_set_version=evaluation.rule_set_version,
        previous_status=evaluation.status,
        new_status=target,
        reason=reason.strip(),
        evidence_reference=evidence_reference.strip() if evidence_reference else None,
        admin_user_id=admin_user.id,
        is_active=True,
    )
    db.add(ov)
    db.add(
        EligibilityAuditLog(
            institution_id=evaluation.institution_id,
            drive_id=evaluation.drive_id,
            evaluation_id=evaluation.id,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
            action="ELIGIBILITY_OVERRIDDEN",
            details={
                "original_status": evaluation.status,
                "new_status": target,
                "reason": ov.reason,
                "rule_set_version": evaluation.rule_set_version,
            },
        )
    )
    db.commit()
    db.refresh(ov)
    return ov


def review_student_appeal(
    db: Session,
    appeal: EligibilityAppeal,
    admin_user: User,
    decision: str,  # APPROVED | REJECTED
    decision_reason: str,
    override_status: str | None = None,
) -> EligibilityAppeal:
    dec = decision.strip().upper()
    if dec not in {"APPROVED", "REJECTED"}:
        raise ValueError("Decision must be APPROVED or REJECTED.")

    appeal.status = dec
    appeal.reviewed_by_user_id = admin_user.id
    appeal.decision_reason = decision_reason.strip()
    appeal.reviewed_at = _utcnow()

    if dec == "APPROVED" and override_status:
        ev = db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == appeal.evaluation_id).first()
        if ev:
            create_non_destructive_override(
                db=db,
                evaluation=ev,
                admin_user=admin_user,
                new_status=override_status,
                reason=f"Appeal approved: {appeal.decision_reason}",
                evidence_reference=f"appeal:{appeal.id}",
            )

    db.add(
        EligibilityAuditLog(
            institution_id=appeal.institution_id,
            drive_id=appeal.drive_id,
            evaluation_id=appeal.evaluation_id,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
            action=f"APPEAL_{dec}",
            details={"appeal_id": appeal.id, "decision_reason": appeal.decision_reason},
        )
    )
    db.commit()
    db.refresh(appeal)
    return appeal
