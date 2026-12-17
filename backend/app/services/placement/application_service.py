"""Student Applications, Shortlisting, Conflict-Checked Scheduling, Offers, and Placement Analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.drive_management_models import (
    ApplicationDocument,
    ApplicationStatusHistory,
    CandidateStageHistory,
    CompanyRecruiterMembership,
    InterviewParticipant,
    InterviewSchedule,
    OfferStatusHistory,
    PlacementAuditLog,
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, EligibilityOverride, PlacementDrive
from app.models.entities import User
from app.models.skill_models import StudentAcademicDetail
from app.services.assessment.generator import generate_assessment_attempt
from app.services.eligibility.evaluator import evaluate_student_for_drive, serialize_evaluation_report
from app.services.placement.company_service import assert_recruiter_company_access
from app.services.placement.drive_service import APPLY_OPEN_DRIVE_STATUSES
from app.services.placement.notifications import dispatch_notification
from app.services.skills.project_analyzer import sanitize_optional_url


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _get_effective_eligibility_status(db: Session, student: User, drive: PlacementDrive) -> tuple[EligibilityEvaluation, str]:
    ev = (
        db.query(EligibilityEvaluation)
        .filter(
            EligibilityEvaluation.drive_id == drive.id,
            EligibilityEvaluation.student_id == student.id,
            EligibilityEvaluation.is_latest.is_(True),
            EligibilityEvaluation.rule_set_version == drive.active_version,
        )
        .first()
    )
    if ev is None:
        ev = evaluate_student_for_drive(db, student, drive, actor=student)

    ov = (
        db.query(EligibilityOverride)
        .filter(EligibilityOverride.evaluation_id == ev.id, EligibilityOverride.is_active.is_(True))
        .order_by(EligibilityOverride.created_at.desc())
        .first()
    )
    eff = ov.new_status if ov else ev.status
    return ev, eff


def _notify_company_recruiters(
    db: Session,
    *,
    institution_id: str,
    company_id: str | None,
    event_type: str,
    title: str,
    message: str,
    entity_type: str,
    entity_id: str,
    dedup_prefix: str,
) -> None:
    if not company_id:
        return
    members = (
        db.query(CompanyRecruiterMembership)
        .filter(
            CompanyRecruiterMembership.company_id == company_id,
            CompanyRecruiterMembership.institution_id == institution_id,
            CompanyRecruiterMembership.is_active.is_(True),
        )
        .all()
    )
    for m in members:
        dispatch_notification(
            db,
            institution_id=institution_id,
            recipient_user_id=m.user_id,
            event_type=event_type,
            title=title,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            dedup_key=f"{dedup_prefix}:{m.user_id}",
        )


def apply_to_drive(
    db: Session,
    student: User,
    drive: PlacementDrive,
    *,
    cover_note: str | None = None,
    document_name: str | None = None,
    document_url: str | None = None,
) -> StudentApplication:
    if drive.drive_status not in APPLY_OPEN_DRIVE_STATUSES:
        raise ValueError(f"Drive is currently '{drive.drive_status}' and not accepting applications.")

    now = _utcnow()
    open_dt = _as_utc(drive.application_open_at)
    dead_dt = _as_utc(drive.application_deadline)
    if open_dt and now < open_dt:
        raise ValueError("Applications have not opened yet for this placement drive.")
    if dead_dt and now > dead_dt:
        raise ValueError("Application deadline has passed.")

    existing = (
        db.query(StudentApplication)
        .filter(StudentApplication.drive_id == drive.id, StudentApplication.student_id == student.id)
        .first()
    )
    if existing and existing.status != "WITHDRAWN":
        raise ValueError("You have already applied to this placement drive.")

    # Authoritative Placement Eligibility Agent check (never bypasses failed mandatory rules)
    ev, eff_status = _get_effective_eligibility_status(db, student, drive)
    if eff_status == "NOT_ELIGIBLE":
        raise ValueError("Cannot apply: mandatory eligibility rules failed according to the Placement Eligibility Agent.")
    if eff_status == "APPLICATION_CLOSED":
        raise ValueError("Cannot apply: placement drive applications are closed.")
    if eff_status == "PENDING_REVIEW":
        raise ValueError("Cannot apply while eligibility verification is PENDING_REVIEW.")
    if eff_status == "INSUFFICIENT_DATA" and not drive.policy_allow_insufficient_data_apply:
        raise ValueError(
            "Cannot apply with INSUFFICIENT_DATA. Update missing academic/skill records or complete verification first."
        )

    clean_doc_url = sanitize_optional_url(document_url) if document_url else None

    if existing and existing.status == "WITHDRAWN":
        app_row = existing
        app_row.status = "APPLIED"
        app_row.withdrawn_at = None
        app_row.eligibility_evaluation_id = ev.id
        app_row.cover_note = cover_note.strip() if cover_note else app_row.cover_note
        app_row.applied_at = now
    else:
        app_row = StudentApplication(
            institution_id=student.institution_id,
            drive_id=drive.id,
            student_id=student.id,
            eligibility_evaluation_id=ev.id,
            status="APPLIED",
            current_stage="Application Review",
            cover_note=cover_note.strip() if cover_note else None,
            applied_at=now,
        )
        db.add(app_row)
    db.flush()

    if document_name and document_name.strip():
        db.add(
            ApplicationDocument(
                application_id=app_row.id,
                student_id=student.id,
                document_name=document_name.strip()[:200],
                document_url=clean_doc_url,
            )
        )

    db.add(
        ApplicationStatusHistory(
            application_id=app_row.id,
            previous_status="NOT_APPLIED",
            new_status="APPLIED",
            actor_user_id=student.id,
            actor_role=student.role,
            reason=f"Applied cleanly (Eligibility status: {eff_status})",
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=student.institution_id,
            entity_type="StudentApplication",
            entity_id=app_row.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="APPLICATION_SUBMITTED",
            details={"drive_id": drive.id, "eligibility_status": eff_status},
        )
    )
    dispatch_notification(
        db,
        institution_id=student.institution_id,
        recipient_user_id=student.id,
        event_type="APPLICATION_CONFIRMED",
        title=f"Application Confirmed: {drive.company_name}",
        message=f"Your application for '{drive.role_title}' has been submitted cleanly.",
        entity_type="StudentApplication",
        entity_id=app_row.id,
        dedup_key=f"APP_CONF:{app_row.id}:{int(now.timestamp())}",
    )
    _notify_company_recruiters(
        db,
        institution_id=student.institution_id,
        company_id=drive.company_id,
        event_type="NEW_APPLICATION",
        title=f"New Application: {drive.role_title}",
        message=f"{student.full_name} applied to {drive.company_name} — {drive.role_title} (Eligibility: {eff_status}).",
        entity_type="StudentApplication",
        entity_id=app_row.id,
        dedup_prefix=f"NEW_APP:{app_row.id}:{int(now.timestamp())}",
    )
    db.commit()
    db.refresh(app_row)
    return app_row


def withdraw_application(db: Session, student: User, app_row: StudentApplication, reason: str | None = None) -> StudentApplication:
    if app_row.status in {"OFFER_ACCEPTED", "REJECTED", "WITHDRAWN"}:
        raise ValueError(f"Cannot withdraw application in status '{app_row.status}'.")
    prev = app_row.status
    app_row.status = "WITHDRAWN"
    app_row.withdrawn_at = _utcnow()
    db.add(
        ApplicationStatusHistory(
            application_id=app_row.id,
            previous_status=prev,
            new_status="WITHDRAWN",
            actor_user_id=student.id,
            actor_role=student.role,
            reason=reason or "Withdrawn by student",
        )
    )
    db.commit()
    db.refresh(app_row)
    return app_row


def update_application_selection_stage(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    app_row: StudentApplication,
    *,
    new_status: str,
    stage_name: str | None = None,
    feedback: str | None = None,
    rejection_reason: str | None = None,
) -> StudentApplication:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_shortlist")

    target = new_status.strip().upper()
    allowed_targets = {
        "UNDER_REVIEW",
        "SHORTLISTED",
        "ASSESSMENT_PENDING",
        "INTERVIEW_SCHEDULED",
        "INTERVIEW_COMPLETED",
        "SELECTED",
        "REJECTED",
    }
    if target not in allowed_targets:
        raise ValueError(f"Unsupported stage transition status '{target}'.")
    if app_row.status == "WITHDRAWN":
        raise ValueError("Cannot update a withdrawn application.")
    if target == "REJECTED" and not (rejection_reason and rejection_reason.strip()):
        raise ValueError("rejection_reason is required when rejecting an application.")

    prev = app_row.status
    app_row.status = target
    if stage_name:
        app_row.current_stage = stage_name.strip()
    if feedback is not None:
        app_row.recruiter_feedback = feedback.strip() or None
    if rejection_reason is not None:
        app_row.rejection_reason = rejection_reason.strip() or None

    db.add(
        ApplicationStatusHistory(
            application_id=app_row.id,
            previous_status=prev,
            new_status=target,
            actor_user_id=actor.id,
            actor_role=actor.role,
            reason=rejection_reason or feedback or f"Moved to {target}",
        )
    )
    if stage_name:
        db.add(
            CandidateStageHistory(
                application_id=app_row.id,
                stage_name=stage_name.strip(),
                outcome="FAILED" if target == "REJECTED" else ("PASSED" if target in {"SHORTLISTED", "SELECTED"} else "IN_PROGRESS"),
                notes=feedback or rejection_reason,
                actor_user_id=actor.id,
            )
        )
    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="StudentApplication",
            entity_id=app_row.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=f"APPLICATION_{target}",
            details={"previous": prev, "new": target, "stage": app_row.current_stage},
        )
    )

    event_map = {
        "SHORTLISTED": ("SHORTLISTED", f"Shortlisted: {drive.company_name}", f"You have been shortlisted for {drive.role_title}."),
        "SELECTED": ("SELECTION_RESULT", f"Selected: {drive.company_name}", f"Congratulations! You were selected in {drive.role_title}. Await official offer release."),
        "REJECTED": ("SELECTION_RESULT", f"Application Update: {drive.company_name}", f"Your application for {drive.role_title} was not progressed: {app_row.rejection_reason}"),
    }
    if target in event_map:
        ev_t, n_title, n_msg = event_map[target]
        dispatch_notification(
            db,
            institution_id=drive.institution_id,
            recipient_user_id=app_row.student_id,
            event_type=ev_t,
            title=n_title,
            message=n_msg,
            entity_type="StudentApplication",
            entity_id=app_row.id,
            dedup_key=f"{target}:{app_row.id}:{int(_utcnow().timestamp())}",
        )

    db.commit()
    db.refresh(app_row)
    return app_row


def schedule_interview(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    app_row: StudentApplication,
    *,
    round_name: str,
    interview_type: str,
    start_datetime: datetime,
    end_datetime: datetime,
    timezone_name: str = "Asia/Kolkata",
    interviewer_name: str | None = None,
    interviewer_email: str | None = None,
    location_or_link: str | None = None,
    instructions: str | None = None,
    link_assessment_type: str | None = None,
) -> InterviewSchedule:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_schedule_interviews")

    if app_row.status in {"REJECTED", "WITHDRAWN"}:
        raise ValueError(f"Cannot schedule interview for application in status '{app_row.status}'.")

    s_dt = _as_utc(start_datetime)
    e_dt = _as_utc(end_datetime)
    if not s_dt or not e_dt or s_dt >= e_dt:
        raise ValueError("start_datetime must be earlier than end_datetime.")

    # Conflict check against active schedules for the same student OR same interviewer email
    active_schedules = (
        db.query(InterviewSchedule)
        .filter(
            InterviewSchedule.institution_id == drive.institution_id,
            InterviewSchedule.schedule_status.in_(["SCHEDULED", "RESCHEDULED"]),
        )
        .all()
    )
    for ex in active_schedules:
        ex_s = _as_utc(ex.start_datetime)
        ex_e = _as_utc(ex.end_datetime)
        if not ex_s or not ex_e:
            continue
        overlaps = (s_dt < ex_e) and (e_dt > ex_s)
        if not overlaps:
            continue
        if ex.student_id == app_row.student_id:
            raise ValueError(
                f"Scheduling conflict: student already has '{ex.round_name}' scheduled overlapping {s_dt.isoformat()}."
            )
        if interviewer_email and ex.interviewer_email and interviewer_email.strip().lower() == ex.interviewer_email.strip().lower():
            raise ValueError(
                f"Scheduling conflict: interviewer {interviewer_email} already assigned overlapping {s_dt.isoformat()}."
            )

    assessment_attempt_id: str | None = None
    if link_assessment_type and link_assessment_type.upper() in {"APTITUDE", "CODING", "TECHNICAL_INTERVIEW"}:
        student_user = db.query(User).filter(User.id == app_row.student_id).first()
        if student_user:
            try:
                att = generate_assessment_attempt(
                    db=db,
                    student=student_user,
                    assessment_type=link_assessment_type.upper(),
                    target_role=drive.role_title,
                    target_skills=list(drive.required_skills or []),
                )
                assessment_attempt_id = att.id
            except ValueError:
                pass

    sched = InterviewSchedule(
        institution_id=drive.institution_id,
        drive_id=drive.id,
        application_id=app_row.id,
        student_id=app_row.student_id,
        round_name=round_name.strip(),
        interview_type=interview_type.strip().upper(),
        start_datetime=s_dt,
        end_datetime=e_dt,
        timezone_name=timezone_name,
        interviewer_name=interviewer_name.strip() if interviewer_name else None,
        interviewer_email=interviewer_email.strip().lower() if interviewer_email else None,
        location_or_link=location_or_link.strip() if location_or_link else None,
        instructions=instructions.strip() if instructions else None,
        schedule_status="SCHEDULED",
        assessment_attempt_id=assessment_attempt_id,
        created_by_user_id=actor.id,
    )
    db.add(sched)
    db.flush()

    student_user = db.query(User).filter(User.id == app_row.student_id).first()
    db.add(
        InterviewParticipant(
            schedule_id=sched.id,
            user_id=app_row.student_id,
            participant_name=student_user.full_name if student_user else "Candidate",
            participant_role="CANDIDATE",
        )
    )
    if interviewer_name:
        db.add(
            InterviewParticipant(
                schedule_id=sched.id,
                participant_name=interviewer_name.strip(),
                participant_role="INTERVIEWER",
            )
        )

    prev = app_row.status
    app_row.status = "INTERVIEW_SCHEDULED"
    app_row.current_stage = round_name.strip()
    db.add(
        ApplicationStatusHistory(
            application_id=app_row.id,
            previous_status=prev,
            new_status="INTERVIEW_SCHEDULED",
            actor_user_id=actor.id,
            actor_role=actor.role,
            reason=f"Scheduled {round_name} ({interview_type})",
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="InterviewSchedule",
            entity_id=sched.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="INTERVIEW_SCHEDULED",
            details={"application_id": app_row.id, "round": round_name, "start": s_dt.isoformat()},
        )
    )
    dispatch_notification(
        db,
        institution_id=drive.institution_id,
        recipient_user_id=app_row.student_id,
        event_type="INTERVIEW_SCHEDULED",
        title=f"Interview Scheduled: {drive.company_name} ({round_name})",
        message=f"Round '{round_name}' scheduled on {s_dt.strftime('%Y-%m-%d %H:%M UTC')}. Location/Link: {location_or_link or 'TBD'}",
        entity_type="InterviewSchedule",
        entity_id=sched.id,
        dedup_key=f"IV_SCHED:{sched.id}",
    )
    db.commit()
    db.refresh(sched)
    return sched


def update_interview_schedule(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    sched: InterviewSchedule,
    *,
    schedule_status: str | None = None,
    start_datetime: datetime | None = None,
    end_datetime: datetime | None = None,
    location_or_link: str | None = None,
) -> InterviewSchedule:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_schedule_interviews")
    if start_datetime and end_datetime:
        s_dt = _as_utc(start_datetime)
        e_dt = _as_utc(end_datetime)
        if not s_dt or not e_dt or s_dt >= e_dt:
            raise ValueError("start_datetime must be earlier than end_datetime.")
        sched.start_datetime = s_dt
        sched.end_datetime = e_dt
        sched.schedule_status = "RESCHEDULED"
    if location_or_link is not None:
        sched.location_or_link = location_or_link.strip() or None
    if schedule_status:
        sched.schedule_status = schedule_status.strip().upper()
        if sched.schedule_status == "COMPLETED":
            app_row = db.query(StudentApplication).filter(StudentApplication.id == sched.application_id).first()
            if app_row and app_row.status == "INTERVIEW_SCHEDULED":
                app_row.status = "INTERVIEW_COMPLETED"

    dispatch_notification(
        db,
        institution_id=drive.institution_id,
        recipient_user_id=sched.student_id,
        event_type="SCHEDULE_CHANGED",
        title=f"Interview Update: {sched.round_name}",
        message=f"Schedule status is now {sched.schedule_status}. Start: {sched.start_datetime.strftime('%Y-%m-%d %H:%M UTC')}",
        entity_type="InterviewSchedule",
        entity_id=sched.id,
        dedup_key=f"IV_UPD:{sched.id}:{int(_utcnow().timestamp())}",
    )
    db.commit()
    db.refresh(sched)
    return sched


def create_or_release_offer(
    db: Session,
    actor: User,
    drive: PlacementDrive,
    app_row: StudentApplication,
    *,
    compensation_details: str | None = None,
    expiration_date: datetime | None = None,
    supporting_document_url: str | None = None,
    release_immediately: bool = False,
) -> PlacementOffer:
    assert_recruiter_company_access(db, actor, drive.company_id, required_perm="can_release_offers")
    if app_row.status in {"REJECTED", "WITHDRAWN"}:
        raise ValueError(f"Cannot issue offer for application in status '{app_row.status}'.")

    clean_doc = sanitize_optional_url(supporting_document_url) if supporting_document_url else None
    offer = db.query(PlacementOffer).filter(PlacementOffer.application_id == app_row.id).first()
    now = _utcnow()
    target_status = "RELEASED" if release_immediately else "DRAFT"

    if offer is None:
        offer = PlacementOffer(
            institution_id=drive.institution_id,
            application_id=app_row.id,
            drive_id=drive.id,
            student_id=app_row.student_id,
            company_name=drive.company_name,
            role_title=drive.role_title,
            compensation_details=compensation_details.strip() if compensation_details else drive.compensation_range,
            offer_status=target_status,
            offer_date=now if release_immediately else None,
            expiration_date=_as_utc(expiration_date),
            supporting_document_url=clean_doc,
            created_by_user_id=actor.id,
        )
        db.add(offer)
        db.flush()
    else:
        prev_off = offer.offer_status
        if compensation_details is not None:
            offer.compensation_details = compensation_details.strip() or None
        if expiration_date is not None:
            offer.expiration_date = _as_utc(expiration_date)
        if clean_doc is not None:
            offer.supporting_document_url = clean_doc
        if release_immediately:
            offer.offer_status = "RELEASED"
            offer.offer_date = now
        db.add(
            OfferStatusHistory(
                offer_id=offer.id,
                previous_status=prev_off,
                new_status=offer.offer_status,
                actor_user_id=actor.id,
            )
        )

    if release_immediately:
        prev_app = app_row.status
        app_row.status = "OFFER_RELEASED"
        app_row.current_stage = "Offer Released"
        db.add(
            ApplicationStatusHistory(
                application_id=app_row.id,
                previous_status=prev_app,
                new_status="OFFER_RELEASED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                reason="Official placement offer released",
            )
        )
        dispatch_notification(
            db,
            institution_id=drive.institution_id,
            recipient_user_id=app_row.student_id,
            event_type="OFFER_RELEASED",
            title=f"Offer Released: {drive.company_name} — {drive.role_title}",
            message=f"An official placement offer ({offer.compensation_details or 'See offer details'}) has been released to you.",
            entity_type="PlacementOffer",
            entity_id=offer.id,
            dedup_key=f"OFFER_REL:{offer.id}",
        )

    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="PlacementOffer",
            entity_id=offer.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=f"OFFER_{offer.offer_status}",
            details={"application_id": app_row.id, "compensation": offer.compensation_details},
        )
    )
    db.commit()
    db.refresh(offer)
    return offer


def respond_to_offer(
    db: Session,
    student: User,
    offer: PlacementOffer,
    *,
    decision: str,  # ACCEPT | REJECT
    note: str | None = None,
) -> PlacementOffer:
    if offer.offer_status != "RELEASED":
        raise ValueError(f"Only RELEASED offers can be accepted or rejected (current: {offer.offer_status}).")

    now = _utcnow()
    exp_dt = _as_utc(offer.expiration_date)
    if exp_dt and now > exp_dt:
        offer.offer_status = "EXPIRED"
        db.commit()
        raise ValueError("Offer has expired.")

    dec = decision.strip().upper()
    if dec not in {"ACCEPT", "REJECT"}:
        raise ValueError("decision must be ACCEPT or REJECT.")

    new_offer_status = "ACCEPTED" if dec == "ACCEPT" else "REJECTED"
    new_app_status = "OFFER_ACCEPTED" if dec == "ACCEPT" else "OFFER_REJECTED"

    prev_off = offer.offer_status
    offer.offer_status = new_offer_status
    offer.decision_at = now
    offer.student_decision_note = note.strip() if note else None

    app_row = db.query(StudentApplication).filter(StudentApplication.id == offer.application_id).first()
    if app_row:
        prev_app = app_row.status
        app_row.status = new_app_status
        app_row.current_stage = "Placed (Offer Accepted)" if dec == "ACCEPT" else "Offer Declined"
        db.add(
            ApplicationStatusHistory(
                application_id=app_row.id,
                previous_status=prev_app,
                new_status=new_app_status,
                actor_user_id=student.id,
                actor_role=student.role,
                reason=note or f"Student decided: {new_offer_status}",
            )
        )

    db.add(
        OfferStatusHistory(
            offer_id=offer.id,
            previous_status=prev_off,
            new_status=new_offer_status,
            actor_user_id=student.id,
            notes=note,
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=offer.institution_id,
            entity_type="PlacementOffer",
            entity_id=offer.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action=f"OFFER_{new_offer_status}",
            details={"company": offer.company_name, "role": offer.role_title},
        )
    )
    drive_obj = db.query(PlacementDrive).filter(PlacementDrive.id == offer.drive_id).first()
    if drive_obj:
        _notify_company_recruiters(
            db,
            institution_id=offer.institution_id,
            company_id=drive_obj.company_id,
            event_type="OFFER_RESPONSE",
            title=f"Offer {new_offer_status}: {offer.role_title}",
            message=f"{student.full_name} {new_offer_status.lower()} your placement offer for {offer.role_title}.",
            entity_type="PlacementOffer",
            entity_id=offer.id,
            dedup_prefix=f"OFFER_RESP:{offer.id}:{new_offer_status}",
        )
    db.commit()
    db.refresh(offer)
    return offer


def compute_placement_statistics(
    db: Session,
    institution_id: str,
    *,
    company_id: str | None = None,
    drive_id: str | None = None,
    graduation_year: int | None = None,
    branch: str | None = None,
    application_status: str | None = None,
    offer_status: str | None = None,
) -> dict[str, Any]:
    """Compute real cohort placement funnel & outcome metrics strictly from persisted records."""
    drive_q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id)
    if company_id:
        drive_q = drive_q.filter(PlacementDrive.company_id == company_id)
    if drive_id:
        drive_q = drive_q.filter(PlacementDrive.id == drive_id)
    drives = drive_q.all()
    drive_ids = [d.id for d in drives]

    app_q = (
        db.query(StudentApplication, User, StudentAcademicDetail)
        .join(User, User.id == StudentApplication.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(StudentApplication.institution_id == institution_id)
    )
    if drive_ids:
        app_q = app_q.filter(StudentApplication.drive_id.in_(drive_ids))
    elif company_id or drive_id:
        app_q = app_q.filter(StudentApplication.id == "__none__")

    if graduation_year is not None:
        app_q = app_q.filter(
            (StudentAcademicDetail.graduation_year == graduation_year)
            | (User.graduation_year == graduation_year)
        )
    if branch:
        app_q = app_q.filter(
            (StudentAcademicDetail.department.ilike(f"%{branch}%"))
            | (User.department.ilike(f"%{branch}%"))
        )
    if application_status:
        app_q = app_q.filter(StudentApplication.status == application_status.upper())

    app_rows = app_q.all()
    status_counts: dict[str, int] = {}
    for app, _, _ in app_rows:
        status_counts[app.status] = status_counts.get(app.status, 0) + 1

    off_q = db.query(PlacementOffer).filter(PlacementOffer.institution_id == institution_id)
    if drive_ids:
        off_q = off_q.filter(PlacementOffer.drive_id.in_(drive_ids))
    elif company_id or drive_id:
        off_q = off_q.filter(PlacementOffer.id == "__none__")
    if offer_status:
        off_q = off_q.filter(PlacementOffer.offer_status == offer_status.upper())
    offers = off_q.all()

    offer_counts: dict[str, int] = {}
    placed_students: set[str] = set()
    for off in offers:
        offer_counts[off.offer_status] = offer_counts.get(off.offer_status, 0) + 1
        if off.offer_status == "ACCEPTED":
            placed_students.add(off.student_id)

    sched_q = db.query(InterviewSchedule).filter(InterviewSchedule.institution_id == institution_id)
    if drive_ids:
        sched_q = sched_q.filter(InterviewSchedule.drive_id.in_(drive_ids))
    elif company_id or drive_id:
        sched_q = sched_q.filter(InterviewSchedule.id == "__none__")
    schedules_count = sched_q.count()

    return {
        "drives_count": len(drives),
        "total_applications": len(app_rows),
        "shortlisted_count": sum(
            status_counts.get(k, 0)
            for k in ("SHORTLISTED", "INTERVIEW_SCHEDULED", "INTERVIEW_COMPLETED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED")
        ),
        "scheduled_interviews_count": schedules_count,
        "offers_released_count": sum(offer_counts.get(k, 0) for k in ("RELEASED", "ACCEPTED", "REJECTED", "EXPIRED")),
        "offers_accepted_count": offer_counts.get("ACCEPTED", 0),
        "unique_placed_students": len(placed_students),
        "application_status_breakdown": status_counts,
        "offer_status_breakdown": offer_counts,
    }
