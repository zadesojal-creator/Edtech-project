from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.governance_models import (
    GovernanceDecisionExplanation,
    GovernancePolicyVersion,
    GovernanceReviewCase,
    GovernanceReviewComment,
)
from app.services.governance.audit_service import record_governance_event
from app.services.governance.fairness_service import get_or_create_active_policy


def serialize_review_case(
    db: Session,
    case: GovernanceReviewCase,
) -> dict[str, Any]:
    comments = (
        db.query(GovernanceReviewComment)
        .filter(GovernanceReviewComment.review_case_id == case.id)
        .order_by(GovernanceReviewComment.created_at.asc())
        .all()
    )
    return {
        "id": case.id,
        "trigger_type": case.trigger_type,
        "priority": case.priority,
        "status": case.status,
        "related_decision_id": case.related_decision_id,
        "entity_type": case.entity_type,
        "entity_id": case.entity_id,
        "student_id": case.student_id,
        "submitted_by_user_id": case.submitted_by_user_id,
        "assigned_reviewer_id": case.assigned_reviewer_id,
        "title": case.title,
        "description": case.description,
        "evidence_references": case.evidence_references,
        "resolution": case.resolution,
        "resolution_reason": case.resolution_reason,
        "previous_decision_ref": case.previous_decision_ref,
        "new_decision_ref": case.new_decision_ref,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "updated_at": case.updated_at.isoformat() if case.updated_at else None,
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
        "comments": [
            {
                "id": c.id,
                "author_user_id": c.author_user_id,
                "author_role": c.author_role,
                "comment": c.comment,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in comments
        ],
    }


def create_review_case(
    db: Session,
    *,
    institution_id: str,
    actor_user: User,
    trigger_type: str,
    priority: str,
    entity_type: str,
    entity_id: str,
    title: str,
    description: str,
    related_decision_id: Optional[str] = None,
    student_id: Optional[str] = None,
    evidence_references: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    prev_ref = None
    if related_decision_id:
        dec = (
            db.query(GovernanceDecisionExplanation)
            .filter(
                GovernanceDecisionExplanation.id == related_decision_id,
                GovernanceDecisionExplanation.institution_id == institution_id,
            )
            .first()
        )
        if dec is None:
            raise HTTPException(status_code=404, detail="Related decision explanation not found.")
        if actor_user.role == "student" and dec.student_id != actor_user.id:
            raise HTTPException(status_code=403, detail="Students may only appeal their own decisions.")
        prev_ref = f"{dec.decision_type}:{dec.decision_status} ({dec.applied_version})"
        if not student_id:
            student_id = dec.student_id

    case = GovernanceReviewCase(
        institution_id=institution_id,
        trigger_type=trigger_type,
        priority=priority,
        status="OPEN",
        related_decision_id=related_decision_id,
        entity_type=entity_type,
        entity_id=entity_id,
        student_id=student_id or (actor_user.id if actor_user.role == "student" else None),
        submitted_by_user_id=actor_user.id,
        title=title.strip(),
        description=description.strip(),
        evidence_references=evidence_references or [],
        previous_decision_ref=prev_ref,
    )
    db.add(case)
    db.commit()
    db.refresh(case)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_user.id,
        actor_role=actor_user.role,
        action="SUBMITTED_GOVERNANCE_APPEAL" if trigger_type == "STUDENT_APPEAL" else "OPENED_GOVERNANCE_REVIEW_CASE",
        entity_type="governance_review_case",
        entity_id=case.id,
        source_module="GOVERNANCE_REVIEWS",
        after_state={"trigger_type": trigger_type, "status": "OPEN", "related_decision_id": related_decision_id},
        related_decision_id=related_decision_id,
    )
    return serialize_review_case(db, case)


def assign_review_case(
    db: Session,
    *,
    institution_id: str,
    review_id: str,
    actor_admin: User,
    assigned_reviewer_id: str,
) -> dict[str, Any]:
    case = (
        db.query(GovernanceReviewCase)
        .filter(
            GovernanceReviewCase.id == review_id,
            GovernanceReviewCase.institution_id == institution_id,
        )
        .first()
    )
    if case is None:
        raise HTTPException(status_code=404, detail="Review case not found.")

    reviewer = (
        db.query(User)
        .filter(
            User.id == assigned_reviewer_id,
            User.institution_id == institution_id,
            User.role == "tnp_admin",
        )
        .first()
    )
    if reviewer is None:
        raise HTTPException(status_code=404, detail="Assigned reviewer must be an active T&P Admin in this tenant.")

    prev_status = case.status
    case.assigned_reviewer_id = reviewer.id
    if case.status == "OPEN":
        case.status = "ASSIGNED"
    db.commit()
    db.refresh(case)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="ASSIGNED_GOVERNANCE_REVIEW",
        entity_type="governance_review_case",
        entity_id=case.id,
        source_module="GOVERNANCE_REVIEWS",
        before_state={"status": prev_status},
        after_state={"status": case.status, "assigned_reviewer_id": reviewer.id},
        related_decision_id=case.related_decision_id,
    )
    return serialize_review_case(db, case)


def add_review_comment(
    db: Session,
    *,
    institution_id: str,
    review_id: str,
    actor_user: User,
    comment: str,
) -> dict[str, Any]:
    case = (
        db.query(GovernanceReviewCase)
        .filter(
            GovernanceReviewCase.id == review_id,
            GovernanceReviewCase.institution_id == institution_id,
        )
        .first()
    )
    if case is None:
        raise HTTPException(status_code=404, detail="Review case not found.")
    if actor_user.role == "student" and case.student_id != actor_user.id:
        raise HTTPException(status_code=403, detail="Students may only comment on their own appeal.")

    cm = GovernanceReviewComment(
        review_case_id=case.id,
        author_user_id=actor_user.id,
        author_role=actor_user.role,
        comment=comment.strip(),
    )
    db.add(cm)
    db.commit()
    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_user.id,
        actor_role=actor_user.role,
        action="COMMENTED_ON_GOVERNANCE_REVIEW",
        entity_type="governance_review_case",
        entity_id=case.id,
        source_module="GOVERNANCE_REVIEWS",
        after_state={"comment_id": cm.id},
    )
    return serialize_review_case(db, case)


def resolve_review_case(
    db: Session,
    *,
    institution_id: str,
    review_id: str,
    actor_admin: User,
    status: str,
    resolution: str,
    resolution_reason: str,
    new_decision_ref: Optional[str] = None,
) -> dict[str, Any]:
    case = (
        db.query(GovernanceReviewCase)
        .filter(
            GovernanceReviewCase.id == review_id,
            GovernanceReviewCase.institution_id == institution_id,
        )
        .first()
    )
    if case is None:
        raise HTTPException(status_code=404, detail="Review case not found.")

    prev_status = case.status
    case.status = status
    case.resolution = resolution.strip()
    case.resolution_reason = resolution_reason.strip()
    case.new_decision_ref = new_decision_ref
    if status in {"APPROVED", "REJECTED", "RESOLVED", "CLOSED"}:
        case.resolved_at = datetime.now(timezone.utc)

    # Preserve original decision & mark linked explanation review status non-destructively
    if case.related_decision_id:
        dec = (
            db.query(GovernanceDecisionExplanation)
            .filter(GovernanceDecisionExplanation.id == case.related_decision_id)
            .first()
        )
        if dec:
            dec.human_review_status = f"REVIEW_{status}"

    db.commit()
    db.refresh(case)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="RESOLVED_GOVERNANCE_REVIEW",
        entity_type="governance_review_case",
        entity_id=case.id,
        source_module="GOVERNANCE_REVIEWS",
        before_state={"status": prev_status, "previous_decision_ref": case.previous_decision_ref},
        after_state={"status": status, "resolution": resolution, "new_decision_ref": new_decision_ref},
        reason=resolution_reason,
        related_decision_id=case.related_decision_id,
    )
    return serialize_review_case(db, case)


def update_governance_policy(
    db: Session,
    *,
    institution_id: str,
    actor_admin: User,
    fairness_min_sample_size: int,
    four_fifths_threshold: float,
    audit_retention_days: int,
    recruiter_explanation_redaction: bool,
    notes: Optional[str] = None,
) -> dict[str, Any]:
    prev = get_or_create_active_policy(db, institution_id)
    prev.is_active = False
    new_pol = GovernancePolicyVersion(
        institution_id=institution_id,
        version_number=prev.version_number + 1,
        fairness_min_sample_size=fairness_min_sample_size,
        four_fifths_threshold=four_fifths_threshold,
        audit_retention_days=audit_retention_days,
        recruiter_explanation_redaction=recruiter_explanation_redaction,
        sensitive_demographic_collection_enabled=False,
        notes=notes,
        is_active=True,
        updated_by_user_id=actor_admin.id,
    )
    db.add(new_pol)
    db.commit()
    db.refresh(new_pol)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="UPDATED_GOVERNANCE_POLICY",
        entity_type="governance_policy_version",
        entity_id=new_pol.id,
        source_module="GOVERNANCE_POLICY",
        before_state={"version": prev.version_number, "min_sample": prev.fairness_min_sample_size, "threshold": prev.four_fifths_threshold},
        after_state={"version": new_pol.version_number, "min_sample": fairness_min_sample_size, "threshold": four_fifths_threshold},
        reason=notes,
        policy_or_model_version=f"policy-v{new_pol.version_number}",
    )
    return serialize_policy(new_pol)


def serialize_policy(pol: GovernancePolicyVersion) -> dict[str, Any]:
    return {
        "id": pol.id,
        "version_number": pol.version_number,
        "fairness_min_sample_size": pol.fairness_min_sample_size,
        "four_fifths_threshold": pol.four_fifths_threshold,
        "audit_retention_days": pol.audit_retention_days,
        "recruiter_explanation_redaction": pol.recruiter_explanation_redaction,
        "sensitive_demographic_collection_enabled": pol.sensitive_demographic_collection_enabled,
        "notes": pol.notes,
        "is_active": pol.is_active,
        "created_at": pol.created_at.isoformat() if pol.created_at else None,
    }
