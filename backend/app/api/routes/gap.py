from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.entities import User, VerificationAuditLog
from app.models.gap_models import (
    JobDescription,
    JobRequiredSkill,
    JobRequirementVersion,
    JobRole,
    SkillGapAnalysis,
    SkillGapAnalysisHistory,
    StudentRoleTarget,
)
from app.schemas.gap import (
    CompareRolesRequest,
    ImportStandardRequest,
    JobDescriptionCreateRequest,
    RoleTargetCreateRequest,
)
from app.services.gap.analytics import compute_industry_and_cohort_analytics
from app.services.gap.analyzer import run_gap_analysis_for_student, serialize_gap_analysis
from app.services.gap.jd_parser import (
    JobIngestionError,
    fetch_jd_from_career_url,
    persist_job_description_with_requirements,
)
from app.services.gap.taxonomy import OCCUPATIONAL_STANDARDS, ensure_taxonomy_mappings_seeded
from app.services.learning_path_service import generate_and_persist_learning_path

router = APIRouter(prefix="/api/gap", tags=["skill-gap"])


def _serialize_jd(db: Session, jd: JobDescription) -> dict:
    ver = (
        db.query(JobRequirementVersion)
        .filter(
            JobRequirementVersion.job_description_id == jd.id,
            JobRequirementVersion.version_number == jd.current_version,
        )
        .first()
    )
    reqs = (
        db.query(JobRequiredSkill)
        .filter(JobRequiredSkill.version_id == ver.id)
        .all()
        if ver
        else []
    )
    return {
        "id": jd.id,
        "title": jd.title,
        "company_name": jd.company.name if jd.company else None,
        "job_role_id": jd.job_role_id,
        "role_category": jd.job_role.role_category if jd.job_role else None,
        "esco_code": jd.job_role.esco_code if jd.job_role else None,
        "onet_soc_code": jd.job_role.onet_soc_code if jd.job_role else None,
        "nsqf_level": jd.job_role.nsqf_level if jd.job_role else None,
        "source_type": jd.source_type,
        "source_url": jd.source_url,
        "source_reliability": jd.source_reliability,
        "experience_requirements": jd.experience_requirements,
        "education_requirements": jd.education_requirements,
        "mandatory_weight": jd.mandatory_weight,
        "preferred_weight": jd.preferred_weight,
        "confidence_factor_enabled": jd.confidence_factor_enabled,
        "current_version": jd.current_version,
        "retrieved_at": jd.retrieved_at.isoformat() if jd.retrieved_at else None,
        "updated_at": jd.updated_at.isoformat() if jd.updated_at else None,
        "required_skills_count": len(reqs),
        "required_skills": [
            {
                "id": r.id,
                "skill_id": r.skill_id,
                "skill_name": r.skill.canonical_name if r.skill else r.original_term,
                "original_term": r.original_term,
                "requirement_type": r.requirement_type,
                "minimum_proficiency_level": r.minimum_proficiency_level,
                "minimum_proficiency_label": r.minimum_proficiency_label,
                "extraction_rationale": r.extraction_rationale,
            }
            for r in reqs
        ],
    }


@router.get("/roles")
def list_job_roles_and_standards(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    ensure_taxonomy_mappings_seeded(db)
    db.commit()
    roles = (
        db.query(JobRole)
        .filter(JobRole.institution_id == current_user.institution_id)
        .order_by(JobRole.title.asc())
        .all()
    )
    return {
        "roles": [
            {
                "id": r.id,
                "title": r.title,
                "slug": r.slug,
                "role_category": r.role_category,
                "esco_code": r.esco_code,
                "onet_soc_code": r.onet_soc_code,
                "nsqf_level": r.nsqf_level,
            }
            for r in roles
        ],
        "occupational_standards": OCCUPATIONAL_STANDARDS,
    }


@router.get("/jobs")
def list_job_descriptions(
    search: str | None = Query(default=None),
    role_category: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    query = db.query(JobDescription).filter(
        JobDescription.institution_id == current_user.institution_id,
        JobDescription.is_active.is_(True),
    )
    rows = query.order_by(JobDescription.updated_at.desc()).all()
    out = []
    for jd in rows:
        if role_category and (not jd.job_role or jd.job_role.role_category.lower() != role_category.lower()):
            continue
        if search:
            q = search.strip().lower()
            comp = jd.company.name.lower() if jd.company else ""
            if q not in jd.title.lower() and q not in comp and q not in jd.raw_description.lower():
                continue
        out.append(_serialize_jd(db, jd))
    return {"jobs": out, "count": len(out)}


@router.get("/jobs/{jd_id}")
def get_job_description_detail(
    jd_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    jd = db.query(JobDescription).filter(JobDescription.id == jd_id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found.")
    enforce_tenant_isolation(current_user.institution_id, jd.institution_id)
    data = _serialize_jd(db, jd)
    data["raw_description"] = jd.raw_description
    return data


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
async def submit_job_description(
    payload: JobDescriptionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    raw_text = payload.raw_description
    source_url = payload.source_url
    source_type = payload.source_type

    if not raw_text and source_url:
        try:
            source_url, raw_text = await fetch_jd_from_career_url(source_url)
            source_type = source_type or "CAREER_PAGE_URL"
        except JobIngestionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif not raw_text:
        raise HTTPException(
            status_code=400,
            detail="Provide either raw_description text or an accessible career-page source_url.",
        )

    if not source_type:
        source_type = (
            "RECRUITER_SUBMITTED"
            if current_user.role == "recruiter"
            else ("ADMIN_SUBMITTED" if current_user.role == "tnp_admin" else "STUDENT_SUBMITTED_JD")
        )

    reliability = "HIGH" if current_user.role in ("recruiter", "tnp_admin") else "MEDIUM"
    try:
        jd, ver, reqs, warnings = persist_job_description_with_requirements(
            db=db,
            actor=current_user,
            title=payload.title,
            role_category=payload.role_category,
            raw_description=raw_text,
            company_name=payload.company_name,
            source_type=source_type,
            source_url=source_url,
            source_reliability=reliability,
            mandatory_weight=payload.mandatory_weight,
            preferred_weight=payload.preferred_weight,
            confidence_factor_enabled=payload.confidence_factor_enabled,
        )
    except JobIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="JOB_DESCRIPTION_INGESTED",
            entity_type="job_description",
            entity_id=jd.id,
            new_state={"title": jd.title, "version": ver.version_number, "skills_extracted": len(reqs)},
            reason="Ingested job description and extracted normalized skill requirements.",
        )
    )
    db.commit()
    res = _serialize_jd(db, jd)
    res["injection_warnings"] = warnings
    return res


@router.post("/jobs/import-standard", status_code=status.HTTP_201_CREATED)
def import_occupational_standard(
    payload: ImportStandardRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin", "recruiter")),
):
    std = next((s for s in OCCUPATIONAL_STANDARDS if s["standard_id"] == payload.standard_id), None)
    if not std:
        raise HTTPException(status_code=404, detail="Occupational standard ID not found.")

    jd, _, _, _ = persist_job_description_with_requirements(
        db=db,
        actor=current_user,
        title=std["title"],
        role_category=std["role_category"],
        raw_description=std["description_text"],
        company_name="ESCO / O*NET Occupational Standard",
        source_type="OCCUPATIONAL_DATASET",
        source_url=std["source_url"],
        source_reliability="MEDIUM",
        esco_code=std["esco_code"],
        onet_soc_code=std["onet_soc_code"],
        nsqf_level=std["nsqf_level"],
    )
    db.commit()
    return _serialize_jd(db, jd)


@router.put("/jobs/{jd_id}")
def update_job_description(
    jd_id: str,
    payload: JobDescriptionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    if not payload.raw_description:
        raise HTTPException(status_code=400, detail="raw_description is required when updating requirements.")
    try:
        jd, ver, reqs, warnings = persist_job_description_with_requirements(
            db=db,
            actor=current_user,
            title=payload.title,
            role_category=payload.role_category,
            raw_description=payload.raw_description,
            company_name=payload.company_name,
            mandatory_weight=payload.mandatory_weight,
            preferred_weight=payload.preferred_weight,
            confidence_factor_enabled=payload.confidence_factor_enabled,
            existing_jd_id=jd_id,
        )
    except JobIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="JOB_REQUIREMENTS_UPDATED",
            entity_type="job_description",
            entity_id=jd.id,
            new_state={"version": ver.version_number, "skills_extracted": len(reqs)},
            reason="Updated job description and incremented requirement version.",
        )
    )
    db.commit()
    res = _serialize_jd(db, jd)
    res["injection_warnings"] = warnings
    return res


@router.get("/targets")
def list_target_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rows = (
        db.query(StudentRoleTarget)
        .filter(
            StudentRoleTarget.student_id == current_user.id,
            StudentRoleTarget.is_active.is_(True),
        )
        .order_by(StudentRoleTarget.priority_rank.asc())
        .all()
    )
    return {
        "targets": [
            {
                "id": t.id,
                "target_title": t.target_title,
                "job_role_id": t.job_role_id,
                "job_description_id": t.job_description_id,
                "priority_rank": t.priority_rank,
            }
            for t in rows
        ]
    }


@router.post("/targets", status_code=status.HTTP_201_CREATED)
def add_target_role(
    payload: RoleTargetCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    if payload.job_description_id:
        jd = db.query(JobDescription).filter(JobDescription.id == payload.job_description_id).first()
        if not jd:
            raise HTTPException(status_code=404, detail="Job description not found.")
        enforce_tenant_isolation(current_user.institution_id, jd.institution_id)

    tgt = StudentRoleTarget(
        institution_id=current_user.institution_id,
        student_id=current_user.id,
        target_title=payload.target_title.strip(),
        job_role_id=payload.job_role_id,
        job_description_id=payload.job_description_id,
        priority_rank=payload.priority_rank,
    )
    db.add(tgt)
    db.commit()
    db.refresh(tgt)
    return {
        "id": tgt.id,
        "target_title": tgt.target_title,
        "job_role_id": tgt.job_role_id,
        "job_description_id": tgt.job_description_id,
        "priority_rank": tgt.priority_rank,
    }


@router.delete("/targets/{target_id}")
def delete_target_role(
    target_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    tgt = (
        db.query(StudentRoleTarget)
        .filter(StudentRoleTarget.id == target_id, StudentRoleTarget.student_id == current_user.id)
        .first()
    )
    if not tgt:
        raise HTTPException(status_code=404, detail="Target role not found.")
    db.delete(tgt)
    db.commit()
    return {"deleted": True}


@router.post("/analyze/{jd_id}")
def analyze_gap_for_job(
    jd_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.is_active.is_(True)).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found.")
    enforce_tenant_isolation(current_user.institution_id, jd.institution_id)
    try:
        return run_gap_analysis_for_student(db, current_user, jd)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/compare")
def compare_multiple_roles(
    payload: CompareRolesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    comparisons = []
    for jd_id in payload.job_description_ids:
        jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.is_active.is_(True)).first()
        if not jd:
            continue
        enforce_tenant_isolation(current_user.institution_id, jd.institution_id)
        comparisons.append(run_gap_analysis_for_student(db, current_user, jd))

    if not comparisons:
        raise HTTPException(status_code=404, detail="No valid job descriptions found to compare.")
    return {"comparisons": comparisons, "count": len(comparisons)}


@router.get("/latest")
def get_latest_gap_analyses(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rows = (
        db.query(SkillGapAnalysis)
        .filter(
            SkillGapAnalysis.student_id == current_user.id,
            SkillGapAnalysis.is_latest.is_(True),
        )
        .order_by(SkillGapAnalysis.analyzed_at.desc())
        .all()
    )
    return {"analyses": [serialize_gap_analysis(db, a) for a in rows]}


@router.get("/analyses/{analysis_id}")
def get_single_gap_analysis(
    analysis_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Gap analysis report not found.")
    enforce_tenant_isolation(current_user.institution_id, analysis.institution_id)
    if current_user.role == "student" and analysis.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's gap analysis.")
    return serialize_gap_analysis(db, analysis)


@router.get("/history")
def get_gap_analysis_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rows = (
        db.query(SkillGapAnalysisHistory)
        .filter(SkillGapAnalysisHistory.student_id == current_user.id)
        .order_by(SkillGapAnalysisHistory.recorded_at.desc())
        .limit(50)
        .all()
    )
    return {
        "history": [
            {
                "id": h.id,
                "analysis_id": h.analysis_id,
                "job_description_id": h.job_description_id,
                "role_match_score": h.role_match_score,
                "mandatory_coverage_pct": h.mandatory_coverage_pct,
                "preferred_coverage_pct": h.preferred_coverage_pct,
                "snapshot": h.snapshot,
                "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
            }
            for h in rows
        ]
    }


@router.post("/analyses/{analysis_id}/learning-path")
async def send_gap_to_learning_path_agent(
    analysis_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Gap analysis not found.")
    enforce_tenant_isolation(current_user.institution_id, analysis.institution_id)
    if analysis.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    return await generate_and_persist_learning_path(db, current_user, analysis)


@router.get("/analytics/industry-demand")
def get_industry_demand_and_cohort_gaps(
    department: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    role_category: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "student")),
):
    # Cohort-wide student statistics are restricted to T&P Admins
    include_cohort = current_user.role == "tnp_admin"
    return compute_industry_and_cohort_analytics(
        db=db,
        institution_id=current_user.institution_id,
        department=department if include_cohort else None,
        graduation_year=graduation_year if include_cohort else None,
        role_category=role_category,
        include_cohort=include_cohort,
    )
