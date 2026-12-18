from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.analytics_models import AnalyticsDatasetSnapshot
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import (
    StudentPlatformAccount,
    User,
)
from app.models.enums import ProficiencyLevel, UserRole
from app.models.learning_models import LearningPath
from app.models.skill_models import (
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentSkill,
)
from app.models.tnp_models import MockDriveCampaign

TRANSFORMATION_VERSION = "v1.0.0"

MIN_TRAINING_SAMPLES = 20
MIN_POSITIVE_SAMPLES = 5
MIN_NEGATIVE_SAMPLES = 5

ACTIVE_DRIVE_STATUSES = {
    "DRAFT",
    "PENDING_APPROVAL",
    "APPROVED",
    "PUBLISHED",
    "APPLICATION_OPEN",
    "OPEN",
    "IN_PROGRESS",
}
SETTLED_DRIVE_STATUSES = {"COMPLETED"}
POSITIVE_APPLICATION_STATUSES = {"SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}
POSITIVE_OFFER_STATUSES = {"RELEASED", "ACCEPTED"}

PROFICIENCY_NUMERIC_MAP: dict[str, int] = {
    ProficiencyLevel.BEGINNER.value: 1,
    ProficiencyLevel.INTERMEDIATE.value: 2,
    ProficiencyLevel.ADVANCED.value: 3,
    ProficiencyLevel.EXPERT.value: 4,
}

# Strictly non-sensitive, leak-free readiness features.
# Excluded by policy: gender, caste, religion, disability, health, political affiliation,
# and branch/institution are kept strictly outside individual outcome prediction features.
FEATURE_NAMES: list[str] = [
    "cgpa_normalized",
    "active_backlogs",
    "profile_completeness_pct",
    "verified_skill_count",
    "active_skill_count",
    "avg_skill_proficiency_level",
    "verified_platform_count",
    "avg_platform_verification_score",
    "project_count",
    "aptitude_avg_pct",
    "coding_avg_pct",
    "interview_avg_pct",
    "learning_progress_pct",
    "prior_application_count",
    "eligible_ratio",
]

FEATURE_DESCRIPTIONS: dict[str, str] = {
    "cgpa_normalized": "Normalized academic CGPA on a 10-point scale (None if missing or unverified scale invalid)",
    "active_backlogs": "Count of active academic backlogs (None if missing)",
    "profile_completeness_pct": "Student Skill Profile completeness percentage (0-100)",
    "verified_skill_count": "Count of skills with independently verified evidence prior to cutoff",
    "active_skill_count": "Total active skills recorded in student skill profile prior to cutoff",
    "avg_skill_proficiency_level": "Average numeric proficiency (1-4) across evaluated skills (excludes insufficient evidence)",
    "verified_platform_count": "Count of external platform accounts verified prior to cutoff",
    "avg_platform_verification_score": "Mean platform verification score (0-100) prior to cutoff",
    "project_count": "Count of recorded technical projects created prior to cutoff",
    "aptitude_avg_pct": "Mean percentage score in submitted aptitude assessments prior to cutoff",
    "coding_avg_pct": "Mean percentage score in submitted coding assessments prior to cutoff",
    "interview_avg_pct": "Mean percentage score in submitted mock/technical interviews prior to cutoff",
    "learning_progress_pct": "Mean overall progress percentage across personalized learning paths prior to cutoff",
    "prior_application_count": "Non-withdrawn applications submitted prior to observation cutoff",
    "eligible_ratio": "Proportion of latest pre-cutoff drive eligibility checks evaluated as ELIGIBLE/CONDITIONALLY_ELIGIBLE",
}

SENSITIVE_ATTRIBUTES_EXCLUDED = [
    "gender",
    "caste",
    "religion",
    "disability",
    "health_information",
    "political_affiliation",
    "institution_id",
    "department_as_ability_proxy",
]


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _student_base_query(db: Session, institution_id: str, include_synthetic_demo: bool):
    query = db.query(User).filter(
        User.institution_id == institution_id,
        User.role == UserRole.STUDENT.value,
        User.is_active.is_(True),
    )
    if not include_synthetic_demo:
        query = query.filter(User.is_synthetic_demo.is_(False))
    return query


def _extract_pre_cutoff_features_for_student(
    *,
    student: User,
    cutoff: datetime,
    academic: Optional[StudentAcademicDetail],
    profile: Optional[StudentProfile],
    skills: list[StudentSkill],
    accounts: list[StudentPlatformAccount],
    projects: list[StudentProject],
    attempts: list[AssessmentAttempt],
    learning_paths: list[LearningPath],
    applications: list[StudentApplication],
    eligibility_evals: list[EligibilityEvaluation],
) -> tuple[dict[str, Optional[float]], float, list[str]]:
    """Compute leak-free feature vector strictly <= cutoff.

    Missing values remain None (never silently converted to 0).
    Returns (features_dict, completeness_pct, anomaly_notes).
    """
    anomalies: list[str] = []

    cgpa_norm: Optional[float] = None
    active_backlogs: Optional[float] = None
    if academic is not None:
        updated = _naive_utc(academic.updated_at)
        if updated is None or updated <= cutoff:
            if academic.cgpa is not None:
                scale = float(academic.cgpa_scale or 10.0)
                if scale > 0 and 0.0 <= float(academic.cgpa) <= scale:
                    cgpa_norm = round((float(academic.cgpa) / scale) * 10.0, 4)
                else:
                    anomalies.append(f"Invalid CGPA ({academic.cgpa}/{scale}) left missing")
            if academic.active_backlogs is not None:
                if academic.active_backlogs >= 0:
                    active_backlogs = float(academic.active_backlogs)
                else:
                    anomalies.append("Negative active_backlogs ignored")

    profile_pct: Optional[float] = None
    if profile is not None:
        p_updated = _naive_utc(profile.updated_at) or _naive_utc(profile.created_at)
        if p_updated is None or p_updated <= cutoff:
            if profile.completeness_percentage is not None:
                profile_pct = round(float(profile.completeness_percentage), 2)

    valid_skills = [
        s
        for s in skills
        if s.is_active
        and (_naive_utc(s.last_extracted_at) or _naive_utc(s.updated_at) or datetime.min) <= cutoff
    ]
    verified_skill_count: Optional[float] = float(
        sum(1 for s in valid_skills if s.evidence_status == "VERIFIED")
    ) if valid_skills else None
    active_skill_count: Optional[float] = float(len(valid_skills)) if valid_skills else None

    prof_values = [
        float(PROFICIENCY_NUMERIC_MAP[s.proficiency_level])
        for s in valid_skills
        if s.proficiency_level in PROFICIENCY_NUMERIC_MAP
    ]
    avg_skill_prof: Optional[float] = (
        round(sum(prof_values) / len(prof_values), 4) if prof_values else None
    )

    valid_accounts = [
        a
        for a in accounts
        if (_naive_utc(a.created_at) or datetime.min) <= cutoff
    ]
    verified_accounts = [
        a
        for a in valid_accounts
        if a.verification_status == "VERIFIED"
        and (_naive_utc(a.last_verified_at) or _naive_utc(a.updated_at) or datetime.min) <= cutoff
    ]
    verified_platform_count: Optional[float] = (
        float(len(verified_accounts)) if valid_accounts else None
    )
    platform_scores = [
        float(a.verification_score)
        for a in valid_accounts
        if a.verification_score is not None
        and (_naive_utc(a.last_verified_at) or _naive_utc(a.updated_at) or datetime.min) <= cutoff
    ]
    avg_platform_score: Optional[float] = (
        round(sum(platform_scores) / len(platform_scores), 2) if platform_scores else None
    )

    valid_projects = [
        p for p in projects if (_naive_utc(p.created_at) or datetime.min) <= cutoff
    ]
    project_count: Optional[float] = float(len(valid_projects)) if (profile is not None or valid_projects) else None

    submitted_attempts = [
        at
        for at in attempts
        if at.status == "SUBMITTED"
        and at.percentage is not None
        and (_naive_utc(at.submitted_at) or _naive_utc(at.started_at) or datetime.max) <= cutoff
    ]

    def _mean_for_types(types: set[str]) -> Optional[float]:
        vals = [float(at.percentage) for at in submitted_attempts if (at.assessment_type or "").upper() in types]
        return round(sum(vals) / len(vals), 2) if vals else None

    aptitude_avg = _mean_for_types({"APTITUDE"})
    coding_avg = _mean_for_types({"CODING"})
    interview_avg = _mean_for_types({"INTERVIEW", "MOCK_INTERVIEW"})

    valid_paths = [
        lp
        for lp in learning_paths
        if (_naive_utc(lp.created_at) or datetime.min) <= cutoff
    ]
    learning_progress: Optional[float] = (
        round(sum(float(lp.overall_progress_pct or 0.0) for lp in valid_paths) / len(valid_paths), 2)
        if valid_paths
        else None
    )

    prior_apps = [
        ap
        for ap in applications
        if ap.status != "WITHDRAWN"
        and (_naive_utc(ap.applied_at) or datetime.max) <= cutoff
    ]
    prior_app_count: Optional[float] = float(len(prior_apps)) if prior_apps else None

    valid_evals = [
        ev
        for ev in eligibility_evals
        if (_naive_utc(ev.evaluated_at) or datetime.max) <= cutoff
    ]
    eligible_ratio: Optional[float] = None
    if valid_evals:
        eligible_hits = sum(
            1 for ev in valid_evals if ev.status in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}
        )
        eligible_ratio = round(eligible_hits / len(valid_evals), 4)

    features: dict[str, Optional[float]] = {
        "cgpa_normalized": cgpa_norm,
        "active_backlogs": active_backlogs,
        "profile_completeness_pct": profile_pct,
        "verified_skill_count": verified_skill_count,
        "active_skill_count": active_skill_count,
        "avg_skill_proficiency_level": avg_skill_prof,
        "verified_platform_count": verified_platform_count,
        "avg_platform_verification_score": avg_platform_score,
        "project_count": project_count,
        "aptitude_avg_pct": aptitude_avg,
        "coding_avg_pct": coding_avg,
        "interview_avg_pct": interview_avg,
        "learning_progress_pct": learning_progress,
        "prior_application_count": prior_app_count,
        "eligible_ratio": eligible_ratio,
    }
    present = sum(1 for v in features.values() if v is not None)
    completeness = round((present / len(FEATURE_NAMES)) * 100.0, 2)
    return features, completeness, anomalies


def assess_data_quality(
    db: Session,
    *,
    institution_id: str,
    include_synthetic_demo: bool = False,
) -> dict[str, Any]:
    """Inspect real database availability, anomalies, missingness, and modeling readiness."""
    now = _naive_utc(datetime.now(timezone.utc)) or datetime.utcnow()

    all_students = (
        db.query(User)
        .filter(User.institution_id == institution_id, User.role == UserRole.STUDENT.value)
        .all()
    )
    synthetic_students = [u for u in all_students if u.is_synthetic_demo]
    eligible_students = [
        u for u in all_students if u.is_active and (include_synthetic_demo or not u.is_synthetic_demo)
    ]

    # Duplicate checks (roll numbers or emails)
    roll_counts: dict[str, int] = {}
    for s in eligible_students:
        if s.student_roll_no:
            key = s.student_roll_no.strip().upper()
            roll_counts[key] = roll_counts.get(key, 0) + 1
    duplicate_rolls = [r for r, cnt in roll_counts.items() if cnt > 1]

    drives = (
        db.query(PlacementDrive)
        .filter(PlacementDrive.institution_id == institution_id)
        .all()
    )
    mock_campaigns_count = (
        db.query(func.count(MockDriveCampaign.id))
        .filter(MockDriveCampaign.institution_id == institution_id)
        .scalar()
        or 0
    )
    active_drives = [d for d in drives if d.drive_status in ACTIVE_DRIVE_STATUSES]
    settled_drives = [d for d in drives if d.drive_status in SETTLED_DRIVE_STATUSES]
    cancelled_drives = [d for d in drives if d.drive_status in {"CANCELLED", "ARCHIVED"}]

    student_ids = [s.id for s in eligible_students]
    apps = (
        db.query(StudentApplication)
        .filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.student_id.in_(student_ids) if student_ids else False,
        )
        .all()
        if student_ids
        else []
    )
    withdrawn_apps = [a for a in apps if a.status == "WITHDRAWN"]
    seen_app_pairs: set[tuple[str, str]] = set()
    duplicate_app_pairs = 0
    for a in apps:
        pair = (a.student_id, a.drive_id)
        if pair in seen_app_pairs:
            duplicate_app_pairs += 1
        seen_app_pairs.add(pair)

    invalid_timestamps = sum(
        1
        for a in apps
        if a.applied_at and _naive_utc(a.applied_at) and _naive_utc(a.applied_at) > now + timedelta(days=1)
    )

    offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == institution_id,
            PlacementOffer.student_id.in_(student_ids) if student_ids else False,
        )
        .all()
        if student_ids
        else []
    )
    offer_student_ids = {
        o.student_id for o in offers if o.offer_status in POSITIVE_OFFER_STATUSES
    }
    multi_offer_students = 0
    per_student_offer_cnt: dict[str, int] = {}
    for o in offers:
        if o.offer_status in POSITIVE_OFFER_STATUSES:
            per_student_offer_cnt[o.student_id] = per_student_offer_cnt.get(o.student_id, 0) + 1
    multi_offer_students = sum(1 for c in per_student_offer_cnt.values() if c > 1)

    # Academic & Assessment availability
    academics = (
        db.query(StudentAcademicDetail)
        .filter(StudentAcademicDetail.student_id.in_(student_ids))
        .all()
        if student_ids
        else []
    )
    acad_by_student = {a.student_id: a for a in academics}
    missing_cgpa_count = sum(
        1
        for sid in student_ids
        if sid not in acad_by_student or acad_by_student[sid].cgpa is None
    )

    attempts = (
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.institution_id == institution_id,
            AssessmentAttempt.student_id.in_(student_ids) if student_ids else False,
            AssessmentAttempt.status == "SUBMITTED",
        )
        .all()
        if student_ids
        else []
    )
    students_with_assessments = {a.student_id for a in attempts}
    missing_assessment_count = len(student_ids) - len(students_with_assessments)

    skills = (
        db.query(StudentSkill)
        .filter(
            StudentSkill.institution_id == institution_id,
            StudentSkill.student_id.in_(student_ids) if student_ids else False,
            StudentSkill.is_active.is_(True),
        )
        .all()
        if student_ids
        else []
    )
    students_with_skills = {sk.student_id for sk in skills}
    missing_skills_count = len(student_ids) - len(students_with_skills)

    # Count potentially trainable settled students right now
    settled_drive_ids = {d.id for d in settled_drives}
    active_drive_ids = {d.id for d in active_drives}
    positive_count = 0
    negative_count = 0
    censored_count = 0
    for sid in student_ids:
        s_apps = [a for a in apps if a.student_id == sid and a.status != "WITHDRAWN"]
        has_offer = sid in offer_student_ids or any(
            a.status in POSITIVE_APPLICATION_STATUSES and a.drive_id in settled_drive_ids
            for a in s_apps
        )
        if has_offer:
            positive_count += 1
            continue
        has_active_app = any(a.drive_id in active_drive_ids for a in s_apps)
        has_settled_app = any(a.drive_id in settled_drive_ids for a in s_apps)
        if has_active_app:
            censored_count += 1
        elif has_settled_app:
            negative_count += 1

    settled_total = positive_count + negative_count
    ready_for_modeling = (
        settled_total >= MIN_TRAINING_SAMPLES
        and positive_count >= MIN_POSITIVE_SAMPLES
        and negative_count >= MIN_NEGATIVE_SAMPLES
    )

    readiness_reason = (
        "Sufficient historical settled records available for cross-validated model training."
        if ready_for_modeling
        else (
            f"INSUFFICIENT_DATA: Found {settled_total} settled non-demo student outcomes "
            f"({positive_count} positive, {negative_count} negative, {censored_count} censored/active). "
            f"Minimum required: {MIN_TRAINING_SAMPLES} total with >= {MIN_POSITIVE_SAMPLES} positive "
            f"and >= {MIN_NEGATIVE_SAMPLES} negative."
        )
    )

    return {
        "evaluated_at": now.isoformat(),
        "include_synthetic_demo": include_synthetic_demo,
        "total_students_in_tenant": len(all_students),
        "excluded_synthetic_demo_students": 0 if include_synthetic_demo else len(synthetic_students),
        "eligible_student_records": len(eligible_students),
        "drives_summary": {
            "total_drives": len(drives),
            "settled_completed_drives": len(settled_drives),
            "active_open_drives_censored": len(active_drives),
            "cancelled_or_archived_drives": len(cancelled_drives),
            "mock_drive_campaigns_excluded": int(mock_campaigns_count),
        },
        "data_hygiene": {
            "duplicate_roll_numbers": duplicate_rolls,
            "duplicate_application_pairs": duplicate_app_pairs,
            "withdrawn_applications_excluded": len(withdrawn_apps),
            "multi_offer_students_deduplicated": multi_offer_students,
            "future_or_invalid_timestamps": invalid_timestamps,
        },
        "missingness_summary": {
            "students_missing_cgpa": missing_cgpa_count,
            "students_without_submitted_assessments": missing_assessment_count,
            "students_without_active_skills": missing_skills_count,
            "missing_value_policy": "Missing values remain None/NaN in snapshots and are handled with median+missing-indicator imputation strictly inside scikit-learn CV pipelines.",
        },
        "modeling_population": {
            "settled_labeled_students": settled_total,
            "positive_offer_students": positive_count,
            "negative_settled_students": negative_count,
            "censored_active_students": censored_count,
            "minimum_required_samples": MIN_TRAINING_SAMPLES,
            "minimum_per_class": MIN_POSITIVE_SAMPLES,
            "ready_for_modeling": ready_for_modeling,
            "status": "READY" if ready_for_modeling else "INSUFFICIENT_DATA",
            "reason": readiness_reason,
        },
        "excluded_sensitive_attributes": SENSITIVE_ATTRIBUTES_EXCLUDED,
    }


def _load_student_related_maps(db: Session, institution_id: str, student_ids: list[str]):
    if not student_ids:
        return {}, {}, {}, {}, {}, {}, {}, {}, {}

    academics = {
        r.student_id: r
        for r in db.query(StudentAcademicDetail)
        .filter(StudentAcademicDetail.student_id.in_(student_ids))
        .all()
    }
    profiles = {
        r.student_id: r
        for r in db.query(StudentProfile)
        .filter(StudentProfile.student_id.in_(student_ids))
        .all()
    }

    def _group(rows, attr="student_id"):
        m: dict[str, list] = {}
        for row in rows:
            m.setdefault(getattr(row, attr), []).append(row)
        return m

    skills = _group(
        db.query(StudentSkill)
        .filter(
            StudentSkill.institution_id == institution_id,
            StudentSkill.student_id.in_(student_ids),
        )
        .all()
    )
    accounts = _group(
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.institution_id == institution_id,
            StudentPlatformAccount.student_id.in_(student_ids),
        )
        .all()
    )
    projects = _group(
        db.query(StudentProject)
        .filter(
            StudentProject.institution_id == institution_id,
            StudentProject.student_id.in_(student_ids),
        )
        .all()
    )
    attempts = _group(
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.institution_id == institution_id,
            AssessmentAttempt.student_id.in_(student_ids),
        )
        .all()
    )
    learning_paths = _group(
        db.query(LearningPath)
        .filter(
            LearningPath.institution_id == institution_id,
            LearningPath.student_id.in_(student_ids),
        )
        .all()
    )
    applications = _group(
        db.query(StudentApplication)
        .filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.student_id.in_(student_ids),
        )
        .all()
    )
    elig_evals = _group(
        db.query(EligibilityEvaluation)
        .filter(
            EligibilityEvaluation.institution_id == institution_id,
            EligibilityEvaluation.student_id.in_(student_ids),
        )
        .all()
    )
    return (
        academics,
        profiles,
        skills,
        accounts,
        projects,
        attempts,
        learning_paths,
        applications,
        elig_evals,
    )


def build_dataset_snapshot(
    db: Session,
    *,
    institution_id: str,
    created_by_user_id: Optional[str],
    observation_cutoff: Optional[datetime] = None,
    outcome_window_days: int = 180,
    include_synthetic_demo: bool = False,
    outcome_definition: str = "Received at least one released or accepted placement offer from a non-mock completed drive within the outcome window",
) -> AnalyticsDatasetSnapshot:
    """Create a reproducible, leak-free, point-in-time dataset snapshot for modeling."""
    cutoff = _naive_utc(observation_cutoff) or _naive_utc(datetime.now(timezone.utc)) or datetime.utcnow()
    outcome_end = cutoff + timedelta(days=outcome_window_days)

    quality_report = assess_data_quality(
        db,
        institution_id=institution_id,
        include_synthetic_demo=include_synthetic_demo,
    )

    students = _student_base_query(db, institution_id, include_synthetic_demo).all()
    student_ids = [s.id for s in students]

    drives = (
        db.query(PlacementDrive)
        .filter(PlacementDrive.institution_id == institution_id)
        .all()
    )
    drives_by_id = {d.id: d for d in drives}
    settled_drive_ids = {d.id for d in drives if d.drive_status in SETTLED_DRIVE_STATUSES}
    active_drive_ids = {d.id for d in drives if d.drive_status in ACTIVE_DRIVE_STATUSES}

    offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == institution_id,
            PlacementOffer.student_id.in_(student_ids) if student_ids else False,
        )
        .all()
        if student_ids
        else []
    )
    offers_by_student: dict[str, list[PlacementOffer]] = {}
    for o in offers:
        offers_by_student.setdefault(o.student_id, []).append(o)

    (
        academics,
        profiles,
        skills_map,
        accounts_map,
        projects_map,
        attempts_map,
        paths_map,
        apps_map,
        elig_map,
    ) = _load_student_related_maps(db, institution_id, student_ids)

    rows: list[dict[str, Any]] = []
    positive_count = 0
    negative_count = 0
    censored_count = 0
    excluded_reasons: dict[str, int] = {
        "synthetic_demo_excluded": quality_report["excluded_synthetic_demo_students"],
        "censored_active_recruitment_cycle": 0,
        "no_settled_drive_participation": 0,
        "withdrawn_only_applications": 0,
    }

    for stu in students:
        s_apps = apps_map.get(stu.id, [])
        non_withdrawn = [a for a in s_apps if a.status != "WITHDRAWN"]
        if s_apps and not non_withdrawn:
            excluded_reasons["withdrawn_only_applications"] += 1
            continue

        # Deduplicate multiple applications to same drive cleanly
        dedup_apps: dict[str, StudentApplication] = {}
        for a in non_withdrawn:
            dedup_apps[a.drive_id] = a
        unique_apps = list(dedup_apps.values())

        # Determine outcome within settled window (if cutoff is in the past, accept offers/settled outcomes <= outcome_end)
        s_offers = [
            o
            for o in offers_by_student.get(stu.id, [])
            if o.offer_status in POSITIVE_OFFER_STATUSES
            and o.drive_id in settled_drive_ids
            and (_naive_utc(o.offer_date) or _naive_utc(o.created_at) or datetime.min) <= outcome_end
        ]
        app_positive = any(
            a.status in POSITIVE_APPLICATION_STATUSES
            and a.drive_id in settled_drive_ids
            and (_naive_utc(a.updated_at) or _naive_utc(a.applied_at) or datetime.min) <= outcome_end
            for a in unique_apps
        )
        has_active_apps = any(a.drive_id in active_drive_ids for a in unique_apps)
        has_settled_apps = any(
            a.drive_id in settled_drive_ids
            and (
                (_naive_utc(drives_by_id[a.drive_id].application_deadline) or datetime.min) <= outcome_end
                if a.drive_id in drives_by_id
                else True
            )
            for a in unique_apps
        )

        label: Optional[int] = None
        if s_offers or app_positive:
            label = 1
            positive_count += 1
        elif has_active_apps:
            censored_count += 1
            excluded_reasons["censored_active_recruitment_cycle"] += 1
            continue
        elif has_settled_apps:
            label = 0
            negative_count += 1
        else:
            excluded_reasons["no_settled_drive_participation"] += 1
            continue

        features, completeness_pct, anomalies = _extract_pre_cutoff_features_for_student(
            student=stu,
            cutoff=cutoff,
            academic=academics.get(stu.id),
            profile=profiles.get(stu.id),
            skills=skills_map.get(stu.id, []),
            accounts=accounts_map.get(stu.id, []),
            projects=projects_map.get(stu.id, []),
            attempts=attempts_map.get(stu.id, []),
            learning_paths=paths_map.get(stu.id, []),
            applications=unique_apps,
            eligibility_evals=elig_map.get(stu.id, []),
        )
        rows.append(
            {
                "student_id": stu.id,
                "department": stu.department,
                "graduation_year": stu.graduation_year,
                "outcome": label,
                "completeness_pct": completeness_pct,
                "anomalies": anomalies,
                "features": features,
            }
        )

    latest_ver = (
        db.query(func.max(AnalyticsDatasetSnapshot.version_number))
        .filter(AnalyticsDatasetSnapshot.institution_id == institution_id)
        .scalar()
        or 0
    )

    snapshot = AnalyticsDatasetSnapshot(
        institution_id=institution_id,
        version_number=int(latest_ver) + 1,
        transformation_version=TRANSFORMATION_VERSION,
        observation_cutoff=cutoff,
        outcome_window_days=outcome_window_days,
        outcome_definition=outcome_definition,
        include_synthetic_demo=include_synthetic_demo,
        feature_schema={
            "features": FEATURE_NAMES,
            "descriptions": FEATURE_DESCRIPTIONS,
            "excluded_sensitive_attributes": SENSITIVE_ATTRIBUTES_EXCLUDED,
        },
        record_count=len(rows),
        positive_count=positive_count,
        negative_count=negative_count,
        censored_count=censored_count,
        excluded_records_summary=excluded_reasons,
        quality_report_json=quality_report,
        rows_json=rows,
        created_by_user_id=created_by_user_id,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot


def extract_current_features_for_students(
    db: Session,
    *,
    institution_id: str,
    include_synthetic_demo: bool = False,
    graduation_year: Optional[int] = None,
    department: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Extract live inference features (cutoff = now) for eligible students."""
    cutoff = _naive_utc(datetime.now(timezone.utc)) or datetime.utcnow()
    query = _student_base_query(db, institution_id, include_synthetic_demo)
    if graduation_year is not None:
        query = query.filter(User.graduation_year == graduation_year)
    if department:
        query = query.filter(User.department == department)
    students = query.order_by(User.full_name.asc()).all()
    student_ids = [s.id for s in students]

    (
        academics,
        profiles,
        skills_map,
        accounts_map,
        projects_map,
        attempts_map,
        paths_map,
        apps_map,
        elig_map,
    ) = _load_student_related_maps(db, institution_id, student_ids)

    output: list[dict[str, Any]] = []
    for stu in students:
        non_withdrawn = [a for a in apps_map.get(stu.id, []) if a.status != "WITHDRAWN"]
        features, completeness_pct, anomalies = _extract_pre_cutoff_features_for_student(
            student=stu,
            cutoff=cutoff,
            academic=academics.get(stu.id),
            profile=profiles.get(stu.id),
            skills=skills_map.get(stu.id, []),
            accounts=accounts_map.get(stu.id, []),
            projects=projects_map.get(stu.id, []),
            attempts=attempts_map.get(stu.id, []),
            learning_paths=paths_map.get(stu.id, []),
            applications=non_withdrawn,
            eligibility_evals=elig_map.get(stu.id, []),
        )
        output.append(
            {
                "student_id": stu.id,
                "student_name": stu.full_name,
                "student_roll_no": stu.student_roll_no,
                "department": stu.department,
                "graduation_year": stu.graduation_year,
                "is_synthetic_demo": stu.is_synthetic_demo,
                "completeness_pct": completeness_pct,
                "anomalies": anomalies,
                "features": features,
            }
        )
    return output
