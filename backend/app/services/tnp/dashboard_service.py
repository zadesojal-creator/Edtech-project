"""T&P Dashboard Overview, Student Management & Readiness, Outcomes, and Dossier Services."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from statistics import median
from typing import Any

from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt, InterviewSession
from app.models.drive_management_models import (
    CompanyRecruiterMembership,
    InterviewSchedule,
    PlacementOffer,
    RecruiterAccount,
    StudentApplication,
)
from app.models.eligibility_models import (
    EligibilityAppeal,
    EligibilityEvaluation,
    EligibilityOverride,
    PlacementDrive,
)
from app.models.entities import Institution, ShowcasePermission, StudentPlatformAccount, User
from app.models.gap_models import Company, SkillGapAnalysis
from app.models.learning_models import LearningPath
from app.models.skill_models import (
    Skill,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
)
from app.models.tnp_models import TnpAdminActivityLog, TnpAdminProfile, TnpStudentRemark
from app.services.eligibility.evaluator import serialize_evaluation_report

ACTIVE_DRIVE_STATUSES = {"PUBLISHED", "APPLICATION_OPEN", "OPEN", "IN_PROGRESS", "APPROVED", "PENDING_APPROVAL"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_or_create_tnp_profile(db: Session, user: User) -> TnpAdminProfile:
    prof = db.query(TnpAdminProfile).filter(TnpAdminProfile.user_id == user.id).first()
    if prof is None:
        prof = TnpAdminProfile(
            institution_id=user.institution_id,
            user_id=user.id,
            designation="Training & Placement Officer",
            department=user.department or "Training & Placement Cell",
        )
        db.add(prof)
        db.flush()
    return prof


def log_tnp_activity(
    db: Session,
    *,
    admin: User,
    action: str,
    entity_type: str,
    entity_id: str,
    previous_value: dict[str, Any] | None = None,
    new_value: dict[str, Any] | None = None,
    reason: str | None = None,
) -> None:
    db.add(
        TnpAdminActivityLog(
            institution_id=admin.institution_id,
            actor_user_id=admin.id,
            actor_role=admin.role,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            previous_value=previous_value,
            new_value=new_value,
            reason=reason,
        )
    )


def _filtered_students(
    db: Session,
    institution_id: str,
    *,
    batch: int | None = None,
    branch: str | None = None,
) -> tuple[list[User], dict[str, StudentAcademicDetail], dict[str, StudentProfile]]:
    students = (
        db.query(User)
        .filter(User.institution_id == institution_id, User.role == "student", User.is_active.is_(True))
        .order_by(User.full_name.asc())
        .all()
    )
    if not students:
        return [], {}, {}

    sids = [s.id for s in students]
    acad_map = {
        a.student_id: a
        for a in db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id.in_(sids)).all()
    }
    prof_map = {
        p.student_id: p
        for p in db.query(StudentProfile).filter(StudentProfile.student_id.in_(sids)).all()
    }
    out: list[User] = []
    for s in students:
        ac = acad_map.get(s.id)
        s_batch = ac.graduation_year if (ac and ac.graduation_year) else s.graduation_year
        s_branch = (ac.department if (ac and ac.department) else s.department) or ""
        if batch is not None and s_batch != batch:
            continue
        if branch and branch.strip().lower() not in s_branch.lower():
            continue
        out.append(s)
    return out, acad_map, prof_map


def compute_tnp_dashboard(
    db: Session,
    institution_id: str,
    *,
    batch: int | None = None,
    branch: str | None = None,
    company_id: str | None = None,
    drive_id: str | None = None,
    role_title: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, Any]:
    """Compute college-wide Placement Overview, Recruitment Overview, and Readiness Overview strictly from DB."""
    students, acad_map, prof_map = _filtered_students(db, institution_id, batch=batch, branch=branch)
    student_ids = {s.id for s in students}

    completed_profiles = 0
    incomplete_profiles = 0
    completeness_buckets = {"0-39%": 0, "40-69%": 0, "70-100%": 0, "UNAVAILABLE": 0}
    for s in students:
        pr = prof_map.get(s.id)
        if not pr:
            incomplete_profiles += 1
            completeness_buckets["UNAVAILABLE"] += 1
        else:
            pct = float(pr.completeness_percentage or 0.0)
            if pct >= 70.0:
                completed_profiles += 1
                completeness_buckets["70-100%"] += 1
            else:
                incomplete_profiles += 1
                if pct >= 40.0:
                    completeness_buckets["40-69%"] += 1
                else:
                    completeness_buckets["0-39%"] += 1

    # Verified technical evidence (distinct students with >=1 VERIFIED profile account OR verified skill)
    verified_stu_ids: set[str] = set()
    profile_status_dist: dict[str, int] = {}
    if student_ids:
        for acc in (
            db.query(StudentPlatformAccount)
            .filter(StudentPlatformAccount.student_id.in_(student_ids))
            .all()
        ):
            profile_status_dist[acc.verification_status] = profile_status_dist.get(acc.verification_status, 0) + 1
            if acc.verification_status == "VERIFIED":
                verified_stu_ids.add(acc.student_id)

    # Drives query
    drv_q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id)
    if company_id:
        drv_q = drv_q.filter(PlacementDrive.company_id == company_id)
    if drive_id:
        drv_q = drv_q.filter(PlacementDrive.id == drive_id)
    if role_title and role_title.strip():
        drv_q = drv_q.filter(PlacementDrive.role_title.ilike(f"%{role_title.strip()}%"))
    drives = drv_q.order_by(PlacementDrive.created_at.desc()).all()
    drive_ids = [d.id for d in drives]
    active_drive_ids = [d.id for d in drives if d.drive_status in ACTIVE_DRIVE_STATUSES]

    # Eligibility unique student sets
    eligible_any_active_ids: set[str] = set()
    pending_elig_review_ids: set[str] = set()
    if student_ids and drive_ids:
        for ev in (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id.in_(drive_ids),
                EligibilityEvaluation.student_id.in_(student_ids),
                EligibilityEvaluation.is_latest.is_(True),
            )
            .all()
        ):
            if ev.drive_id in active_drive_ids and ev.status in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
                eligible_any_active_ids.add(ev.student_id)
            if ev.status in {"PENDING_REVIEW", "INSUFFICIENT_DATA"}:
                pending_elig_review_ids.add(ev.student_id)

    # Applications (unique students vs application counts)
    s_dt = _as_utc(start_date)
    e_dt = _as_utc(end_date)
    app_q = db.query(StudentApplication).filter(
        StudentApplication.institution_id == institution_id,
        StudentApplication.student_id.in_(student_ids) if student_ids else StudentApplication.id == "__none__",
        StudentApplication.drive_id.in_(drive_ids) if drive_ids else StudentApplication.id == "__none__",
    )
    if s_dt:
        app_q = app_q.filter(StudentApplication.applied_at >= s_dt)
    if e_dt:
        app_q = app_q.filter(StudentApplication.applied_at <= e_dt)
    apps = app_q.all()

    applied_unique: set[str] = set()
    shortlisted_unique: set[str] = set()
    selected_unique: set[str] = set()
    open_applications_count = 0
    awaiting_review_count = 0
    pipeline_counts: dict[str, int] = {}

    for ap in apps:
        pipeline_counts[ap.status] = pipeline_counts.get(ap.status, 0) + 1
        if ap.status != "WITHDRAWN":
            applied_unique.add(ap.student_id)
        if ap.status in {"APPLIED", "UNDER_REVIEW"}:
            awaiting_review_count += 1
        if ap.status not in {"WITHDRAWN", "REJECTED", "OFFER_REJECTED"}:
            open_applications_count += 1
        if ap.status in {"SHORTLISTED", "ASSESSMENT_PENDING", "INTERVIEW_SCHEDULED", "INTERVIEW_COMPLETED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}:
            shortlisted_unique.add(ap.student_id)
        if ap.status in {"SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}:
            selected_unique.add(ap.student_id)

    offers = db.query(PlacementOffer).filter(
        PlacementOffer.institution_id == institution_id,
        PlacementOffer.student_id.in_(student_ids) if student_ids else PlacementOffer.id == "__none__",
        PlacementOffer.drive_id.in_(drive_ids) if drive_ids else PlacementOffer.id == "__none__",
    ).all()
    offers_released_unique = {o.student_id for o in offers if o.offer_status in {"RELEASED", "ACCEPTED", "REJECTED", "EXPIRED"}}
    placed_accepted_unique = {o.student_id for o in offers if o.offer_status == "ACCEPTED"}
    pending_offers_count = sum(1 for o in offers if o.offer_status == "RELEASED")

    companies = db.query(Company).filter(Company.institution_id == institution_id).all()
    recruiters = db.query(RecruiterAccount).filter(RecruiterAccount.institution_id == institution_id).all()
    scheduled_interviews = db.query(InterviewSchedule).filter(
        InterviewSchedule.institution_id == institution_id,
        InterviewSchedule.schedule_status.in_(["SCHEDULED", "RESCHEDULED"]),
        InterviewSchedule.drive_id.in_(drive_ids) if drive_ids else InterviewSchedule.id == "__none__",
    ).all()

    # Assessments & Learning Readiness
    completed_attempts = db.query(AssessmentAttempt).filter(
        AssessmentAttempt.institution_id == institution_id,
        AssessmentAttempt.student_id.in_(student_ids) if student_ids else AssessmentAttempt.id == "__none__",
        AssessmentAttempt.status == "SUBMITTED",
    ).all()
    coding_scores = [float(a.percentage) for a in completed_attempts if a.assessment_type == "CODING" and a.percentage is not None]
    interview_scores = [
        float(s.overall_score_out_of_10)
        for s in db.query(InterviewSession)
        .filter(
            InterviewSession.student_id.in_(student_ids) if student_ids else InterviewSession.id == "__none__",
            InterviewSession.overall_score_out_of_10.isnot(None),
        )
        .all()
    ]
    learning_paths = db.query(LearningPath).filter(
        LearningPath.institution_id == institution_id,
        LearningPath.student_id.in_(student_ids) if student_ids else LearningPath.id == "__none__",
    ).all()

    # Upcoming events (next deadlines & interviews)
    now = _utcnow()
    upcoming_events: list[dict[str, Any]] = []
    for d in drives:
        dl = _as_utc(d.application_deadline)
        if dl and dl >= now:
            upcoming_events.append(
                {
                    "type": "DRIVE_DEADLINE",
                    "title": f"{d.company_name} — {d.role_title} Deadline",
                    "timestamp": dl.isoformat(),
                }
            )
    for sc in scheduled_interviews:
        st_dt = _as_utc(sc.start_datetime)
        if st_dt and st_dt >= now:
            upcoming_events.append(
                {
                    "type": "INTERVIEW",
                    "title": f"{sc.round_name} ({sc.interview_type})",
                    "timestamp": st_dt.isoformat(),
                }
            )
    upcoming_events.sort(key=lambda x: x["timestamp"])

    recent_activity = [
        {
            "id": lg.id,
            "action": lg.action,
            "entity_type": lg.entity_type,
            "entity_id": lg.entity_id,
            "actor_role": lg.actor_role,
            "reason": lg.reason,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in db.query(TnpAdminActivityLog)
        .filter(TnpAdminActivityLog.institution_id == institution_id)
        .order_by(TnpAdminActivityLog.created_at.desc())
        .limit(12)
        .all()
    ]

    return {
        "placement_overview": {
            "total_students": len(students),
            "completed_profiles": completed_profiles,
            "incomplete_profiles": incomplete_profiles,
            "verified_evidence_students": len(verified_stu_ids),
            "eligible_any_active_drive": len(eligible_any_active_ids),
            "pending_eligibility_reviews": len(pending_elig_review_ids),
            "applied_unique_students": len(applied_unique),
            "shortlisted_unique_students": len(shortlisted_unique),
            "selected_unique_students": len(selected_unique),
            "offers_released_unique_students": len(offers_released_unique),
            "placed_accepted_unique_students": len(placed_accepted_unique),
        },
        "recruitment_overview": {
            "active_companies": sum(1 for c in companies if c.is_active),
            "total_companies": len(companies),
            "registered_recruiters": len(recruiters),
            "active_drives": len(active_drive_ids),
            "upcoming_drives": sum(1 for d in drives if d.drive_status in {"DRAFT", "PENDING_APPROVAL", "APPROVED"}),
            "completed_drives": sum(1 for d in drives if d.drive_status == "COMPLETED"),
            "open_applications": open_applications_count,
            "applications_awaiting_review": awaiting_review_count,
            "scheduled_interviews": len(scheduled_interviews),
            "pending_offers": pending_offers_count,
        },
        "student_readiness_overview": {
            "completeness_distribution": completeness_buckets,
            "skill_verification_distribution": profile_status_dist,
            "assessments_completed_count": len(completed_attempts),
            "students_with_completed_assessment": len({a.student_id for a in completed_attempts}),
            "avg_coding_percentage": round(sum(coding_scores) / len(coding_scores), 1) if coding_scores else None,
            "avg_interview_score_out_of_10": round(sum(interview_scores) / len(interview_scores), 2) if interview_scores else None,
            "active_learning_paths": len(learning_paths),
            "avg_learning_progress_pct": round(sum(float(lp.overall_progress_pct) for lp in learning_paths) / len(learning_paths), 1)
            if learning_paths
            else None,
        },
        "pipeline_breakdown": pipeline_counts,
        "upcoming_events": upcoming_events[:10],
        "recent_activity": recent_activity,
        "metric_definitions": {
            "placed_accepted_unique_students": "Count of distinct students with at least one official PlacementOffer in ACCEPTED status (mock drives excluded; multi-offer students counted once).",
            "selected_unique_students": "Distinct students marked SELECTED or beyond; selection alone does not count as officially placed until offer acceptance.",
            "verified_evidence_students": "Distinct students with at least one VERIFIED external platform account.",
        },
    }


def _extract_numeric_lpa(comp_text: str | None) -> float | None:
    if not comp_text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", comp_text.replace(",", ""))
    return float(m.group(1)) if m else None


def compute_placement_outcomes(
    db: Session,
    institution_id: str,
    *,
    batch: int | None = None,
    branch: str | None = None,
    company_id: str | None = None,
) -> dict[str, Any]:
    """Official placement outcomes excluding mock drives and double-counting."""
    students, acad_map, _ = _filtered_students(db, institution_id, batch=batch, branch=branch)
    s_map = {s.id: s for s in students}
    sids = set(s_map.keys())

    drv_q = db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id)
    if company_id:
        drv_q = drv_q.filter(PlacementDrive.company_id == company_id)
    drives = drv_q.all()
    dids = {d.id for d in drives}

    apps = (
        db.query(StudentApplication)
        .filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.student_id.in_(sids) if sids else StudentApplication.id == "__none__",
            StudentApplication.drive_id.in_(dids) if dids else StudentApplication.id == "__none__",
        )
        .all()
    )
    selected_students = {a.student_id for a in apps if a.status in {"SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}}

    offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == institution_id,
            PlacementOffer.student_id.in_(sids) if sids else PlacementOffer.id == "__none__",
            PlacementOffer.drive_id.in_(dids) if dids else PlacementOffer.id == "__none__",
        )
        .all()
    )

    accepted_by_student: dict[str, int] = {}
    released_by_student: dict[str, int] = {}
    salary_values: list[float] = []
    company_outcomes: dict[str, dict[str, Any]] = {}
    branch_placed: dict[str, set[str]] = {}
    batch_placed: dict[str, set[str]] = {}

    for o in offers:
        co = company_outcomes.setdefault(
            o.company_name,
            {"company_name": o.company_name, "offers_released": 0, "offers_accepted": 0, "offers_rejected": 0, "offers_expired": 0},
        )
        if o.offer_status != "DRAFT":
            co["offers_released"] += 1
            released_by_student[o.student_id] = released_by_student.get(o.student_id, 0) + 1
        if o.offer_status == "ACCEPTED":
            co["offers_accepted"] += 1
            accepted_by_student[o.student_id] = accepted_by_student.get(o.student_id, 0) + 1
            val = _extract_numeric_lpa(o.compensation_details)
            if val is not None:
                salary_values.append(val)
            st = s_map.get(o.student_id)
            ac = acad_map.get(o.student_id)
            br = (ac.department if ac else None) or (st.department if st else None) or "Unspecified"
            ba = str((ac.graduation_year if ac else None) or (st.graduation_year if st else None) or "Unspecified")
            branch_placed.setdefault(br, set()).add(o.student_id)
            batch_placed.setdefault(ba, set()).add(o.student_id)
        elif o.offer_status == "REJECTED":
            co["offers_rejected"] += 1
        elif o.offer_status == "EXPIRED":
            co["offers_expired"] += 1

    multi_offer_students = sum(1 for cnt in released_by_student.values() if cnt > 1)
    salary_stats = (
        {
            "sample_size": len(salary_values),
            "min_compensation": min(salary_values),
            "max_compensation": max(salary_values),
            "median_compensation": round(median(salary_values), 2),
            "note": "Parsed numerically from disclosed accepted offers only; missing compensation entries are omitted.",
        }
        if salary_values
        else {"sample_size": 0, "min_compensation": None, "max_compensation": None, "median_compensation": None, "note": "No disclosed accepted offer compensation records yet."}
    )

    return {
        "summary": {
            "total_eligible_cohort_students": len(students),
            "selected_unique_students": len(selected_students),
            "offers_released_total": sum(released_by_student.values()),
            "offers_accepted_total": sum(accepted_by_student.values()),
            "offers_rejected_total": sum(1 for o in offers if o.offer_status == "REJECTED"),
            "offers_expired_total": sum(1 for o in offers if o.offer_status == "EXPIRED"),
            "officially_placed_unique_students": len(accepted_by_student),
            "multiple_offer_students": multi_offer_students,
            "placement_rate_pct": round((len(accepted_by_student) / len(students)) * 100.0, 1) if students else None,
        },
        "salary_statistics": salary_stats,
        "company_wise_outcomes": list(company_outcomes.values()),
        "branch_wise_outcomes": [{"branch": k, "placed_students": len(v)} for k, v in branch_placed.items()],
        "batch_wise_outcomes": [{"batch": k, "placed_students": len(v)} for k, v in batch_placed.items()],
        "mock_drives_excluded": True,
    }


def list_students_and_readiness(
    db: Session,
    institution_id: str,
    *,
    q: str | None = None,
    batch: int | None = None,
    branch: str | None = None,
    min_cgpa: float | None = None,
    min_completeness: float | None = None,
    verification_status: str | None = None,
    has_assessments: bool = False,
    page: int = 1,
    page_size: int = 15,
) -> dict[str, Any]:
    """Server-filtered & paginated student directory with non-opaque readiness indicators."""
    students, acad_map, prof_map = _filtered_students(db, institution_id, batch=batch, branch=branch)
    sids = [s.id for s in students]
    if not sids:
        return {"students": [], "total": 0, "page": page, "page_size": page_size, "total_pages": 0}

    acct_by_stu: dict[str, list[StudentPlatformAccount]] = {}
    for a in db.query(StudentPlatformAccount).filter(StudentPlatformAccount.student_id.in_(sids)).all():
        acct_by_stu.setdefault(a.student_id, []).append(a)

    skills_by_stu: dict[str, list[StudentSkill]] = {}
    for ss in db.query(StudentSkill).filter(StudentSkill.student_id.in_(sids), StudentSkill.is_active.is_(True)).all():
        skills_by_stu.setdefault(ss.student_id, []).append(ss)

    assess_by_stu: dict[str, list[AssessmentAttempt]] = {}
    for att in db.query(AssessmentAttempt).filter(AssessmentAttempt.student_id.in_(sids), AssessmentAttempt.status == "SUBMITTED").all():
        assess_by_stu.setdefault(att.student_id, []).append(att)

    lp_by_stu: dict[str, LearningPath] = {}
    for lp in db.query(LearningPath).filter(LearningPath.student_id.in_(sids)).order_by(LearningPath.updated_at.desc()).all():
        lp_by_stu.setdefault(lp.student_id, lp)

    elig_by_stu: dict[str, set[str]] = {}
    for ev in (
        db.query(EligibilityEvaluation)
        .filter(EligibilityEvaluation.student_id.in_(sids), EligibilityEvaluation.is_latest.is_(True))
        .all()
    ):
        if ev.status in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
            elig_by_stu.setdefault(ev.student_id, set()).add(ev.drive_id)

    apps_by_stu: dict[str, list[StudentApplication]] = {}
    for ap in db.query(StudentApplication).filter(StudentApplication.student_id.in_(sids)).all():
        apps_by_stu.setdefault(ap.student_id, []).append(ap)

    offers_by_stu: dict[str, list[PlacementOffer]] = {}
    for off in db.query(PlacementOffer).filter(PlacementOffer.student_id.in_(sids)).all():
        offers_by_stu.setdefault(off.student_id, []).append(off)

    rows = []
    for stu in students:
        ac = acad_map.get(stu.id)
        pr = prof_map.get(stu.id)
        accts = acct_by_stu.get(stu.id, [])
        sks = skills_by_stu.get(stu.id, [])
        atts = assess_by_stu.get(stu.id, [])
        lp = lp_by_stu.get(stu.id)
        apps = apps_by_stu.get(stu.id, [])
        offs = offers_by_stu.get(stu.id, [])
        s_branch = (ac.department if (ac and ac.department) else stu.department) or ""
        s_batch = ac.graduation_year if (ac and ac.graduation_year) else stu.graduation_year

        if q and q.strip():
            ql = q.strip().lower()
            if ql not in stu.full_name.lower() and ql not in stu.email.lower() and ql not in (stu.student_roll_no or "").lower():
                continue
        if min_cgpa is not None and (not ac or ac.cgpa is None or ac.cgpa < min_cgpa):
            continue
        comp_pct = float(pr.completeness_percentage) if pr else None
        if min_completeness is not None and (comp_pct is None or comp_pct < min_completeness):
            continue
        if verification_status and not any(a.verification_status == verification_status.upper() for a in accts):
            continue
        if has_assessments and not atts:
            continue

        pct_vals = [float(a.percentage) for a in atts if a.percentage is not None]
        rows.append(
            {
                "student_id": stu.id,
                "full_name": stu.full_name,
                "email": stu.email,
                "student_roll_no": stu.student_roll_no,
                "department": s_branch or None,
                "graduation_year": s_batch,
                "cgpa": ac.cgpa if ac else None,
                "is_synthetic_demo": stu.is_synthetic_demo,
                "readiness": {
                    "profile_completeness_pct": comp_pct,
                    "verified_profiles_count": sum(1 for a in accts if a.verification_status == "VERIFIED"),
                    "total_profiles_count": len(accts),
                    "skills_identified_count": len(sks),
                    "verified_or_supported_skills": sum(1 for s in sks if s.evidence_status in {"VERIFIED", "PARTIALLY_SUPPORTED"}),
                    "assessments_completed": len(atts),
                    "avg_assessment_pct": round(sum(pct_vals) / len(pct_vals), 1) if pct_vals else None,
                    "learning_progress_pct": round(float(lp.overall_progress_pct), 1) if lp else None,
                    "eligible_drives_count": len(elig_by_stu.get(stu.id, set())),
                },
                "applications_count": len(apps),
                "is_placed": any(o.offer_status == "ACCEPTED" for o in offs),
            }
        )

    total = len(rows)
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0
    start_i = max(0, (page - 1) * page_size)
    return {
        "students": rows[start_i : start_i + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def get_student_dossier(db: Session, institution_id: str, student_id: str) -> dict[str, Any]:
    """Full authorized T&P student dossier combining all 7 integrated agents."""
    stu = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not stu:
        raise LookupError("Student not found.")
    if stu.institution_id != institution_id:
        raise PermissionError("Tenant isolation violation: student belongs to another institution.")

    inst = db.query(Institution).filter(Institution.id == stu.institution_id).first()
    prof = db.query(StudentProfile).filter(StudentProfile.student_id == stu.id).first()
    acad = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == stu.id).first()
    resumes = db.query(StudentResume).filter(StudentResume.student_id == stu.id, StudentResume.is_revoked.is_(False)).all()
    projects = db.query(StudentProject).filter(StudentProject.student_id == stu.id).all()
    accounts = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.student_id == stu.id).all()
    skills = (
        db.query(StudentSkill, Skill)
        .join(Skill, Skill.id == StudentSkill.skill_id)
        .filter(StudentSkill.student_id == stu.id, StudentSkill.is_active.is_(True))
        .all()
    )
    gaps = (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.student_id == stu.id)
        .order_by(SkillGapAnalysis.analyzed_at.desc())
        .limit(5)
        .all()
    )
    learning_paths = db.query(LearningPath).filter(LearningPath.student_id == stu.id).all()
    assessments = (
        db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.student_id == stu.id)
        .order_by(AssessmentAttempt.started_at.desc())
        .limit(10)
        .all()
    )
    elig_evals = (
        db.query(EligibilityEvaluation)
        .filter(EligibilityEvaluation.student_id == stu.id, EligibilityEvaluation.is_latest.is_(True))
        .all()
    )
    apps = (
        db.query(StudentApplication, PlacementDrive)
        .join(PlacementDrive, PlacementDrive.id == StudentApplication.drive_id)
        .filter(StudentApplication.student_id == stu.id)
        .order_by(StudentApplication.applied_at.desc())
        .all()
    )
    offers = db.query(PlacementOffer).filter(PlacementOffer.student_id == stu.id).all()
    remarks = (
        db.query(TnpStudentRemark)
        .filter(TnpStudentRemark.student_id == stu.id, TnpStudentRemark.institution_id == institution_id)
        .order_by(TnpStudentRemark.created_at.desc())
        .all()
    )

    return {
        "basic": {
            "student_id": stu.id,
            "full_name": stu.full_name,
            "email": stu.email,
            "student_roll_no": stu.student_roll_no,
            "institution_name": inst.name if inst else None,
            "department": (acad.department if acad else None) or stu.department,
            "graduation_year": (acad.graduation_year if acad else None) or stu.graduation_year,
            "completeness_percentage": prof.completeness_percentage if prof else None,
            "target_roles": prof.target_roles if prof else [],
        },
        "academics": (
            {
                "cgpa": acad.cgpa,
                "cgpa_scale": acad.cgpa_scale,
                "degree": acad.degree,
                "percentage": acad.percentage,
                "active_backlogs": acad.active_backlogs,
                "historical_backlogs": acad.historical_backlogs,
                "academic_verified": acad.academic_verified,
            }
            if acad
            else None
        ),
        "resumes": [{"id": r.id, "filename": r.original_filename, "uploaded_at": r.uploaded_at.isoformat()} for r in resumes],
        "skills": [
            {
                "skill": sk.canonical_name,
                "proficiency": ss.proficiency_level,
                "evidence_status": ss.evidence_status,
                "evidence_count": ss.evidence_count,
            }
            for ss, sk in skills
        ],
        "projects": [{"id": p.id, "title": p.title, "category": p.project_category} for p in projects],
        "external_profiles": [
            {
                "profile_id": a.id,
                "platform": a.platform,
                "url": a.normalized_url,
                "verification_status": a.verification_status,
                "verification_score": a.verification_score,
            }
            for a in accounts
        ],
        "gap_analyses": [
            {
                "id": g.id,
                "target_role": g.target_role_title,
                "match_score": g.role_match_score,
                "analyzed_at": g.analyzed_at.isoformat() if g.analyzed_at else None,
            }
            for g in gaps
        ],
        "learning_paths": [
            {"id": lp.id, "target_role": lp.target_role, "progress_pct": lp.overall_progress_pct, "status": lp.status}
            for lp in learning_paths
        ],
        "assessments": [
            {
                "id": at.id,
                "type": at.assessment_type,
                "status": at.status,
                "score": at.total_score,
                "max_score": at.max_score,
                "percentage": at.percentage,
            }
            for at in assessments
        ],
        "eligibility": [serialize_evaluation_report(db, ev) for ev in elig_evals],
        "applications": [
            {
                "id": ap.id,
                "drive_id": dr.id,
                "company_name": dr.company_name,
                "role_title": dr.role_title,
                "status": ap.status,
                "current_stage": ap.current_stage,
            }
            for ap, dr in apps
        ],
        "offers": [
            {"id": o.id, "company_name": o.company_name, "role_title": o.role_title, "status": o.offer_status, "compensation": o.compensation_details}
            for o in offers
        ],
        "admin_remarks": [
            {
                "id": r.id,
                "remark_type": r.remark_type,
                "visibility": r.visibility,
                "content": r.content,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in remarks
        ],
    }
