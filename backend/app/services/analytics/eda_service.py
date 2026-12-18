from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import PlacementDrive
from app.models.entities import User
from app.models.enums import UserRole
from app.models.learning_models import LearningPath
from app.models.skill_models import (
    Skill,
    StudentAcademicDetail,
    StudentProfile,
    StudentSkill,
)
from app.services.analytics.data_prep import (
    ACTIVE_DRIVE_STATUSES,
    POSITIVE_APPLICATION_STATUSES,
    POSITIVE_OFFER_STATUSES,
    SETTLED_DRIVE_STATUSES,
    _naive_utc,
)


def _numeric_summary(series: pd.Series, total_n: int, bins: list[float]) -> dict[str, Any]:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    n = int(clean.shape[0])
    if n == 0:
        return {
            "non_null_count": 0,
            "missing_count": total_n,
            "min": None,
            "median": None,
            "mean": None,
            "max": None,
            "std": None,
            "buckets": [],
        }
    counts, edges = np.histogram(clean.to_numpy(dtype=float), bins=bins)
    buckets = [
        {"range": f"{edges[i]:.1f}-{edges[i + 1]:.1f}", "count": int(counts[i])}
        for i in range(len(counts))
    ]
    return {
        "non_null_count": n,
        "missing_count": max(0, total_n - n),
        "min": round(float(clean.min()), 2),
        "median": round(float(clean.median()), 2),
        "mean": round(float(clean.mean()), 2),
        "max": round(float(clean.max()), 2),
        "std": round(float(clean.std(ddof=0)), 2) if n > 1 else 0.0,
        "buckets": buckets,
    }


def compute_historical_placement_eda(
    db: Session,
    *,
    institution_id: str,
    include_synthetic_demo: bool = False,
    branch: Optional[str] = None,
    graduation_year: Optional[int] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> dict[str, Any]:
    """Compute factual Pandas/NumPy exploratory data analysis from persisted database records."""
    student_q = db.query(User).filter(
        User.institution_id == institution_id,
        User.role == UserRole.STUDENT.value,
        User.is_active.is_(True),
    )
    all_students = student_q.all()
    excluded_synthetic = (
        0 if include_synthetic_demo else sum(1 for s in all_students if s.is_synthetic_demo)
    )
    students = [
        s
        for s in all_students
        if (include_synthetic_demo or not s.is_synthetic_demo)
        and (branch is None or (s.department or "") == branch)
        and (graduation_year is None or s.graduation_year == graduation_year)
    ]
    student_ids = [s.id for s in students]

    drives = (
        db.query(PlacementDrive)
        .filter(PlacementDrive.institution_id == institution_id)
        .all()
    )
    d_from = _naive_utc(date_from)
    d_to = _naive_utc(date_to)
    if d_from or d_to:
        filtered_drives = []
        for d in drives:
            dt = _naive_utc(d.created_at)
            if d_from and dt and dt < d_from:
                continue
            if d_to and dt and dt > d_to:
                continue
            filtered_drives.append(d)
        drives = filtered_drives
    drive_ids = {d.id for d in drives}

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
    if drive_ids:
        apps = [a for a in apps if a.drive_id in drive_ids]
    non_withdrawn_apps = [a for a in apps if a.status != "WITHDRAWN"]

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
    if drive_ids:
        offers = [o for o in offers if o.drive_id in drive_ids]

    academics = {
        a.student_id: a
        for a in (
            db.query(StudentAcademicDetail)
            .filter(StudentAcademicDetail.student_id.in_(student_ids))
            .all()
            if student_ids
            else []
        )
    }
    profiles = {
        p.student_id: p
        for p in (
            db.query(StudentProfile)
            .filter(StudentProfile.student_id.in_(student_ids))
            .all()
            if student_ids
            else []
        )
    }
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
    learning_paths = (
        db.query(LearningPath)
        .filter(
            LearningPath.institution_id == institution_id,
            LearningPath.student_id.in_(student_ids) if student_ids else False,
        )
        .all()
        if student_ids
        else []
    )

    placed_student_ids = {
        o.student_id for o in offers if o.offer_status in POSITIVE_OFFER_STATUSES
    } | {
        a.student_id for a in non_withdrawn_apps if a.status in POSITIVE_APPLICATION_STATUSES
    }
    accepted_student_ids = {
        o.student_id for o in offers if o.offer_status == "ACCEPTED"
    } | {
        a.student_id for a in non_withdrawn_apps if a.status == "OFFER_ACCEPTED"
    }
    applicant_ids = {a.student_id for a in non_withdrawn_apps}
    shortlisted_apps = [
        a
        for a in non_withdrawn_apps
        if a.status
        in {
            "SHORTLISTED",
            "ASSESSMENT_PENDING",
            "INTERVIEW_SCHEDULED",
            "INTERVIEW_COMPLETED",
            "SELECTED",
            "OFFER_RELEASED",
            "OFFER_ACCEPTED",
        }
    ]
    interviewed_apps = [
        a
        for a in non_withdrawn_apps
        if a.status
        in {
            "INTERVIEW_SCHEDULED",
            "INTERVIEW_COMPLETED",
            "SELECTED",
            "OFFER_RELEASED",
            "OFFER_ACCEPTED",
        }
    ]
    released_offers = [o for o in offers if o.offer_status in {"RELEASED", "ACCEPTED", "REJECTED", "EXPIRED"}]
    accepted_offers = [o for o in offers if o.offer_status == "ACCEPTED"]

    total_apps = len(non_withdrawn_apps)
    total_offers = len(released_offers)

    funnel = {
        "total_non_mock_drives": len(drives),
        "completed_drives": sum(1 for d in drives if d.drive_status in SETTLED_DRIVE_STATUSES),
        "active_drives": sum(1 for d in drives if d.drive_status in ACTIVE_DRIVE_STATUSES),
        "total_non_withdrawn_applications": total_apps,
        "withdrawn_applications_excluded": len(apps) - total_apps,
        "unique_applicant_students": len(applicant_ids),
        "shortlisted_applications": len(shortlisted_apps),
        "interview_stage_applications": len(interviewed_apps),
        "offers_released": total_offers,
        "offers_accepted": len(accepted_offers),
        "unique_students_with_offers": len(placed_student_ids),
        "unique_students_accepted_offers": len(accepted_student_ids),
        "application_to_shortlist_pct": round((len(shortlisted_apps) / total_apps) * 100.0, 2) if total_apps else None,
        "shortlist_to_offer_pct": round((total_offers / len(shortlisted_apps)) * 100.0, 2) if shortlisted_apps else None,
        "offer_acceptance_pct": round((len(accepted_offers) / total_offers) * 100.0, 2) if total_offers else None,
    }

    # Build student DataFrame for cohort rates & numeric distributions
    student_rows = []
    attempts_by_stu: dict[str, dict[str, list[float]]] = {}
    for at in attempts:
        if at.percentage is None:
            continue
        t = (at.assessment_type or "").upper()
        attempts_by_stu.setdefault(at.student_id, {}).setdefault(t, []).append(float(at.percentage))

    paths_by_stu: dict[str, list[float]] = {}
    for lp in learning_paths:
        paths_by_stu.setdefault(lp.student_id, []).append(float(lp.overall_progress_pct or 0.0))

    for stu in students:
        acad = academics.get(stu.id)
        prof = profiles.get(stu.id)
        cgpa_norm = np.nan
        if acad and acad.cgpa is not None:
            scale = float(acad.cgpa_scale or 10.0)
            if scale > 0 and 0.0 <= float(acad.cgpa) <= scale:
                cgpa_norm = (float(acad.cgpa) / scale) * 10.0
        st_att = attempts_by_stu.get(stu.id, {})
        apt = float(np.mean(st_att["APTITUDE"])) if st_att.get("APTITUDE") else np.nan
        cod = float(np.mean(st_att["CODING"])) if st_att.get("CODING") else np.nan
        itv_vals = st_att.get("INTERVIEW", []) + st_att.get("MOCK_INTERVIEW", [])
        itv = float(np.mean(itv_vals)) if itv_vals else np.nan
        lprog = float(np.mean(paths_by_stu[stu.id])) if paths_by_stu.get(stu.id) else np.nan

        student_rows.append(
            {
                "student_id": stu.id,
                "graduation_year": stu.graduation_year or 0,
                "department": stu.department or "Unspecified",
                "participated": stu.id in applicant_ids,
                "placed": stu.id in placed_student_ids,
                "accepted": stu.id in accepted_student_ids,
                "cgpa_normalized": cgpa_norm,
                "profile_completeness_pct": float(prof.completeness_percentage)
                if prof and prof.completeness_percentage is not None
                else np.nan,
                "aptitude_pct": apt,
                "coding_pct": cod,
                "interview_pct": itv,
                "learning_progress_pct": lprog,
            }
        )

    df = pd.DataFrame(student_rows)
    cohorts: list[dict[str, Any]] = []
    if not df.empty:
        grouped = df.groupby(["graduation_year", "department"], dropna=False)
        for (gy, dept), grp in grouped:
            total_n = int(len(grp))
            part_n = int(grp["participated"].sum())
            placed_n = int(grp["placed"].sum())
            cohorts.append(
                {
                    "cohort_label": f"{int(gy) if gy else 'Unknown'} - {dept}",
                    "graduation_year": int(gy) if gy else None,
                    "department": dept,
                    "total_students": total_n,
                    "participating_students": part_n,
                    "unique_placed_students": placed_n,
                    "placement_rate_of_total_pct": round((placed_n / total_n) * 100.0, 2) if total_n else None,
                    "placement_rate_of_participating_pct": round((placed_n / part_n) * 100.0, 2) if part_n else None,
                    "denominator_note": "Distinct students counted once regardless of multiple offers.",
                }
            )
        cohorts.sort(key=lambda c: ((c["graduation_year"] or 0), c["department"]))

    total_n = len(students)
    distributions = {
        "cgpa_normalized": _numeric_summary(df["cgpa_normalized"], total_n, [0, 4, 6, 7, 8, 9, 10.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 4, 6, 7, 8, 9, 10.1]),
        "profile_completeness_pct": _numeric_summary(df["profile_completeness_pct"], total_n, [0, 25, 50, 75, 100.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 25, 50, 75, 100.1]),
        "aptitude_pct": _numeric_summary(df["aptitude_pct"], total_n, [0, 40, 60, 80, 100.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 40, 60, 80, 100.1]),
        "coding_pct": _numeric_summary(df["coding_pct"], total_n, [0, 40, 60, 80, 100.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 40, 60, 80, 100.1]),
        "interview_pct": _numeric_summary(df["interview_pct"], total_n, [0, 40, 60, 80, 100.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 40, 60, 80, 100.1]),
        "learning_progress_pct": _numeric_summary(df["learning_progress_pct"], total_n, [0, 25, 50, 75, 100.1])
        if not df.empty
        else _numeric_summary(pd.Series(dtype=float), 0, [0, 25, 50, 75, 100.1]),
    }

    # Monthly historical trend series
    monthly_counts: dict[str, dict[str, int]] = {}
    for d in drives:
        dt = _naive_utc(d.created_at)
        if dt:
            m = dt.strftime("%Y-%m")
            bucket = monthly_counts.setdefault(m, {"month": m, "drives": 0, "applications": 0, "offers": 0})
            bucket["drives"] += 1
    for a in non_withdrawn_apps:
        dt = _naive_utc(a.applied_at)
        if dt:
            m = dt.strftime("%Y-%m")
            bucket = monthly_counts.setdefault(m, {"month": m, "drives": 0, "applications": 0, "offers": 0})
            bucket["applications"] += 1
    for o in released_offers:
        dt = _naive_utc(o.offer_date) or _naive_utc(o.created_at)
        if dt:
            m = dt.strftime("%Y-%m")
            bucket = monthly_counts.setdefault(m, {"month": m, "drives": 0, "applications": 0, "offers": 0})
            bucket["offers"] += 1
    monthly_series = sorted(monthly_counts.values(), key=lambda x: x["month"])

    # Company & Role demand breakdown
    company_role_stats: dict[tuple[str, str], dict[str, Any]] = {}
    drive_lookup = {d.id: d for d in drives}
    for d in drives:
        key = (d.company_name, d.role_title)
        row = company_role_stats.setdefault(
            key,
            {
                "company_name": d.company_name,
                "role_title": d.role_title,
                "drives_count": 0,
                "openings_total": 0,
                "applications_count": 0,
                "offers_count": 0,
            },
        )
        row["drives_count"] += 1
        row["openings_total"] += int(d.openings_count or 0)
    for a in non_withdrawn_apps:
        d = drive_lookup.get(a.drive_id)
        if d:
            company_role_stats[(d.company_name, d.role_title)]["applications_count"] += 1
    for o in released_offers:
        d = drive_lookup.get(o.drive_id)
        if d:
            company_role_stats[(d.company_name, d.role_title)]["offers_count"] += 1
    demand_breakdown = sorted(
        company_role_stats.values(),
        key=lambda x: (x["applications_count"], x["drives_count"]),
        reverse=True,
    )

    drive_dates = [_naive_utc(d.created_at) for d in drives if d.created_at]
    date_range_str = (
        f"{min(drive_dates).strftime('%Y-%m-%d')} to {max(drive_dates).strftime('%Y-%m-%d')}"
        if drive_dates
        else "No non-mock historical drives recorded"
    )

    return {
        "data_layer": "HISTORICAL_ACTUALS",
        "include_synthetic_demo": include_synthetic_demo,
        "excluded_synthetic_demo_students": excluded_synthetic,
        "sample_size_students": len(students),
        "date_range": date_range_str,
        "funnel": funnel,
        "cohorts": cohorts,
        "distributions": distributions,
        "monthly_trend": monthly_series,
        "company_role_demand": demand_breakdown,
        "interpretation_note": "Historical figures summarize observed database records only. Observed associations do not establish causation.",
    }


def compute_skill_outcome_relationships(
    db: Session,
    *,
    institution_id: str,
    include_synthetic_demo: bool = False,
) -> dict[str, Any]:
    """Evaluate descriptive skill-to-placement outcome correlations across settled students."""
    students = (
        db.query(User)
        .filter(
            User.institution_id == institution_id,
            User.role == UserRole.STUDENT.value,
            User.is_active.is_(True),
        )
        .all()
    )
    if not include_synthetic_demo:
        students = [s for s in students if not s.is_synthetic_demo]
    student_ids = [s.id for s in students]

    drives = (
        db.query(PlacementDrive)
        .filter(
            PlacementDrive.institution_id == institution_id,
            PlacementDrive.drive_status.in_(list(SETTLED_DRIVE_STATUSES)),
        )
        .all()
    )
    settled_drive_ids = {d.id for d in drives}
    apps = (
        db.query(StudentApplication)
        .filter(
            StudentApplication.institution_id == institution_id,
            StudentApplication.student_id.in_(student_ids) if student_ids else False,
            StudentApplication.status != "WITHDRAWN",
        )
        .all()
        if student_ids
        else []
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

    settled_outcomes: dict[str, int] = {}
    offer_stus = {
        o.student_id
        for o in offers
        if o.offer_status in POSITIVE_OFFER_STATUSES and o.drive_id in settled_drive_ids
    }
    for sid in student_ids:
        stu_apps = [a for a in apps if a.student_id == sid and a.drive_id in settled_drive_ids]
        if sid in offer_stus or any(a.status in POSITIVE_APPLICATION_STATUSES for a in stu_apps):
            settled_outcomes[sid] = 1
        elif stu_apps:
            settled_outcomes[sid] = 0

    if len(settled_outcomes) < 5:
        return {
            "status": "INSUFFICIENT_DATA",
            "sample_size": len(settled_outcomes),
            "relationships": [],
            "message": f"Only {len(settled_outcomes)} settled non-demo student outcomes available. At least 5 settled records are needed to compute skill-outcome correlations.",
            "statistical_caveat": "Correlation does not imply causation.",
        }

    skill_rows = (
        db.query(StudentSkill, Skill.canonical_name)
        .join(Skill, Skill.id == StudentSkill.skill_id)
        .filter(
            StudentSkill.institution_id == institution_id,
            StudentSkill.student_id.in_(list(settled_outcomes.keys())),
            StudentSkill.is_active.is_(True),
        )
        .all()
    )
    by_skill: dict[str, set[str]] = {}
    for st_skill, skill_name in skill_rows:
        by_skill.setdefault(skill_name, set()).add(st_skill.student_id)

    settled_ids = list(settled_outcomes.keys())
    y = np.array([settled_outcomes[sid] for sid in settled_ids], dtype=float)
    y_std = float(np.std(y))

    relationships: list[dict[str, Any]] = []
    for skill_name, holders in by_skill.items():
        if len(holders) < 2 or len(holders) == len(settled_ids):
            continue
        x = np.array([1.0 if sid in holders else 0.0 for sid in settled_ids], dtype=float)
        x_std = float(np.std(x))
        corr = (
            float(np.corrcoef(x, y)[0, 1]) if x_std > 0 and y_std > 0 else 0.0
        )
        with_placed = sum(settled_outcomes[sid] for sid in holders)
        without_ids = [sid for sid in settled_ids if sid not in holders]
        without_placed = sum(settled_outcomes[sid] for sid in without_ids)
        relationships.append(
            {
                "skill_name": skill_name,
                "sample_size": len(settled_ids),
                "students_with_skill": len(holders),
                "placed_with_skill": with_placed,
                "placement_rate_with_skill_pct": round((with_placed / len(holders)) * 100.0, 2),
                "placement_rate_without_skill_pct": round((without_placed / len(without_ids)) * 100.0, 2)
                if without_ids
                else None,
                "correlation": round(corr, 4),
            }
        )

    relationships.sort(key=lambda r: abs(r["correlation"]), reverse=True)
    return {
        "status": "READY",
        "sample_size": len(settled_outcomes),
        "relationships": relationships,
        "message": f"Computed skill-to-outcome associations across {len(settled_outcomes)} settled student outcomes.",
        "statistical_caveat": "Observational correlation only across historical cohort records; correlation does not imply causation.",
    }
