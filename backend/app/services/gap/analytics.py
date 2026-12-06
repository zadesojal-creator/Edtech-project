from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.gap_models import (
    IndustrySkillDemandSnapshot,
    JobDescription,
    JobRequiredSkill,
    JobRequirementVersion,
)
from app.models.skill_models import StudentAcademicDetail, StudentSkill


def compute_industry_and_cohort_analytics(
    db: Session,
    institution_id: str,
    department: str | None = None,
    graduation_year: int | None = None,
    role_category: str | None = None,
    include_cohort: bool = True,
) -> dict[str, Any]:
    """
    Compute industry skill demand and cohort supply-vs-demand gaps strictly from
    persisted JobDescriptions and StudentSkills in this institution.
    Never fabricates demand numbers or extrapolates small samples to the whole market.
    """
    jd_query = db.query(JobDescription).filter(
        JobDescription.institution_id == institution_id,
        JobDescription.is_active.is_(True),
    )
    jds = jd_query.all()
    if role_category:
        jds = [j for j in jds if j.job_role and j.job_role.role_category.lower() == role_category.lower()]

    sample_size = len(jds)
    sources_included = sorted({jd.source_type for jd in jds})
    dates = [jd.retrieved_at for jd in jds if jd.retrieved_at]
    period_start = min(dates).isoformat() if dates else None
    period_end = max(dates).isoformat() if dates else None

    skill_jd_freq: Counter[str] = Counter()
    skill_mand_freq: Counter[str] = Counter()
    skill_id_map: dict[str, str] = {}
    role_demand: dict[str, Counter[str]] = defaultdict(Counter)
    company_demand: dict[str, Counter[str]] = defaultdict(Counter)

    for jd in jds:
        ver = (
            db.query(JobRequirementVersion)
            .filter(
                JobRequirementVersion.job_description_id == jd.id,
                JobRequirementVersion.version_number == jd.current_version,
            )
            .first()
        )
        if not ver:
            continue
        reqs = db.query(JobRequiredSkill).filter(JobRequiredSkill.version_id == ver.id).all()
        role_name = jd.job_role.role_category if jd.job_role else jd.title
        comp_name = jd.company.name if jd.company else "Unspecified / Baseline"
        for r in reqs:
            sk_name = r.skill.canonical_name if r.skill else r.original_term
            skill_id_map[sk_name] = r.skill_id
            skill_jd_freq[sk_name] += 1
            if r.requirement_type == "MANDATORY":
                skill_mand_freq[sk_name] += 1
            role_demand[role_name][sk_name] += 1
            company_demand[comp_name][sk_name] += 1

    top_skills = [
        {
            "skill_name": sk,
            "skill_id": skill_id_map.get(sk),
            "jd_count": cnt,
            "demand_pct": round((cnt / sample_size) * 100.0, 1) if sample_size > 0 else 0.0,
            "mandatory_count": skill_mand_freq[sk],
        }
        for sk, cnt in skill_jd_freq.most_common(20)
    ]

    cohort_size = 0
    cohort_vs_industry: list[dict[str, Any]] = []
    frequently_missing_in_cohort: list[dict[str, Any]] = []

    if include_cohort:
        st_query = db.query(User).filter(
            User.institution_id == institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        students = st_query.all()
        if department or graduation_year:
            filtered_students = []
            for st in students:
                acad = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == st.id).first()
                st_dept = (acad.department if acad else None) or st.department or ""
                st_grad = (acad.graduation_year if acad else None) or st.graduation_year
                if department and department.lower() not in st_dept.lower():
                    continue
                if graduation_year and st_grad != graduation_year:
                    continue
                filtered_students.append(st)
            students = filtered_students

        cohort_size = len(students)
        student_ids = [s.id for s in students]

        supply_counts: Counter[str] = Counter()
        evidenced_supply_counts: Counter[str] = Counter()
        if student_ids:
            active_skills = (
                db.query(StudentSkill)
                .filter(
                    StudentSkill.student_id.in_(student_ids),
                    StudentSkill.is_active.is_(True),
                )
                .all()
            )
            seen_per_student: dict[str, set[str]] = defaultdict(set)
            seen_ev_per_student: dict[str, set[str]] = defaultdict(set)
            for ss in active_skills:
                sk_name = ss.skill.canonical_name if ss.skill else ss.skill_id
                seen_per_student[sk_name].add(ss.student_id)
                if ss.proficiency_level != "INSUFFICIENT_EVIDENCE":
                    seen_ev_per_student[sk_name].add(ss.student_id)
            for sk_name, sset in seen_per_student.items():
                supply_counts[sk_name] = len(sset)
            for sk_name, sset in seen_ev_per_student.items():
                evidenced_supply_counts[sk_name] = len(sset)

        for item in top_skills[:12]:
            sk = item["skill_name"]
            dem_pct = item["demand_pct"]
            sup_cnt = supply_counts.get(sk, 0)
            ev_sup_cnt = evidenced_supply_counts.get(sk, 0)
            sup_pct = round((sup_cnt / cohort_size) * 100.0, 1) if cohort_size > 0 else 0.0
            ev_sup_pct = round((ev_sup_cnt / cohort_size) * 100.0, 1) if cohort_size > 0 else 0.0
            gap_pct = round(max(0.0, dem_pct - ev_sup_pct), 1)
            row = {
                "skill_name": sk,
                "industry_demand_pct": dem_pct,
                "cohort_declared_or_detected_pct": sup_pct,
                "cohort_evidenced_pct": ev_sup_pct,
                "cohort_gap_pct": gap_pct,
                "students_missing_count": max(0, cohort_size - ev_sup_cnt),
            }
            cohort_vs_industry.append(row)
            if gap_pct > 0:
                frequently_missing_in_cohort.append(row)

        frequently_missing_in_cohort.sort(key=lambda x: x["cohort_gap_pct"], reverse=True)

    if sample_size == 0:
        caveat = "No job descriptions have been ingested yet in this institution workspace."
    elif sample_size < 10:
        caveat = (
            f"Small sample size ({sample_size} job description(s)): metrics reflect only ingested JDs "
            "and maintained baselines in this workspace, not the entire labor market."
        )
    else:
        caveat = f"Computed from {sample_size} persisted job descriptions in this institution workspace."

    role_breakdown_dict = {k: dict(v.most_common(10)) for k, v in role_demand.items()}
    company_breakdown_dict = {k: dict(v.most_common(10)) for k, v in company_demand.items()}

    snapshot = IndustrySkillDemandSnapshot(
        institution_id=institution_id,
        job_role_filter=role_category,
        sample_size=sample_size,
        sources_included=sources_included,
        collection_period_start=period_start,
        collection_period_end=period_end,
        top_skills=top_skills,
        role_demand_breakdown=role_breakdown_dict,
        company_demand_breakdown=company_breakdown_dict,
        cohort_vs_industry=cohort_vs_industry,
        caveat_notice=caveat,
        computed_at=datetime.now(timezone.utc),
    )
    db.add(snapshot)
    db.commit()

    return {
        "snapshot_id": snapshot.id,
        "sample_size": sample_size,
        "cohort_size": cohort_size,
        "sources_included": sources_included,
        "collection_period": {"start": period_start, "end": period_end},
        "caveat_notice": caveat,
        "top_skills": top_skills,
        "role_demand_breakdown": role_breakdown_dict,
        "company_demand_breakdown": company_breakdown_dict,
        "cohort_vs_industry": cohort_vs_industry,
        "frequently_missing_in_cohort": frequently_missing_in_cohort,
    }
