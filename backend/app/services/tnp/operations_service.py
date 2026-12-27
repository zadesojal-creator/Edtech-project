"""T&P Operations: Bulk Announcements, Mock Drives, Placement Calendar & Institutional Reports."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from io import BytesIO, StringIO
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    InterviewSchedule,
    NotificationDeliveryLog,
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import Institution, User
from app.models.skill_models import StudentAcademicDetail, StudentProfile
from app.models.tnp_models import (
    MockDriveCampaign,
    MockDriveParticipant,
    TnpAnnouncement,
    TnpAnnouncementRecipient,
    TnpReportExport,
)
from app.services.assessment.generator import generate_assessment_attempt
from app.services.gap.analytics import compute_industry_and_cohort_analytics
from app.services.placement.notifications import dispatch_notification
from app.services.tnp.dashboard_service import (
    compute_placement_outcomes,
    compute_tnp_dashboard,
    get_or_create_tnp_profile,
    log_tnp_activity,
)

VALID_TARGET_TYPES = {
    "ALL_STUDENTS",
    "BATCH",
    "BRANCH",
    "DRIVE_ELIGIBLE",
    "INCOMPLETE_PROFILE",
    "PENDING_ASSESSMENT",
    "INTERVIEW_SELECTED",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def preview_announcement_recipients(
    db: Session,
    institution_id: str,
    target_type: str,
    target_criteria: dict[str, Any] | None = None,
) -> list[User]:
    t_type = target_type.strip().upper()
    if t_type not in VALID_TARGET_TYPES:
        raise ValueError(f"Unsupported target_type '{target_type}'.")
    criteria = target_criteria or {}

    students = (
        db.query(User)
        .filter(User.institution_id == institution_id, User.role == "student", User.is_active.is_(True))
        .order_by(User.full_name.asc())
        .all()
    )
    if not students:
        return []
    sids = [s.id for s in students]
    acad_map = {a.student_id: a for a in db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id.in_(sids)).all()}

    if t_type == "ALL_STUDENTS":
        return students

    if t_type == "BATCH":
        batch = int(criteria["graduation_year"]) if criteria.get("graduation_year") else None
        if batch is None:
            raise ValueError("graduation_year is required for BATCH targeting.")
        return [
            s for s in students
            if ((acad_map[s.id].graduation_year if s.id in acad_map and acad_map[s.id].graduation_year else s.graduation_year) == batch)
        ]

    if t_type == "BRANCH":
        branch = str(criteria.get("branch") or "").strip().lower()
        if not branch:
            raise ValueError("branch is required for BRANCH targeting.")
        return [
            s for s in students
            if branch in str((acad_map[s.id].department if s.id in acad_map and acad_map[s.id].department else s.department) or "").lower()
        ]

    if t_type == "DRIVE_ELIGIBLE":
        drive_id = str(criteria.get("drive_id") or "").strip()
        if not drive_id:
            raise ValueError("drive_id is required for DRIVE_ELIGIBLE targeting.")
        eligible_ids = {
            ev.student_id
            for ev in db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id == drive_id,
                EligibilityEvaluation.is_latest.is_(True),
                EligibilityEvaluation.status.in_(["ELIGIBLE", "CONDITIONALLY_ELIGIBLE"]),
            )
            .all()
        }
        return [s for s in students if s.id in eligible_ids]

    if t_type == "INCOMPLETE_PROFILE":
        prof_map = {p.student_id: p for p in db.query(StudentProfile).filter(StudentProfile.student_id.in_(sids)).all()}
        return [s for s in students if s.id not in prof_map or float(prof_map[s.id].completeness_percentage or 0.0) < 70.0]

    if t_type == "PENDING_ASSESSMENT":
        completed_ids = {
            a.student_id
            for a in db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.student_id.in_(sids), AssessmentAttempt.status == "SUBMITTED")
            .all()
        }
        return [s for s in students if s.id not in completed_ids]

    if t_type == "INTERVIEW_SELECTED":
        drive_id = str(criteria.get("drive_id") or "").strip()
        q = db.query(StudentApplication).filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.status.in_(["SHORTLISTED", "INTERVIEW_SCHEDULED", "SELECTED"]),
        )
        if drive_id:
            q = q.filter(StudentApplication.drive_id == drive_id)
        sel_ids = {a.student_id for a in q.all()}
        return [s for s in students if s.id in sel_ids]

    return []


def send_bulk_announcement(
    db: Session,
    admin: User,
    *,
    title: str,
    message: str,
    target_type: str,
    target_criteria: dict[str, Any] | None = None,
    confirmed: bool = False,
) -> TnpAnnouncement:
    if not confirmed:
        raise ValueError("Confirmation is required before sending bulk institutional announcements.")
    prof = get_or_create_tnp_profile(db, admin)
    if not prof.can_send_announcements:
        raise PermissionError("Your T&P administrator profile lacks permission to send announcements.")

    recipients = preview_announcement_recipients(db, admin.institution_id, target_type, target_criteria)
    ann = TnpAnnouncement(
        institution_id=admin.institution_id,
        sender_user_id=admin.id,
        title=title.strip(),
        message=message.strip(),
        target_type=target_type.strip().upper(),
        target_criteria=target_criteria or {},
        recipient_count=len(recipients),
        delivered_in_app_count=0,
        email_status_summary="PENDING",
    )
    db.add(ann)
    db.flush()

    delivered = 0
    email_delivered = 0
    email_failed = 0
    email_skipped = 0
    for stu in recipients:
        notif = dispatch_notification(
            db,
            institution_id=admin.institution_id,
            recipient_user_id=stu.id,
            event_type="TNP_ANNOUNCEMENT",
            title=ann.title,
            message=ann.message,
            entity_type="TnpAnnouncement",
            entity_id=ann.id,
            dedup_key=f"TNP_ANN:{ann.id}:{stu.id}",
        )
        logs = db.query(NotificationDeliveryLog).filter(NotificationDeliveryLog.notification_id == notif.id).all()
        in_app_st = next((l.status for l in logs if l.channel == "IN_APP"), "DELIVERED")
        email_st = next((l.status for l in logs if l.channel == "EMAIL"), "SKIPPED_NO_PROVIDER")
        if in_app_st == "DELIVERED":
            delivered += 1
        if email_st == "DELIVERED":
            email_delivered += 1
        elif email_st == "FAILED":
            email_failed += 1
        else:
            email_skipped += 1
        db.add(
            TnpAnnouncementRecipient(
                announcement_id=ann.id,
                student_id=stu.id,
                notification_id=notif.id,
                in_app_status=in_app_st,
                email_status=email_st,
            )
        )
    ann.delivered_in_app_count = delivered
    if not recipients:
        ann.email_status_summary = "NO_RECIPIENTS"
    elif email_delivered == len(recipients):
        ann.email_status_summary = "DELIVERED"
    elif email_delivered > 0 and email_failed > 0:
        ann.email_status_summary = f"PARTIAL ({email_delivered} sent, {email_failed} failed)"
    elif email_delivered > 0:
        ann.email_status_summary = f"PARTIAL ({email_delivered} sent, {email_skipped} skipped)"
    elif email_failed > 0:
        ann.email_status_summary = "FAILED"
    else:
        ann.email_status_summary = "SKIPPED_NO_PROVIDER"
    log_tnp_activity(
        db,
        admin=admin,
        action="TNP_ANNOUNCEMENT_SENT",
        entity_type="TnpAnnouncement",
        entity_id=ann.id,
        new_value={"target_type": ann.target_type, "recipients": len(recipients), "delivered_in_app": delivered},
        reason="Bulk institutional announcement dispatched.",
    )
    db.commit()
    db.refresh(ann)
    return ann


def create_mock_drive_and_assign(
    db: Session,
    admin: User,
    *,
    title: str,
    target_role: str,
    company_simulation_label: str = "Mock Practice Drive",
    required_skills: list[str] | None = None,
    eligible_batches: list[int] | None = None,
    eligible_branches: list[str] | None = None,
    include_aptitude: bool = True,
    include_coding: bool = True,
    include_interview: bool = True,
    scheduled_at: datetime | None = None,
    student_ids: list[str] | None = None,
) -> tuple[MockDriveCampaign, int]:
    """Create an isolated Mock Placement Drive (never counted as official placement outcomes)."""
    camp = MockDriveCampaign(
        institution_id=admin.institution_id,
        title=title.strip(),
        target_role=target_role.strip(),
        company_simulation_label=company_simulation_label.strip(),
        required_skills=required_skills or [],
        eligible_batches=eligible_batches or [],
        eligible_branches=eligible_branches or [],
        include_aptitude=include_aptitude,
        include_coding=include_coding,
        include_interview=include_interview,
        scheduled_at=_as_utc(scheduled_at),
        status="ACTIVE",
        is_mock=True,
        created_by_user_id=admin.id,
    )
    db.add(camp)
    db.flush()

    assigned = 0
    if student_ids:
        target_students = (
            db.query(User)
            .filter(User.institution_id == admin.institution_id, User.role == "student", User.id.in_(student_ids))
            .all()
        )
    else:
        q = db.query(User).filter(User.institution_id == admin.institution_id, User.role == "student", User.is_active.is_(True))
        target_students = q.all()
        if eligible_batches:
            target_students = [s for s in target_students if s.graduation_year in eligible_batches]
        if eligible_branches:
            b_low = [b.lower() for b in eligible_branches]
            target_students = [s for s in target_students if any(b in (s.department or "").lower() for b in b_low)]

    for stu in target_students:
        apt_id = None
        cod_id = None
        int_id = None
        try:
            if include_aptitude:
                apt_id = generate_assessment_attempt(
                    db, stu, assessment_type="APTITUDE", target_role=camp.target_role, target_skills=camp.required_skills
                ).id
            if include_coding:
                cod_id = generate_assessment_attempt(
                    db, stu, assessment_type="CODING", target_role=camp.target_role, target_skills=camp.required_skills
                ).id
            if include_interview:
                int_id = generate_assessment_attempt(
                    db, stu, assessment_type="TECHNICAL_INTERVIEW", target_role=camp.target_role, target_skills=camp.required_skills
                ).id
        except ValueError:
            pass
        db.add(
            MockDriveParticipant(
                campaign_id=camp.id,
                student_id=stu.id,
                aptitude_attempt_id=apt_id,
                coding_attempt_id=cod_id,
                interview_attempt_id=int_id,
                participation_status="ASSIGNED",
            )
        )
        assigned += 1

    log_tnp_activity(
        db,
        admin=admin,
        action="MOCK_DRIVE_CREATED",
        entity_type="MockDriveCampaign",
        entity_id=camp.id,
        new_value={"title": camp.title, "assigned_count": assigned, "is_mock": True},
        reason="Mock placement campaign created (strictly excluded from official outcomes).",
    )
    db.commit()
    db.refresh(camp)
    return camp, assigned


def build_placement_calendar(
    db: Session,
    institution_id: str,
    *,
    company_id: str | None = None,
    drive_id: str | None = None,
    event_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, Any]:
    """Centralized placement calendar merging persisted deadlines, interviews, offer expiries & mock drives."""
    events: list[dict[str, Any]] = []
    s_dt = _as_utc(start_date)
    e_dt = _as_utc(end_date)

    drv_q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id)
    if company_id:
        drv_q = drv_q.filter(PlacementDrive.company_id == company_id)
    if drive_id:
        drv_q = drv_q.filter(PlacementDrive.id == drive_id)
    drives = drv_q.all()
    drive_map = {d.id: d for d in drives}
    drive_ids = list(drive_map.keys())

    for d in drives:
        if d.application_open_at:
            events.append({
                "id": f"open:{d.id}",
                "event_type": "DRIVE_OPEN",
                "title": f"Applications Open: {d.company_name} — {d.role_title}",
                "start_datetime": _as_utc(d.application_open_at).isoformat(),
                "end_datetime": _as_utc(d.application_open_at).isoformat(),
                "timezone": "UTC",
                "company_name": d.company_name,
                "drive_id": d.id,
                "is_mock": False,
                "conflict_warning": None,
            })
        if d.application_deadline:
            events.append({
                "id": f"deadline:{d.id}",
                "event_type": "APPLICATION_DEADLINE",
                "title": f"Application Deadline: {d.company_name} — {d.role_title}",
                "start_datetime": _as_utc(d.application_deadline).isoformat(),
                "end_datetime": _as_utc(d.application_deadline).isoformat(),
                "timezone": "UTC",
                "company_name": d.company_name,
                "drive_id": d.id,
                "is_mock": False,
                "conflict_warning": None,
            })

    # Interviews + student/interviewer overlap conflict detection
    scheds = (
        db.query(InterviewSchedule, User)
        .join(User, User.id == InterviewSchedule.student_id)
        .filter(
            InterviewSchedule.institution_id == institution_id,
            InterviewSchedule.schedule_status.in_(["SCHEDULED", "RESCHEDULED"]),
            InterviewSchedule.drive_id.in_(drive_ids) if (company_id or drive_id) and drive_ids else True,
        )
        .order_by(InterviewSchedule.start_datetime.asc())
        .all()
    )
    for idx, (sc, stu) in enumerate(scheds):
        drv = drive_map.get(sc.drive_id)
        sc_s = _as_utc(sc.start_datetime)
        sc_e = _as_utc(sc.end_datetime)
        conflict_msg = None
        for jdx, (other, _) in enumerate(scheds):
            if idx == jdx:
                continue
            o_s = _as_utc(other.start_datetime)
            o_e = _as_utc(other.end_datetime)
            if sc_s and sc_e and o_s and o_e and (sc_s < o_e and sc_e > o_s):
                if other.student_id == sc.student_id:
                    conflict_msg = f"Student {stu.full_name} has overlapping schedule ({other.round_name})."
                    break
        events.append({
            "id": f"sched:{sc.id}",
            "event_type": f"INTERVIEW_{sc.interview_type}",
            "title": f"{sc.round_name}: {stu.full_name} ({drv.company_name if drv else 'Drive'})",
            "start_datetime": sc_s.isoformat() if sc_s else None,
            "end_datetime": sc_e.isoformat() if sc_e else None,
            "timezone": sc.timezone_name,
            "company_name": drv.company_name if drv else None,
            "drive_id": sc.drive_id,
            "is_mock": False,
            "conflict_warning": conflict_msg,
        })

    # Offer expirations
    offers = db.query(PlacementOffer, User).join(User, User.id == PlacementOffer.student_id).filter(
        PlacementOffer.institution_id == institution_id,
        PlacementOffer.offer_status == "RELEASED",
        PlacementOffer.expiration_date.isnot(None),
    ).all()
    for off, stu in offers:
        if drive_id and off.drive_id != drive_id:
            continue
        exp_dt = _as_utc(off.expiration_date)
        events.append({
            "id": f"offer_exp:{off.id}",
            "event_type": "OFFER_DEADLINE",
            "title": f"Offer Expiry: {stu.full_name} — {off.company_name}",
            "start_datetime": exp_dt.isoformat() if exp_dt else None,
            "end_datetime": exp_dt.isoformat() if exp_dt else None,
            "timezone": "UTC",
            "company_name": off.company_name,
            "drive_id": off.drive_id,
            "is_mock": False,
            "conflict_warning": None,
        })

    # Mock drives
    if not company_id and not drive_id:
        for mc in db.query(MockDriveCampaign).filter(MockDriveCampaign.institution_id == institution_id).all():
            if mc.scheduled_at:
                mc_dt = _as_utc(mc.scheduled_at)
                events.append({
                    "id": f"mock:{mc.id}",
                    "event_type": "MOCK_DRIVE",
                    "title": f"[MOCK] {mc.title} ({mc.target_role})",
                    "start_datetime": mc_dt.isoformat(),
                    "end_datetime": mc_dt.isoformat(),
                    "timezone": "UTC",
                    "company_name": mc.company_simulation_label,
                    "drive_id": None,
                    "is_mock": True,
                    "conflict_warning": None,
                })

    filtered = []
    for ev in events:
        if event_type and event_type.upper() not in ev["event_type"]:
            continue
        if s_dt and ev["start_datetime"] and datetime.fromisoformat(ev["start_datetime"]) < s_dt:
            continue
        if e_dt and ev["start_datetime"] and datetime.fromisoformat(ev["start_datetime"]) > e_dt:
            continue
        filtered.append(ev)

    filtered.sort(key=lambda x: x["start_datetime"] or "")
    return {"events": filtered, "count": len(filtered)}


def generate_tnp_report(
    db: Session,
    admin: User,
    *,
    report_type: str,
    title: str | None = None,
    graduation_year: int | None = None,
    branch: str | None = None,
    academic_year: str | None = None,
) -> TnpReportExport:
    prof = get_or_create_tnp_profile(db, admin)
    if not prof.can_export_reports:
        raise PermissionError("Your T&P administrator profile lacks report export permissions.")

    inst = db.query(Institution).filter(Institution.id == admin.institution_id).first()
    r_type = report_type.strip().upper()
    dash = compute_tnp_dashboard(db, admin.institution_id, batch=graduation_year, branch=branch)
    outcomes = compute_placement_outcomes(db, admin.institution_id, batch=graduation_year, branch=branch)
    gaps = compute_industry_and_cohort_analytics(
        db, admin.institution_id, department=branch, graduation_year=graduation_year
    )

    payload: dict[str, Any] = {
        "institution_name": inst.name if inst else admin.institution_id,
        "generated_at": _utcnow().isoformat(),
        "scope": {"graduation_year": graduation_year, "branch": branch, "academic_year": academic_year},
        "placement_overview": dash["placement_overview"],
        "recruitment_overview": dash["recruitment_overview"],
        "student_readiness_overview": dash["student_readiness_overview"],
        "official_outcomes": outcomes,
        "cohort_skill_gaps_sample": {
            "cohort_students": gaps["cohort_size"],
            "analyzed_jds": gaps["sample_size"],
            "top_missing_skills": gaps["frequently_missing_in_cohort"][:10],
        },
        "disclaimer": "Institutional summary derived strictly from persisted SkillBridge AI records. Does not independently certify external accreditation compliance.",
    }

    rep = TnpReportExport(
        institution_id=admin.institution_id,
        generated_by_user_id=admin.id,
        report_type=r_type,
        title=title.strip() if title else f"{r_type.replace('_', ' ').title()} ({_utcnow().strftime('%Y-%m-%d')})",
        filters_json={"graduation_year": graduation_year, "branch": branch, "academic_year": academic_year},
        metric_definitions=dash["metric_definitions"],
        report_payload=payload,
        status="COMPLETED",
    )
    db.add(rep)
    db.flush()
    log_tnp_activity(
        db,
        admin=admin,
        action="TNP_REPORT_GENERATED",
        entity_type="TnpReportExport",
        entity_id=rep.id,
        new_value={"report_type": r_type, "filters": rep.filters_json},
        reason="Institutional placement report generated.",
    )
    db.commit()
    db.refresh(rep)
    return rep


def render_tnp_report_csv(rep: TnpReportExport) -> str:
    p = rep.report_payload
    po = p.get("placement_overview", {})
    ro = p.get("recruitment_overview", {})
    oc = p.get("official_outcomes", {}).get("summary", {})
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["Report Title", rep.title])
    w.writerow(["Institution", p.get("institution_name", "")])
    w.writerow(["Generated At", p.get("generated_at", "")])
    w.writerow(["Filters", str(rep.filters_json)])
    w.writerow([])
    w.writerow(["Section", "Metric", "Value"])
    for k, v in po.items():
        w.writerow(["Placement Overview", k, v])
    for k, v in ro.items():
        w.writerow(["Recruitment Overview", k, v])
    for k, v in oc.items():
        w.writerow(["Official Outcomes (Mock Drives Excluded)", k, v])
    return buf.getvalue()


def render_tnp_report_pdf(rep: TnpReportExport) -> bytes:
    p = rep.report_payload
    po = p.get("placement_overview", {})
    oc = p.get("official_outcomes", {}).get("summary", {})
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TnpTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f172a"))
    body = styles["BodyText"]
    body.fontSize = 9

    story = [
        Paragraph(f"SkillBridge AI — {rep.title}", title_st),
        Paragraph(f"Institution: {p.get('institution_name', '')} | Generated: {p.get('generated_at', '')}", body),
        Spacer(1, 8),
        Paragraph("Official Placement Summary (Unique Students; Mock Drives Excluded)", styles["Heading2"]),
    ]
    rows = [["Metric", "Value"]]
    for k, v in {**po, **oc}.items():
        rows.append([k.replace("_", " ").title(), str(v)])
    tbl = Table(rows, colWidths=[110 * mm, 60 * mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 10))
    story.append(Paragraph(p.get("disclaimer", ""), body))
    doc.build(story)
    return buf.getvalue()
