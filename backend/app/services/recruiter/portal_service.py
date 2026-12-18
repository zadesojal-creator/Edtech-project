"""Recruiter Portal Agent: Dashboard, Discovery, Candidate Review, Comparison, Feedback & Analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt, InterviewSession
from app.models.drive_management_models import (
    ApplicationStatusHistory,
    CompanyRecruiterMembership,
    InterviewSchedule,
    PlacementAuditLog,
    PlacementOffer,
    RecruiterAccount,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, EligibilityOverride, PlacementDrive
from app.models.entities import Institution, ShowcasePermission, StudentPlatformAccount, User
from app.models.gap_models import Company, JobDescription, JobRequiredSkill
from app.models.learning_models import LearningObjective, LearningPath
from app.models.recruiter_portal_models import (
    CandidateComparisonSession,
    RecruiterCandidateView,
    RecruiterFeedback,
    RecruiterFeedbackVersion,
)
from app.models.skill_models import (
    Skill,
    SkillEvidence,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
)
from app.services.eligibility.evaluator import evaluate_student_for_drive, serialize_evaluation_report
from app.services.placement.company_service import assert_recruiter_company_access

PROFICIENCY_RANK = {
    "INSUFFICIENT_EVIDENCE": 0,
    "BEGINNER": 1,
    "INTERMEDIATE": 2,
    "ADVANCED": 3,
    "EXPERT": 4,
}

DEFAULT_COMPARE_WEIGHTS = {
    "required_skill_coverage": 0.35,
    "preferred_skill_coverage": 0.15,
    "verified_evidence": 0.20,
    "assessment_performance": 0.15,
    "academic_eligibility": 0.15,
}

VALID_RECOMMENDATIONS = {"STRONG_HIRE", "HIRE", "HOLD", "NO_HIRE"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_recruiter_context(db: Session, user: User) -> dict[str, Any]:
    """Return active recruiter account, company memberships, and authorized company IDs."""
    acc = db.query(RecruiterAccount).filter(RecruiterAccount.user_id == user.id).first()
    if acc and not acc.is_active:
        raise PermissionError("Your recruiter account is deactivated.")

    memberships = (
        db.query(CompanyRecruiterMembership, Company)
        .join(Company, Company.id == CompanyRecruiterMembership.company_id)
        .filter(
            CompanyRecruiterMembership.user_id == user.id,
            CompanyRecruiterMembership.institution_id == user.institution_id,
            CompanyRecruiterMembership.is_active.is_(True),
        )
        .all()
    )
    company_ids = [c.id for _, c in memberships]
    return {
        "account": acc,
        "memberships": memberships,
        "company_ids": company_ids,
    }


def _filter_authorized_drives(
    db: Session,
    user: User,
    *,
    company_id: str | None = None,
    drive_id: str | None = None,
    role_title: str | None = None,
) -> tuple[list[str], list[PlacementDrive]]:
    ctx = get_recruiter_context(db, user)
    authorized_company_ids = ctx["company_ids"]

    if company_id:
        assert_recruiter_company_access(db, user, company_id)
        target_companies = [company_id]
    else:
        target_companies = authorized_company_ids

    if not target_companies:
        return [], []

    q = db.query(PlacementDrive).filter(
        PlacementDrive.institution_id == user.institution_id,
        PlacementDrive.company_id.in_(target_companies),
    )
    if drive_id:
        q = q.filter(PlacementDrive.id == drive_id)
    if role_title:
        q = q.filter(PlacementDrive.role_title.ilike(f"%{role_title.strip()}%"))

    drives = q.order_by(PlacementDrive.created_at.desc()).all()
    return target_companies, drives


def compute_recruiter_dashboard(
    db: Session,
    user: User,
    *,
    company_id: str | None = None,
    drive_id: str | None = None,
    role_title: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, Any]:
    """Compute strictly DB-derived recruiter KPIs, recent applications, schedules, and pipeline funnel."""
    authorized_cids, drives = _filter_authorized_drives(
        db, user, company_id=company_id, drive_id=drive_id, role_title=role_title
    )
    if drive_id and not drives:
        # Check if drive exists in another company -> 403 IDOR block vs 404
        existing = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
        if existing:
            raise PermissionError("Access denied: drive does not belong to your authorized companies.")

    drive_ids = [d.id for d in drives]
    active_statuses = {"PUBLISHED", "APPLICATION_OPEN", "OPEN", "IN_PROGRESS", "APPROVED", "PENDING_APPROVAL"}
    active_drives_count = sum(1 for d in drives if d.drive_status in active_statuses)
    completed_drives_count = sum(1 for d in drives if d.drive_status == "COMPLETED")

    s_dt = _as_utc(start_date)
    e_dt = _as_utc(end_date)

    app_q = (
        db.query(StudentApplication, User, PlacementDrive)
        .join(User, User.id == StudentApplication.student_id)
        .join(PlacementDrive, PlacementDrive.id == StudentApplication.drive_id)
        .filter(
            StudentApplication.institution_id == user.institution_id,
            StudentApplication.drive_id.in_(drive_ids) if drive_ids else StudentApplication.id == "__none__",
        )
    )
    if s_dt:
        app_q = app_q.filter(StudentApplication.applied_at >= s_dt)
    if e_dt:
        app_q = app_q.filter(StudentApplication.applied_at <= e_dt)
    apps = app_q.order_by(StudentApplication.applied_at.desc()).all()

    eval_map = {}
    if drive_ids:
        for ev in (
            db.query(EligibilityEvaluation)
            .filter(EligibilityEvaluation.drive_id.in_(drive_ids), EligibilityEvaluation.is_latest.is_(True))
            .all()
        ):
            eval_map[(ev.drive_id, ev.student_id)] = ev.status

    eligible_applicants_count = 0
    awaiting_review_count = 0
    shortlisted_count = 0
    stage_breakdown: dict[str, int] = {}
    recent_applications = []

    for app, stu, drv in apps:
        stage_breakdown[app.status] = stage_breakdown.get(app.status, 0) + 1
        elig_st = eval_map.get((drv.id, stu.id), "UNAVAILABLE")
        if elig_st in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
            eligible_applicants_count += 1
        if app.status in {"APPLIED", "UNDER_REVIEW"}:
            awaiting_review_count += 1
        if app.status in {"SHORTLISTED", "INTERVIEW_SCHEDULED", "INTERVIEW_COMPLETED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}:
            shortlisted_count += 1
        if len(recent_applications) < 8:
            recent_applications.append(
                {
                    "application_id": app.id,
                    "student_id": stu.id,
                    "student_name": stu.full_name,
                    "drive_id": drv.id,
                    "company_name": drv.company_name,
                    "role_title": drv.role_title,
                    "status": app.status,
                    "eligibility_status": elig_st,
                    "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                }
            )

    now = _utcnow()
    sched_q = (
        db.query(InterviewSchedule, User, PlacementDrive)
        .join(User, User.id == InterviewSchedule.student_id)
        .join(PlacementDrive, PlacementDrive.id == InterviewSchedule.drive_id)
        .filter(
            InterviewSchedule.institution_id == user.institution_id,
            InterviewSchedule.drive_id.in_(drive_ids) if drive_ids else InterviewSchedule.id == "__none__",
        )
    )
    schedules = sched_q.order_by(InterviewSchedule.start_datetime.asc()).all()
    upcoming_interviews = []
    scheduled_count = 0
    for sc, stu, drv in schedules:
        if sc.schedule_status in {"SCHEDULED", "RESCHEDULED"}:
            scheduled_count += 1
            sc_start = _as_utc(sc.start_datetime)
            if sc_start and sc_start >= now and len(upcoming_interviews) < 8:
                upcoming_interviews.append(
                    {
                        "schedule_id": sc.id,
                        "drive_id": drv.id,
                        "company_name": drv.company_name,
                        "role_title": drv.role_title,
                        "student_id": stu.id,
                        "student_name": stu.full_name,
                        "round_name": sc.round_name,
                        "interview_type": sc.interview_type,
                        "start_datetime": sc.start_datetime.isoformat() if sc.start_datetime else None,
                        "schedule_status": sc.schedule_status,
                    }
                )

    offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == user.institution_id,
            PlacementOffer.drive_id.in_(drive_ids) if drive_ids else PlacementOffer.id == "__none__",
        )
        .all()
    )
    offers_released_count = sum(1 for o in offers if o.offer_status in {"RELEASED", "ACCEPTED", "REJECTED", "EXPIRED"})
    offers_accepted_count = sum(1 for o in offers if o.offer_status == "ACCEPTED")

    drive_progress = []
    for d in drives[:10]:
        d_apps = [a for a, _, _ in apps if a.drive_id == d.id]
        d_offers = [o for o in offers if o.drive_id == d.id]
        drive_progress.append(
            {
                "drive_id": d.id,
                "company_name": d.company_name,
                "role_title": d.role_title,
                "drive_status": d.drive_status,
                "applications_count": len(d_apps),
                "shortlisted_count": sum(1 for a in d_apps if a.status in {"SHORTLISTED", "INTERVIEW_SCHEDULED", "INTERVIEW_COMPLETED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}),
                "offers_released": sum(1 for o in d_offers if o.offer_status != "DRAFT"),
                "offers_accepted": sum(1 for o in d_offers if o.offer_status == "ACCEPTED"),
            }
        )

    audit_q = db.query(PlacementAuditLog).filter(
        PlacementAuditLog.institution_id == user.institution_id,
        PlacementAuditLog.entity_id.in_(drive_ids + [a.id for a, _, _ in apps]) if (drive_ids or apps) else PlacementAuditLog.actor_user_id == user.id,
    )
    recent_activity = [
        {
            "id": lg.id,
            "action": lg.action,
            "entity_type": lg.entity_type,
            "entity_id": lg.entity_id,
            "actor_role": lg.actor_role,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in audit_q.order_by(PlacementAuditLog.created_at.desc()).limit(10).all()
    ]

    return {
        "authorized_companies_count": len(authorized_cids),
        "metrics": {
            "active_drives": active_drives_count,
            "total_applications": len(apps),
            "eligible_applicants": eligible_applicants_count,
            "awaiting_review": awaiting_review_count,
            "shortlisted_candidates": shortlisted_count,
            "interviews_scheduled": scheduled_count,
            "offers_released": offers_released_count,
            "offers_accepted": offers_accepted_count,
            "completed_drives": completed_drives_count,
        },
        "stage_breakdown": stage_breakdown,
        "recent_applications": recent_applications,
        "upcoming_interviews": upcoming_interviews,
        "drive_progress": drive_progress,
        "recent_activity": recent_activity,
    }


def compute_recruiter_analytics(
    db: Session,
    user: User,
    *,
    company_id: str | None = None,
    drive_id: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, Any]:
    """Compute honest company-scoped recruitment conversion, skill coverage, and assessment analytics."""
    dash = compute_recruiter_dashboard(
        db, user, company_id=company_id, drive_id=drive_id, start_date=start_date, end_date=end_date
    )
    _, drives = _filter_authorized_drives(db, user, company_id=company_id, drive_id=drive_id)
    drive_ids = [d.id for d in drives]

    apps_q = db.query(StudentApplication).filter(
        StudentApplication.institution_id == user.institution_id,
        StudentApplication.drive_id.in_(drive_ids) if drive_ids else StudentApplication.id == "__none__",
    )
    if start_date:
        apps_q = apps_q.filter(StudentApplication.applied_at >= _as_utc(start_date))
    if end_date:
        apps_q = apps_q.filter(StudentApplication.applied_at <= _as_utc(end_date))
    apps = apps_q.all()
    applicant_student_ids = list({a.student_id for a in apps})

    # Eligibility distribution across applicants
    elig_dist: dict[str, int] = {}
    if drive_ids:
        for ev in (
            db.query(EligibilityEvaluation)
            .filter(EligibilityEvaluation.drive_id.in_(drive_ids), EligibilityEvaluation.is_latest.is_(True))
            .all()
        ):
            elig_dist[ev.status] = elig_dist.get(ev.status, 0) + 1

    total_apps = len(apps)
    shortlisted = dash["metrics"]["shortlisted_candidates"]
    interviewed = sum(1 for a in apps if a.status in {"INTERVIEW_SCHEDULED", "INTERVIEW_COMPLETED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"})
    offers_rel = dash["metrics"]["offers_released"]
    offers_acc = dash["metrics"]["offers_accepted"]

    def _rate(num: int, den: int) -> float | None:
        return round((num / den) * 100.0, 1) if den > 0 else None

    # Required skills coverage & missing skills among actual applicants
    required_skill_counts: dict[str, int] = {}
    for d in drives:
        for sk_name in (d.required_skills or []):
            key = str(sk_name).strip()
            if key:
                required_skill_counts[key] = required_skill_counts.get(key, 0) + 1

    applicant_skill_names: dict[str, set[str]] = {sid: set() for sid in applicant_student_ids}
    if applicant_student_ids:
        for ss, sk in (
            db.query(StudentSkill, Skill)
            .join(Skill, Skill.id == StudentSkill.skill_id)
            .filter(StudentSkill.student_id.in_(applicant_student_ids), StudentSkill.is_active.is_(True))
            .all()
        ):
            if ss.proficiency_level != "INSUFFICIENT_EVIDENCE":
                applicant_skill_names[ss.student_id].add(sk.canonical_name.lower())

    skill_coverage_summary = []
    for sk_name in list(required_skill_counts.keys())[:12]:
        have_cnt = sum(1 for sid in applicant_student_ids if sk_name.lower() in applicant_skill_names.get(sid, set()))
        miss_cnt = max(0, len(applicant_student_ids) - have_cnt)
        skill_coverage_summary.append(
            {
                "skill": sk_name,
                "applicants_with_skill": have_cnt,
                "applicants_missing_skill": miss_cnt,
                "coverage_pct": _rate(have_cnt, len(applicant_student_ids)),
            }
        )
    skill_coverage_summary.sort(key=lambda x: x["applicants_missing_skill"], reverse=True)

    # Assessment performance distribution among applicants
    assessment_buckets = {"0-49%": 0, "50-69%": 0, "70-84%": 0, "85-100%": 0}
    assessed_count = 0
    if applicant_student_ids:
        for att in (
            db.query(AssessmentAttempt)
            .filter(
                AssessmentAttempt.student_id.in_(applicant_student_ids),
                AssessmentAttempt.status == "SUBMITTED",
                AssessmentAttempt.percentage.isnot(None),
            )
            .all()
        ):
            assessed_count += 1
            pct = float(att.percentage or 0.0)
            if pct < 50:
                assessment_buckets["0-49%"] += 1
            elif pct < 70:
                assessment_buckets["50-69%"] += 1
            elif pct < 85:
                assessment_buckets["70-84%"] += 1
            else:
                assessment_buckets["85-100%"] += 1

    return {
        "sample_size": {
            "drives": len(drives),
            "applications": total_apps,
            "unique_applicants": len(applicant_student_ids),
            "completed_assessments": assessed_count,
        },
        "small_dataset_notice": (
            "Dataset sample is small (< 5 applications); conversion percentages are descriptive only, not statistically predictive."
            if total_apps < 5
            else None
        ),
        "conversions": {
            "shortlist_rate_pct": _rate(shortlisted, total_apps),
            "interview_rate_pct": _rate(interviewed, total_apps),
            "offer_rate_pct": _rate(offers_rel, total_apps),
            "offer_acceptance_rate_pct": _rate(offers_acc, offers_rel),
        },
        "applications_by_drive": dash["drive_progress"],
        "eligibility_distribution": elig_dist,
        "skill_coverage": skill_coverage_summary,
        "assessment_distribution": [{"bucket": k, "count": v} for k, v in assessment_buckets.items()],
        "metric_definitions": {
            "shortlist_rate_pct": "Percentage of total drive applications reaching Shortlisted stage or further.",
            "offer_acceptance_rate_pct": "Percentage of released offers officially accepted by candidates.",
            "coverage_pct": "Share of unique applicants with BEGINNER+ normalized skill records matching drive skills.",
        },
    }


def discover_candidates(
    db: Session,
    user: User,
    *,
    batch: int | None = None,
    branch: str | None = None,
    min_cgpa: float | None = None,
    target_role: str | None = None,
    skill_ids: list[str] | None = None,
    min_proficiency: str | None = None,
    verified_github: bool = False,
    verified_coding: bool = False,
    has_projects: bool = False,
    has_certifications: bool = False,
    has_assessments: bool = False,
    drive_id: str | None = None,
    eligibility_status: str | None = None,
    application_status: str | None = None,
    search_query: str | None = None,
    page: int = 1,
    page_size: int = 12,
) -> dict[str, Any]:
    """Server-side filtered & paginated candidate discovery across authorized institution students."""
    get_recruiter_context(db, user)

    if drive_id:
        drv = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
        if not drv or drv.institution_id != user.institution_id:
            raise LookupError("Drive not found in your institution.")
        assert_recruiter_company_access(db, user, drv.company_id)

    students = (
        db.query(User)
        .filter(
            User.institution_id == user.institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        .order_by(User.full_name.asc())
        .all()
    )
    inst = db.query(Institution).filter(Institution.id == user.institution_id).first()
    student_ids = [s.id for s in students]
    if not student_ids:
        return {"candidates": [], "total": 0, "page": page, "page_size": page_size, "total_pages": 0}

    profiles_by_stu = {
        p.student_id: p
        for p in db.query(StudentProfile).filter(StudentProfile.student_id.in_(student_ids)).all()
    }
    acad_by_stu = {
        a.student_id: a
        for a in db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id.in_(student_ids)).all()
    }

    skills_by_stu: dict[str, list[dict[str, Any]]] = {}
    for ss, sk in (
        db.query(StudentSkill, Skill)
        .join(Skill, Skill.id == StudentSkill.skill_id)
        .filter(StudentSkill.student_id.in_(student_ids), StudentSkill.is_active.is_(True))
        .all()
    ):
        skills_by_stu.setdefault(ss.student_id, []).append(
            {
                "skill_id": sk.id,
                "skill_name": sk.canonical_name,
                "proficiency_level": ss.proficiency_level,
                "evidence_status": ss.evidence_status,
            }
        )

    showcased_by_stu: dict[str, list[dict[str, Any]]] = {}
    for perm, acc in (
        db.query(ShowcasePermission, StudentPlatformAccount)
        .join(StudentPlatformAccount, StudentPlatformAccount.id == ShowcasePermission.profile_account_id)
        .filter(
            ShowcasePermission.student_id.in_(student_ids),
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .all()
    ):
        showcased_by_stu.setdefault(perm.student_id, []).append(
            {
                "platform": acc.platform,
                "verification_status": acc.verification_status,
                "verification_score": acc.verification_score,
                "showcase_as_verified": perm.showcase_as_verified,
            }
        )

    projects_count: dict[str, int] = {}
    for pr in db.query(StudentProject).filter(StudentProject.student_id.in_(student_ids)).all():
        projects_count[pr.student_id] = projects_count.get(pr.student_id, 0) + 1

    assessments_by_stu: dict[str, list[AssessmentAttempt]] = {}
    for att in (
        db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.student_id.in_(student_ids), AssessmentAttempt.status == "SUBMITTED")
        .all()
    ):
        assessments_by_stu.setdefault(att.student_id, []).append(att)

    drive_app_map: dict[str, StudentApplication] = {}
    drive_eval_map: dict[str, str] = {}
    if drive_id:
        for ap in db.query(StudentApplication).filter(StudentApplication.drive_id == drive_id).all():
            drive_app_map[ap.student_id] = ap
        for ev in (
            db.query(EligibilityEvaluation)
            .filter(EligibilityEvaluation.drive_id == drive_id, EligibilityEvaluation.is_latest.is_(True))
            .all()
        ):
            drive_eval_map[ev.student_id] = ev.status

    min_prof_rank = PROFICIENCY_RANK.get((min_proficiency or "").upper(), 0)
    req_skill_ids = {s.strip() for s in (skill_ids or []) if s.strip()}

    matched: list[dict[str, Any]] = []
    for stu in students:
        prof = profiles_by_stu.get(stu.id)
        acad = acad_by_stu.get(stu.id)
        stu_skills = skills_by_stu.get(stu.id, [])
        stu_showcased = showcased_by_stu.get(stu.id, [])
        stu_projects = projects_count.get(stu.id, 0)
        stu_assessments = assessments_by_stu.get(stu.id, [])
        stu_batch = acad.graduation_year if (acad and acad.graduation_year) else stu.graduation_year
        stu_branch = (acad.department if (acad and acad.department) else stu.department) or ""

        if search_query and search_query.strip():
            q_low = search_query.strip().lower()
            if q_low not in stu.full_name.lower() and q_low not in stu_branch.lower():
                continue
        if batch is not None and stu_batch != batch:
            continue
        if branch and branch.strip().lower() not in stu_branch.lower():
            continue
        if min_cgpa is not None:
            # Missing CGPA is never treated as 0 or silently matched when min_cgpa filter is active
            if not acad or acad.cgpa is None or acad.cgpa < min_cgpa:
                continue
        if target_role and target_role.strip():
            roles = [str(r).lower() for r in (prof.target_roles if prof else [])]
            if not any(target_role.strip().lower() in r for r in roles):
                continue

        if req_skill_ids:
            stu_skill_lookup = {s["skill_id"]: s for s in stu_skills}
            if not req_skill_ids.issubset(stu_skill_lookup.keys()):
                continue
            if min_prof_rank > 0 and any(
                PROFICIENCY_RANK.get(stu_skill_lookup[sid]["proficiency_level"], 0) < min_prof_rank
                for sid in req_skill_ids
            ):
                continue
        elif min_prof_rank > 0:
            if not any(PROFICIENCY_RANK.get(s["proficiency_level"], 0) >= min_prof_rank for s in stu_skills):
                continue

        if verified_github and not any(
            p["platform"] == "github" and p["showcase_as_verified"] for p in stu_showcased
        ):
            continue
        if verified_coding and not any(
            p["platform"] in {"codeforces", "leetcode", "codechef", "hackerrank"} and p["showcase_as_verified"]
            for p in stu_showcased
        ):
            continue
        if has_projects and stu_projects == 0:
            continue
        if has_certifications and not (prof and len(prof.certifications or []) > 0):
            continue
        if has_assessments and len(stu_assessments) == 0:
            continue

        app_obj = drive_app_map.get(stu.id)
        elig_st = drive_eval_map.get(stu.id)
        if drive_id and eligibility_status and elig_st != eligibility_status.upper():
            continue
        if drive_id and application_status:
            if not app_obj or app_obj.status != application_status.upper():
                continue

        matched.append(
            {
                "student_id": stu.id,
                "full_name": stu.full_name,
                "institution_name": inst.name if inst else None,
                "department": stu_branch or None,
                "graduation_year": stu_batch,
                "cgpa": acad.cgpa if acad else None,
                "target_roles": prof.target_roles if prof else [],
                "verified_platforms": [p["platform"] for p in stu_showcased if p["showcase_as_verified"]],
                "top_skills": [
                    {"skill_id": s["skill_id"], "skill": s["skill_name"], "proficiency": s["proficiency_level"]}
                    for s in stu_skills[:8]
                ],
                "projects_count": stu_projects,
                "completed_assessments_count": len(stu_assessments),
                "drive_eligibility_status": elig_st,
                "drive_application_status": app_obj.status if app_obj else None,
                "drive_application_id": app_obj.id if app_obj else None,
                "is_synthetic_demo": stu.is_synthetic_demo,
            }
        )

    total = len(matched)
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0
    start_idx = max(0, (page - 1) * page_size)
    end_idx = start_idx + page_size

    return {
        "candidates": matched[start_idx:end_idx],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def get_recruiter_candidate_profile(
    db: Session,
    user: User,
    student_id: str,
    *,
    drive_id: str | None = None,
) -> dict[str, Any]:
    """Build Sections A-H detailed recruiter candidate view respecting showcase & consent policies."""
    ctx = get_recruiter_context(db, user)
    student = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not student:
        raise LookupError("Candidate not found.")
    if student.institution_id != user.institution_id:
        raise PermissionError("Tenant isolation violation: candidate belongs to another institution.")

    drive: PlacementDrive | None = None
    if drive_id:
        drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
        if not drive or drive.institution_id != user.institution_id:
            raise LookupError("Drive not found in your institution.")
        assert_recruiter_company_access(db, user, drive.company_id)

    inst = db.query(Institution).filter(Institution.id == student.institution_id).first()
    prof = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()
    acad = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == student.id).first()
    resume = (
        db.query(StudentResume)
        .filter(StudentResume.student_id == student.id, StudentResume.is_revoked.is_(False))
        .order_by(StudentResume.uploaded_at.desc())
        .first()
    )

    # Application & contact authorization check: expose email only if student applied to an authorized drive
    authorized_drives = [
        d.id
        for d in db.query(PlacementDrive)
        .filter(PlacementDrive.company_id.in_(ctx["company_ids"] or ["__none__"]))
        .all()
    ]
    app_row = None
    if authorized_drives:
        app_q = db.query(StudentApplication).filter(
            StudentApplication.student_id == student.id,
            StudentApplication.drive_id.in_(authorized_drives),
        )
        if drive_id:
            app_q = app_q.filter(StudentApplication.drive_id == drive_id)
        app_row = app_q.first()

    # Skills + evidence counts
    skills = (
        db.query(StudentSkill, Skill)
        .join(Skill, Skill.id == StudentSkill.skill_id)
        .filter(StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True))
        .all()
    )
    skill_items = [
        {
            "skill_id": sk.id,
            "skill_name": sk.canonical_name,
            "category_id": ss.category_id,
            "proficiency_level": ss.proficiency_level,
            "evidence_status": ss.evidence_status,
            "confidence": ss.evidence_confidence,
            "evidence_count": ss.evidence_count,
            "sources": ss.sources,
        }
        for ss, sk in skills
    ]

    projects = [
        {
            "id": p.id,
            "title": p.title,
            "description": p.description,
            "repository_url": p.repository_url,
            "live_deployment_url": p.live_deployment_url,
            "student_contribution": p.student_contribution,
            "project_category": p.project_category,
            "has_documentation": p.has_documentation,
            "has_tests": p.has_tests,
            "technologies": [t.normalized_skill_name for t in p.technologies],
        }
        for p in db.query(StudentProject).filter(StudentProject.student_id == student.id).all()
    ]

    # Permitted showcase profiles ONLY
    ext_rows = (
        db.query(StudentPlatformAccount, ShowcasePermission)
        .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(
            StudentPlatformAccount.student_id == student.id,
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .all()
    )
    external_profiles = [
        {
            "profile_id": acc.id,
            "platform": acc.platform,
            "username": acc.username,
            "url": acc.normalized_url,
            "verification_status": acc.verification_status,
            "verification_score": acc.verification_score,
            "evidence_coverage": acc.evidence_coverage,
            "ownership_verified": acc.ownership_status in {"VERIFIED", "MANUAL_VERIFIED"},
            "showcase_as_verified": perm.showcase_as_verified,
        }
        for acc, perm in ext_rows
    ]

    assessments = [
        {
            "attempt_id": a.id,
            "assessment_type": a.assessment_type,
            "score": a.total_score,
            "max_score": a.max_score,
            "percentage": a.percentage,
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
        }
        for a in db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.student_id == student.id, AssessmentAttempt.status == "SUBMITTED")
        .order_by(AssessmentAttempt.submitted_at.desc())
        .all()
    ]

    eligibility_report = None
    if drive:
        ev = (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.drive_id == drive.id,
                EligibilityEvaluation.student_id == student.id,
                EligibilityEvaluation.is_latest.is_(True),
            )
            .first()
        )
        if ev is None:
            try:
                ev = evaluate_student_for_drive(db, student, drive, actor=user)
            except ValueError:
                ev = None
        if ev:
            eligibility_report = serialize_evaluation_report(db, ev, drive=drive, student=student)

    # Learning progress strictly gated behind explicit student sharing consent
    learning_section: dict[str, Any]
    if prof and prof.share_learning_with_recruiters:
        paths = (
            db.query(LearningPath)
            .filter(LearningPath.student_id == student.id)
            .order_by(LearningPath.updated_at.desc())
            .all()
        )
        completed_objs = []
        if paths:
            completed_objs = [
                {"skill_name": o.skill_name, "target_proficiency": o.target_proficiency}
                for o in db.query(LearningObjective)
                .filter(LearningObjective.learning_path_id == paths[0].id, LearningObjective.status == "COMPLETED")
                .all()
            ]
        learning_section = {
            "authorized_by_student": True,
            "paths": [
                {
                    "id": lp.id,
                    "target_role": lp.target_role,
                    "overall_progress_pct": lp.overall_progress_pct,
                    "status": lp.status,
                }
                for lp in paths
            ],
            "completed_objectives": completed_objs,
        }
    else:
        learning_section = {
            "authorized_by_student": False,
            "message": "Learning roadmap details are private unless shared by the student.",
        }

    viewed_sections = ["basic", "academics", "skills", "projects", "external_profiles", "assessments"]
    if eligibility_report:
        viewed_sections.append("eligibility")
    if learning_section["authorized_by_student"]:
        viewed_sections.append("learning_progress")

    db.add(
        RecruiterCandidateView(
            institution_id=user.institution_id,
            recruiter_user_id=user.id,
            company_id=drive.company_id if drive else (ctx["company_ids"][0] if ctx["company_ids"] else None),
            student_id=student.id,
            drive_id=drive.id if drive else None,
            viewed_sections=viewed_sections,
        )
    )
    db.commit()

    return {
        "basic": {
            "student_id": student.id,
            "full_name": student.full_name,
            "institution": inst.name if inst else None,
            "department": acad.department if acad else student.department,
            "graduation_year": acad.graduation_year if acad else student.graduation_year,
            "authorized_email": student.email if app_row is not None else None,
            "professional_summary": prof.professional_summary if prof else None,
            "target_roles": prof.target_roles if prof else [],
            "certifications": prof.certifications if prof else [],
            "internships": prof.internships if prof else [],
            "resume": (
                {
                    "id": resume.id,
                    "filename": resume.original_filename,
                    "uploaded_at": resume.uploaded_at.isoformat() if resume.uploaded_at else None,
                }
                if resume
                else None
            ),
            "application": (
                {
                    "id": app_row.id,
                    "drive_id": app_row.drive_id,
                    "status": app_row.status,
                    "current_stage": app_row.current_stage,
                }
                if app_row
                else None
            ),
        },
        "academics": (
            {
                "cgpa": acad.cgpa,
                "cgpa_scale": acad.cgpa_scale,
                "degree": acad.degree,
                "percentage": acad.percentage,
                "active_backlogs": acad.active_backlogs if app_row is not None else None,
                "academic_verified": acad.academic_verified,
            }
            if acad
            else None
        ),
        "skills": skill_items,
        "projects": projects,
        "external_profiles": external_profiles,
        "assessments": assessments,
        "eligibility": eligibility_report,
        "learning_progress": learning_section,
    }


def compare_drive_candidates(
    db: Session,
    user: User,
    *,
    drive_id: str,
    student_ids: list[str],
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Explainable multi-candidate comparison for an authorized drive, separating missing data from zero."""
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive or drive.institution_id != user.institution_id:
        raise LookupError("Placement drive not found in your institution.")
    assert_recruiter_company_access(db, user, drive.company_id)

    unique_ids = list(dict.fromkeys(s.strip() for s in student_ids if s.strip()))
    if len(unique_ids) < 2:
        raise ValueError("Select at least 2 candidates to compare.")
    if len(unique_ids) > 10:
        raise ValueError("Compare up to 10 candidates at a time.")

    raw_w = {**DEFAULT_COMPARE_WEIGHTS, **(weights or {})}
    total_w = sum(max(0.0, float(v)) for v in raw_w.values())
    if total_w <= 0:
        raise ValueError("Comparison weights must sum to > 0.")
    norm_w = {k: round(max(0.0, float(v)) / total_w, 4) for k, v in raw_w.items()}

    # Determine required & preferred skills from linked JobDescription if present, else drive.required_skills
    req_skill_names: list[str] = list(drive.required_skills or [])
    pref_skill_names: list[str] = []
    if drive.job_description_id:
        jd = db.query(JobDescription).filter(JobDescription.id == drive.job_description_id).first()
        if jd:
            reqs = db.query(JobRequiredSkill).filter(JobRequiredSkill.job_description_id == jd.id).all()
            jd_req = [(r.skill.canonical_name if r.skill else r.original_term) for r in reqs if r.requirement_type == "MANDATORY"]
            jd_pref = [(r.skill.canonical_name if r.skill else r.original_term) for r in reqs if r.requirement_type == "PREFERRED"]
            if jd_req:
                req_skill_names = jd_req
            pref_skill_names = jd_pref

    req_low = {s.lower() for s in req_skill_names}
    pref_low = {s.lower() for s in pref_skill_names}

    compared_rows = []
    for sid in unique_ids:
        stu = db.query(User).filter(User.id == sid, User.role == "student").first()
        if not stu or stu.institution_id != user.institution_id:
            raise LookupError(f"Student '{sid}' not found in your institution.")

        acad = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == stu.id).first()
        prof = db.query(StudentProfile).filter(StudentProfile.student_id == stu.id).first()
        app_row = db.query(StudentApplication).filter(
            StudentApplication.drive_id == drive.id, StudentApplication.student_id == stu.id
        ).first()

        # Eligibility dimension
        ev = db.query(EligibilityEvaluation).filter(
            EligibilityEvaluation.drive_id == drive.id,
            EligibilityEvaluation.student_id == stu.id,
            EligibilityEvaluation.is_latest.is_(True),
        ).first()
        if ev is None:
            try:
                ev = evaluate_student_for_drive(db, stu, drive, actor=user)
            except ValueError:
                ev = None
        elig_status = ev.status if ev else "INSUFFICIENT_DATA"
        elig_score = (
            100.0 if elig_status == "ELIGIBLE"
            else (70.0 if elig_status == "CONDITIONALLY_ELIGIBLE"
                  else (0.0 if elig_status == "NOT_ELIGIBLE" else None))
        )

        # Skill coverage
        stu_skills = (
            db.query(StudentSkill, Skill)
            .join(Skill, Skill.id == StudentSkill.skill_id)
            .filter(StudentSkill.student_id == stu.id, StudentSkill.is_active.is_(True))
            .all()
        )
        stu_sk_map = {sk.canonical_name.lower(): ss for ss, sk in stu_skills}
        req_matched = [s for s in req_low if s in stu_sk_map and stu_sk_map[s].proficiency_level != "INSUFFICIENT_EVIDENCE"]
        req_cov = round((len(req_matched) / len(req_low)) * 100.0, 1) if req_low else None
        pref_matched = [s for s in pref_low if s in stu_sk_map and stu_sk_map[s].proficiency_level != "INSUFFICIENT_EVIDENCE"]
        pref_cov = round((len(pref_matched) / len(pref_low)) * 100.0, 1) if pref_low else None

        # Verified evidence dimension (permitted showcased accounts)
        ext = (
            db.query(StudentPlatformAccount, ShowcasePermission)
            .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
            .filter(StudentPlatformAccount.student_id == stu.id, ShowcasePermission.can_showcase_to_recruiter.is_(True))
            .all()
        )
        scores_ext = [float(a.verification_score) for a, _ in ext if a.verification_score is not None]
        evid_score = round(sum(scores_ext) / len(scores_ext), 1) if scores_ext else None

        # Assessment performance dimension
        ass = (
            db.query(AssessmentAttempt)
            .filter(
                AssessmentAttempt.student_id == stu.id,
                AssessmentAttempt.status == "SUBMITTED",
                AssessmentAttempt.percentage.isnot(None),
            )
            .all()
        )
        ass_score = round(sum(float(a.percentage) for a in ass) / len(ass), 1) if ass else None

        dimensions = {
            "required_skill_coverage": {
                "value": req_cov,
                "source": "Student Skill Profiling Agent + Drive JD",
                "missing": req_cov is None,
                "explanation": f"Matched {len(req_matched)}/{len(req_low)} required skills." if req_low else "No mandatory skill filter configured on drive.",
            },
            "preferred_skill_coverage": {
                "value": pref_cov,
                "source": "Student Skill Profiling Agent + Drive JD",
                "missing": pref_cov is None,
                "explanation": f"Matched {len(pref_matched)}/{len(pref_low)} preferred skills." if pref_low else "No preferred skills specified on drive.",
            },
            "verified_evidence": {
                "value": evid_score,
                "source": "Multi-Platform Verification Agent (Permitted Profiles)",
                "missing": evid_score is None,
                "explanation": f"Mean score across {len(scores_ext)} permitted verified external profiles." if scores_ext else "No permitted external profile verification scores available.",
            },
            "assessment_performance": {
                "value": ass_score,
                "source": "Assessment & Mock Interview Agent",
                "missing": ass_score is None,
                "explanation": f"Average across {len(ass)} completed assessments." if ass else "No completed assessment records yet.",
            },
            "academic_eligibility": {
                "value": elig_score,
                "source": "Placement Eligibility Agent",
                "missing": elig_score is None,
                "explanation": f"Official status: {elig_status}" + (f" (CGPA {acad.cgpa})" if acad and acad.cgpa is not None else ""),
            },
        }

        # Re-normalize weights ONLY across available non-missing dimensions so missing data != 0
        avail_weight_sum = sum(norm_w[k] for k, d in dimensions.items() if d["value"] is not None)
        weighted_index = (
            round(sum(norm_w[k] * float(d["value"]) for k, d in dimensions.items() if d["value"] is not None) / avail_weight_sum, 1)
            if avail_weight_sum > 0
            else None
        )

        compared_rows.append(
            {
                "student_id": stu.id,
                "full_name": stu.full_name,
                "department": acad.department if acad else stu.department,
                "graduation_year": acad.graduation_year if acad else stu.graduation_year,
                "cgpa": acad.cgpa if acad else None,
                "projects_count": db.query(StudentProject).filter(StudentProject.student_id == stu.id).count(),
                "experience_count": len(prof.internships or []) if prof else 0,
                "application_status": app_row.status if app_row else "NOT_APPLIED",
                "eligibility_status": elig_status,
                "dimensions": dimensions,
                "evidence_coverage_pct": round(avail_weight_sum * 100.0, 1),
                "weighted_comparison_index": weighted_index,
            }
        )

    result = {
        "drive_id": drive.id,
        "company_name": drive.company_name,
        "role_title": drive.role_title,
        "formula": "weighted_comparison_index = sum(weight_i * dim_i for available dimensions) / sum(weight_i for available dimensions). Missing dimensions remain null and never penalize candidates as 0; human selection approval is always required.",
        "weights_used": norm_w,
        "candidates": compared_rows,
    }

    sess = CandidateComparisonSession(
        institution_id=user.institution_id,
        recruiter_user_id=user.id,
        company_id=drive.company_id,
        drive_id=drive.id,
        student_ids=unique_ids,
        weights_json=norm_w,
        comparison_result_json=result,
    )
    db.add(sess)
    db.add(
        PlacementAuditLog(
            institution_id=user.institution_id,
            entity_type="CandidateComparisonSession",
            entity_id=drive.id,
            actor_user_id=user.id,
            actor_role=user.role,
            action="CANDIDATES_COMPARED",
            details={"student_ids": unique_ids},
        )
    )
    db.commit()
    result["session_id"] = sess.id
    return result


def submit_or_update_feedback(
    db: Session,
    actor: User,
    application_id: str,
    *,
    interview_stage: str,
    scores: dict[str, int],
    overall_recommendation: str,
    schedule_id: str | None = None,
    strengths: str | None = None,
    improvement_areas: str | None = None,
    interview_notes: str | None = None,
    visible_to_student: bool = False,
) -> RecruiterFeedback:
    """Persist structured interview rubric feedback with version history and privacy controls."""
    app_row = db.query(StudentApplication).filter(StudentApplication.id == application_id).first()
    if not app_row:
        raise LookupError("Application not found.")
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == app_row.drive_id).first()
    if not drive or drive.institution_id != actor.institution_id:
        raise LookupError("Drive not found in your institution.")

    assert_recruiter_company_access(db, actor, drive.company_id)

    rec = overall_recommendation.strip().upper()
    if rec not in VALID_RECOMMENDATIONS:
        raise ValueError(f"overall_recommendation must be one of {sorted(VALID_RECOMMENDATIONS)}.")

    cleaned_scores: dict[str, int] = {}
    for k, v in scores.items():
        iv = int(v)
        if iv < 1 or iv > 5:
            raise ValueError(f"Score '{k}' must be between 1 and 5.")
        cleaned_scores[k] = iv

    existing = (
        db.query(RecruiterFeedback)
        .filter(
            RecruiterFeedback.application_id == app_row.id,
            RecruiterFeedback.recruiter_user_id == actor.id,
            RecruiterFeedback.interview_stage == interview_stage.strip(),
        )
        .first()
    )
    if existing is None:
        fb = RecruiterFeedback(
            institution_id=drive.institution_id,
            company_id=drive.company_id,
            drive_id=drive.id,
            application_id=app_row.id,
            schedule_id=schedule_id,
            student_id=app_row.student_id,
            recruiter_user_id=actor.id,
            interview_stage=interview_stage.strip(),
            rubric_version=1,
            scores_json=cleaned_scores,
            overall_recommendation=rec,
            strengths=strengths.strip() if strengths else None,
            improvement_areas=improvement_areas.strip() if improvement_areas else None,
            interview_notes=interview_notes.strip() if interview_notes else None,
            visible_to_student=visible_to_student,
            version=1,
        )
        db.add(fb)
        db.flush()
    else:
        fb = existing
        fb.version += 1
        fb.scores_json = cleaned_scores
        fb.overall_recommendation = rec
        fb.strengths = strengths.strip() if strengths else fb.strengths
        fb.improvement_areas = improvement_areas.strip() if improvement_areas else fb.improvement_areas
        fb.interview_notes = interview_notes.strip() if interview_notes else fb.interview_notes
        fb.visible_to_student = visible_to_student

    db.add(
        RecruiterFeedbackVersion(
            feedback_id=fb.id,
            version_number=fb.version,
            scores_json=fb.scores_json,
            overall_recommendation=fb.overall_recommendation,
            interview_notes=fb.interview_notes,
            edited_by_user_id=actor.id,
        )
    )
    db.add(
        PlacementAuditLog(
            institution_id=drive.institution_id,
            entity_type="RecruiterFeedback",
            entity_id=fb.id,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="RECRUITER_FEEDBACK_RECORDED",
            details={"application_id": app_row.id, "stage": fb.interview_stage, "recommendation": fb.overall_recommendation},
        )
    )
    db.commit()
    db.refresh(fb)
    return fb
