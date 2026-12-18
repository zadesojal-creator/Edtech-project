from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, get_current_user, require_roles
from app.core.ssrf import UnsafeURLError, validate_and_normalize_url
from app.models.drive_management_models import CompanyRecruiterMembership
from app.models.entities import User
from app.models.gap_models import Company
from app.models.industry_models import (
    IndustryCollectionJob,
    IndustryDataSource,
    IndustryJobPosting,
    IndustryJobPostingVersion,
    IndustryJobSkill,
    IndustryLearningRecommendation,
    IndustryRoleRequirementProfile,
    IndustrySkillAlias,
    IndustrySkillReviewItem,
)
from app.models.skill_models import Skill
from app.schemas.industry import (
    IndustryCollectionRunRequest,
    IndustryJobSubmitRequest,
    IndustryReviewDecisionRequest,
    IndustrySourceCreateRequest,
    IndustrySourceUpdateRequest,
    LearningRecommendationReviewRequest,
    RoleProfileApprovalRequest,
    SkillMappingPatchRequest,
)
from app.services.gap.jd_parser import JobIngestionError, fetch_jd_from_career_url
from app.services.industry.adapters import (
    ensure_default_sources,
    get_source_adapter,
)
from app.services.industry.analytics_service import (
    compute_and_store_skill_trends,
    compute_industry_data_quality,
    compute_skill_demand_analytics,
    list_role_profiles,
    refresh_role_requirement_profiles,
)
from app.services.industry.extractor import (
    extract_industry_skills_and_metadata,
    persist_industry_posting,
    validate_and_extract_jd_document,
)
from app.services.industry.integration_service import (
    approve_role_profile_for_gap_agent,
    refresh_learning_recommendations,
    resolve_review_item,
    run_bounded_collection,
    serialize_collection_job,
    serialize_learning_recommendation,
)
from app.services.recruiter.portal_service import assert_recruiter_company_access
from app.services.tnp.dashboard_service import log_tnp_activity

router = APIRouter(prefix="/api/industry", tags=["industry-skill-demand"])


def _serialize_source(src: IndustryDataSource) -> dict:
    adapter = get_source_adapter(src)
    return {
        "id": src.id,
        "name": src.name,
        "adapter_type": src.adapter_type,
        "endpoint_url": src.endpoint_url,
        "api_provider": src.api_provider,
        "credentials_env_prefix": src.credentials_env_prefix,
        "terms_notes": src.terms_notes,
        "rate_limit_rpm": src.rate_limit_rpm,
        "source_reliability": src.source_reliability,
        "is_enabled": src.is_enabled,
        "health_status": src.health_status,
        "last_error": src.last_error,
        "last_collected_at": src.last_collected_at.isoformat() if src.last_collected_at else None,
        "freshness": adapter.check_freshness(),
        "created_at": src.created_at.isoformat() if src.created_at else None,
    }


def _serialize_posting_summary(p: IndustryJobPosting, skills_count: int | None = None) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "company_id": p.company_id,
        "company_name": p.company_name,
        "role_name": p.role_name,
        "industry": p.industry,
        "location": p.location,
        "experience_level": p.experience_level,
        "experience_text": p.experience_text,
        "education_text": p.education_text,
        "source_type": p.source_type,
        "source_url": p.source_url,
        "source_reliability": p.source_reliability,
        "language": p.language,
        "extraction_confidence": p.extraction_confidence,
        "current_version": p.current_version,
        "approval_status": p.approval_status,
        "posting_status": p.posting_status,
        "is_active": p.is_active,
        "skills_count": skills_count,
        "posted_at": p.posted_at.isoformat() if p.posted_at else None,
        "expires_at": p.expires_at.isoformat() if p.expires_at else None,
        "collected_at": p.collected_at.isoformat() if p.collected_at else None,
    }


def _serialize_job_skill(js: IndustryJobSkill) -> dict:
    return {
        "id": js.id,
        "posting_id": js.posting_id,
        "skill_id": js.skill_id,
        "original_text": js.original_text,
        "canonical_name": js.canonical_name_candidate,
        "category_slug": js.category_slug,
        "is_soft_skill": js.is_soft_skill,
        "requirement_type": js.requirement_type,
        "explicit_proficiency": js.explicit_proficiency,
        "extraction_method": js.extraction_method,
        "confidence": js.confidence,
        "mapping_confidence": js.mapping_confidence,
        "evidence_snippet": js.evidence_snippet,
        "review_status": js.review_status,
    }


def _enforce_recruiter_company(db: Session, user: User, company_id: Optional[str]) -> None:
    try:
        assert_recruiter_company_access(db, user, company_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _authorize_company_for_user(db: Session, user: User, company_id: Optional[str]) -> Optional[Company]:
    if company_id is None:
        return None
    comp = db.query(Company).filter(Company.id == company_id).first()
    if comp is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    enforce_tenant_isolation(user.institution_id, comp.institution_id)
    if user.role == "recruiter":
        _enforce_recruiter_company(db, user, company_id)
    return comp


# ─────────────────────── 1. DATA SOURCES ───────────────────────


@router.get("/sources")
def list_sources(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    sources = ensure_default_sources(db, current_user.institution_id)
    return [_serialize_source(s) for s in sources]


@router.post("/sources", status_code=201)
def create_source(
    payload: IndustrySourceCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    norm_url = None
    if payload.endpoint_url:
        try:
            norm_url = validate_and_normalize_url(payload.endpoint_url, resolve_dns=False)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=f"Unsafe source URL rejected (SSRF guard): {exc}") from exc

    src = IndustryDataSource(
        institution_id=current_user.institution_id,
        name=payload.name.strip(),
        adapter_type=payload.adapter_type,
        endpoint_url=norm_url,
        api_provider=payload.api_provider,
        credentials_env_prefix=payload.credentials_env_prefix,
        terms_notes=payload.terms_notes,
        rate_limit_rpm=payload.rate_limit_rpm,
        source_reliability=payload.source_reliability,
        is_enabled=payload.is_enabled,
        health_status="UNKNOWN" if payload.is_enabled else "DISABLED",
        created_by_user_id=current_user.id,
    )
    adapter = get_source_adapter(src)
    ok, msg = adapter.validate_source()
    if not ok:
        src.health_status = "BLOCKED" if "BLOCKED" in msg else "DEGRADED"
        src.last_error = msg
    else:
        src.health_status = "HEALTHY" if src.is_enabled else "DISABLED"

    db.add(src)
    log_tnp_activity(
        db,
        admin=current_user,
        action="CREATED_INDUSTRY_DATA_SOURCE",
        entity_type="industry_data_source",
        entity_id=src.id,
        new_value={"name": src.name, "adapter_type": src.adapter_type, "health": src.health_status},
    )
    db.commit()
    db.refresh(src)
    return _serialize_source(src)


@router.patch("/sources/{source_id}")
def update_source(
    source_id: str,
    payload: IndustrySourceUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    src = db.query(IndustryDataSource).filter(IndustryDataSource.id == source_id).first()
    if src is None:
        raise HTTPException(status_code=404, detail="Data source not found.")
    enforce_tenant_isolation(current_user.institution_id, src.institution_id)

    if payload.name is not None:
        src.name = payload.name.strip()
    if payload.endpoint_url is not None:
        try:
            src.endpoint_url = validate_and_normalize_url(payload.endpoint_url, resolve_dns=False)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=f"Unsafe source URL rejected: {exc}") from exc
    if payload.terms_notes is not None:
        src.terms_notes = payload.terms_notes
    if payload.rate_limit_rpm is not None:
        src.rate_limit_rpm = payload.rate_limit_rpm
    if payload.is_enabled is not None:
        src.is_enabled = payload.is_enabled
        if not src.is_enabled:
            src.health_status = "DISABLED"
        else:
            ok, msg = get_source_adapter(src).validate_source()
            src.health_status = "HEALTHY" if ok else ("BLOCKED" if "BLOCKED" in msg else "DEGRADED")
            src.last_error = None if ok else msg

    db.commit()
    db.refresh(src)
    return _serialize_source(src)


@router.get("/sources/health")
def get_sources_health(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    sources = ensure_default_sources(db, current_user.institution_id)
    return {
        "total_sources": len(sources),
        "healthy_count": sum(1 for s in sources if s.health_status == "HEALTHY"),
        "blocked_or_degraded_count": sum(1 for s in sources if s.health_status in {"BLOCKED", "DEGRADED"}),
        "sources": [_serialize_source(s) for s in sources],
    }


# ─────────────────────── 2. COLLECTION JOBS ───────────────────────


@router.post("/collection/run")
async def trigger_collection_run(
    payload: IndustryCollectionRunRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return await run_bounded_collection(
        db,
        institution_id=current_user.institution_id,
        actor_user=current_user,
        source_id=payload.source_id if payload else None,
    )


@router.get("/collection/jobs")
def list_collection_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    jobs = (
        db.query(IndustryCollectionJob)
        .filter(IndustryCollectionJob.institution_id == current_user.institution_id)
        .order_by(IndustryCollectionJob.started_at.desc())
        .limit(limit)
        .all()
    )
    return [serialize_collection_job(db, j) for j in jobs]


@router.get("/collection/jobs/{job_id}")
def get_collection_job(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    job = db.query(IndustryCollectionJob).filter(IndustryCollectionJob.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Collection job not found.")
    enforce_tenant_isolation(current_user.institution_id, job.institution_id)
    return serialize_collection_job(db, job)


# ─────────────────────── 3. JOB POSTINGS & PROCESSING ───────────────────────


@router.get("/jobs")
def list_industry_jobs(
    company: str | None = Query(default=None),
    role: str | None = Query(default=None),
    location: str | None = Query(default=None),
    experience_level: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(IndustryJobPosting).filter(
        IndustryJobPosting.institution_id == current_user.institution_id
    )
    if current_user.role == "student":
        q = q.filter(IndustryJobPosting.approval_status == "APPROVED", IndustryJobPosting.is_active.is_(True))
    elif current_user.role == "recruiter":
        comp_ids = [
            m.company_id
            for m in db.query(CompanyRecruiterMembership)
            .filter(CompanyRecruiterMembership.user_id == current_user.id)
            .all()
        ]
        if comp_ids:
            q = q.filter(IndustryJobPosting.company_id.in_(comp_ids))
        else:
            q = q.filter(IndustryJobPosting.submitted_by_user_id == current_user.id)

    rows = q.order_by(IndustryJobPosting.collected_at.desc()).all()
    if company:
        rows = [r for r in rows if company.lower() in r.company_name.lower()]
    if role:
        rows = [r for r in rows if role.lower() in r.role_name.lower()]
    if location:
        rows = [r for r in rows if r.location and location.lower() in r.location.lower()]
    if experience_level:
        rows = [r for r in rows if r.experience_level == experience_level]
    if source_type:
        rows = [r for r in rows if r.source_type == source_type]

    sliced = rows[offset : offset + limit]
    out = []
    for p in sliced:
        cnt = db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == p.id).count()
        out.append(_serialize_posting_summary(p, skills_count=cnt))
    return {"total": len(rows), "limit": limit, "offset": offset, "items": out}


@router.get("/jobs/{job_id}")
def get_industry_job_detail(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    p = db.query(IndustryJobPosting).filter(IndustryJobPosting.id == job_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Job posting not found.")
    enforce_tenant_isolation(current_user.institution_id, p.institution_id)
    if current_user.role == "recruiter":
        if p.company_id:
            _enforce_recruiter_company(db, current_user, p.company_id)
        elif p.submitted_by_user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized for this company posting.")
    elif current_user.role == "student" and p.approval_status != "APPROVED":
        raise HTTPException(status_code=403, detail="Posting not approved for student viewing.")

    skills = db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == p.id).all()
    versions = (
        db.query(IndustryJobPostingVersion)
        .filter(IndustryJobPostingVersion.posting_id == p.id)
        .order_by(IndustryJobPostingVersion.version_number.desc())
        .all()
    )
    data = _serialize_posting_summary(p, skills_count=len(skills))
    data["cleaned_text"] = p.cleaned_text
    data["requirements"] = [_serialize_job_skill(s) for s in skills]
    data["versions"] = [
        {
            "version_number": v.version_number,
            "extraction_summary": v.extraction_summary,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        }
        for v in versions
    ]
    return data


@router.post("/jobs/upload", status_code=201)
async def upload_industry_job_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    company_name: str = Form(...),
    role_name: Optional[str] = Form(default=None),
    location: Optional[str] = Form(default=None),
    industry: Optional[str] = Form(default=None),
    company_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    comp = _authorize_company_for_user(db, current_user, company_id)
    max_bytes = 5_242_880
    raw_bytes = await file.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=400, detail="Job description file exceeds 5 MB limit.")
    try:
        raw_text = validate_and_extract_jd_document(file.filename or "", file.content_type, raw_bytes)
    except JobIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    resolved_comp_name = comp.name if comp else company_name.strip()
    try:
        posting, created = persist_industry_posting(
            db,
            institution_id=current_user.institution_id,
            title=title,
            company_name=resolved_comp_name,
            role_name=role_name or title,
            raw_text=raw_text,
            source_type="MANUAL_DOCUMENT_UPLOAD",
            company_id=comp.id if comp else None,
            industry=industry or (comp.industry if comp else None),
            location=location or (comp.location if comp else None),
            submitted_by_user_id=current_user.id,
            submitted_by_role=current_user.role,
            approval_status="APPROVED" if current_user.role == "tnp_admin" else "PENDING_REVIEW",
        )
    except JobIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()
    refresh_role_requirement_profiles(db, institution_id=current_user.institution_id)
    skills = db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == posting.id).all()
    return {
        "created_new": created,
        "posting": _serialize_posting_summary(posting, skills_count=len(skills)),
        "requirements": [_serialize_job_skill(s) for s in skills],
    }


@router.post("/jobs/submit", status_code=201)
async def submit_industry_job(
    payload: IndustryJobSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    comp = _authorize_company_for_user(db, current_user, payload.company_id)
    if current_user.role == "recruiter" and comp is None:
        # Resolve recruiter's active company cleanly if company_id omitted
        mem = (
            db.query(CompanyRecruiterMembership)
            .filter(CompanyRecruiterMembership.user_id == current_user.id)
            .first()
        )
        if mem is None:
            raise HTTPException(status_code=403, detail="Recruiter has no authorized company association.")
        comp = db.query(Company).filter(Company.id == mem.company_id).first()

    raw_text = payload.raw_description
    source_type = "RECRUITER_SUBMITTED" if current_user.role == "recruiter" else "MANUAL_TEXT"
    norm_url = None
    if payload.source_url and not raw_text:
        try:
            norm_url, raw_text = await fetch_jd_from_career_url(payload.source_url)
            source_type = "COMPANY_CAREER_URL"
        except JobIngestionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif payload.source_url:
        try:
            norm_url = validate_and_normalize_url(payload.source_url, resolve_dns=False)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=f"Unsafe source URL rejected: {exc}") from exc

    if not raw_text:
        raise HTTPException(status_code=400, detail="Provide raw_description or a valid accessible source_url.")

    resolved_comp_name = comp.name if comp else payload.company_name.strip()
    try:
        posting, created = persist_industry_posting(
            db,
            institution_id=current_user.institution_id,
            title=payload.title,
            company_name=resolved_comp_name,
            role_name=payload.role_name or payload.title,
            raw_text=raw_text,
            source_type=source_type,
            source_url=norm_url,
            company_id=comp.id if comp else None,
            industry=payload.industry or (comp.industry if comp else None),
            location=payload.location or (comp.location if comp else None),
            experience_level_override=payload.experience_level,
            submitted_by_user_id=current_user.id,
            submitted_by_role=current_user.role,
            posted_at=payload.posted_at or datetime.now(timezone.utc),
            expires_at=payload.expires_at,
            approval_status="APPROVED",
            requirement_overrides=payload.requirement_overrides,
        )
    except JobIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if current_user.role == "tnp_admin":
        log_tnp_activity(
            db,
            admin=current_user,
            action="SUBMITTED_INDUSTRY_JOB_POSTING",
            entity_type="industry_job_posting",
            entity_id=posting.id,
            new_value={"title": posting.title, "company": posting.company_name, "created_new": created},
        )
    db.commit()
    refresh_role_requirement_profiles(db, institution_id=current_user.institution_id)
    skills = db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == posting.id).all()
    return {
        "created_new": created,
        "posting": _serialize_posting_summary(posting, skills_count=len(skills)),
        "requirements": [_serialize_job_skill(s) for s in skills],
    }


@router.post("/jobs/{job_id}/extract-skills")
def re_extract_posting_skills(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    p = db.query(IndustryJobPosting).filter(IndustryJobPosting.id == job_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Job posting not found.")
    enforce_tenant_isolation(current_user.institution_id, p.institution_id)
    if current_user.role == "recruiter" and p.company_id:
        _enforce_recruiter_company(db, current_user, p.company_id)

    parsed = extract_industry_skills_and_metadata(
        db, institution_id=p.institution_id, title=p.title, raw_text=p.raw_text
    )
    # Replace skill extractions cleanly on re-extraction
    db.query(IndustrySkillReviewItem).filter(IndustrySkillReviewItem.posting_id == p.id).delete()
    db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == p.id).delete()

    p.current_version += 1
    p.extraction_confidence = parsed["extraction_confidence"]
    db.add(
        IndustryJobPostingVersion(
            posting_id=p.id,
            version_number=p.current_version,
            cleaned_text_snapshot=parsed["cleaned_text"],
            extraction_summary={"skills_extracted": len(parsed["skills"]), "re_extracted": True},
            created_by_user_id=current_user.id,
        )
    )

    out_skills = []
    for item in parsed["skills"]:
        js = IndustryJobSkill(
            posting_id=p.id,
            institution_id=p.institution_id,
            skill_id=item["skill_id"],
            original_text=item["original_text"],
            canonical_name_candidate=item["canonical_name_candidate"],
            category_slug=item["category_slug"],
            is_soft_skill=item["is_soft_skill"],
            requirement_type=item["requirement_type"],
            explicit_proficiency=item["explicit_proficiency"],
            extraction_method=item["extraction_method"],
            confidence=item["confidence"],
            mapping_confidence=item["mapping_confidence"],
            evidence_snippet=item["evidence_snippet"],
            review_status=item["review_status"],
        )
        db.add(js)
        db.flush()
        out_skills.append(js)
        if item["review_status"] == "PENDING_REVIEW":
            db.add(
                IndustrySkillReviewItem(
                    institution_id=p.institution_id,
                    posting_id=p.id,
                    job_skill_id=js.id,
                    reason=item.get("review_reason") or "LOW_CONFIDENCE_EXTRACTION",
                    proposed_term=item["original_text"],
                    suggested_skill_id=item["skill_id"],
                    proposed_requirement_type=item["requirement_type"],
                    status="PENDING",
                )
            )
    db.commit()
    refresh_role_requirement_profiles(db, institution_id=p.institution_id)
    return {
        "posting_id": p.id,
        "version": p.current_version,
        "extraction_confidence": p.extraction_confidence,
        "requirements": [_serialize_job_skill(s) for s in out_skills],
    }


@router.get("/jobs/{job_id}/requirements")
def get_posting_requirements(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    p = db.query(IndustryJobPosting).filter(IndustryJobPosting.id == job_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Job posting not found.")
    enforce_tenant_isolation(current_user.institution_id, p.institution_id)
    if current_user.role == "recruiter" and p.company_id:
        _enforce_recruiter_company(db, current_user, p.company_id)
    skills = db.query(IndustryJobSkill).filter(IndustryJobSkill.posting_id == p.id).all()
    return {
        "posting_id": p.id,
        "title": p.title,
        "company_name": p.company_name,
        "requirements": [_serialize_job_skill(s) for s in skills],
    }


# ─────────────────────── 4. DEMAND, TRENDS, ROLES & COMPANIES ───────────────────────


@router.get("/skills/demand")
def get_skill_demand(
    category_slug: str | None = Query(default=None),
    company_name: str | None = Query(default=None),
    role_name: str | None = Query(default=None),
    industry: str | None = Query(default=None),
    location: str | None = Query(default=None),
    experience_level: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return compute_skill_demand_analytics(
        db,
        institution_id=current_user.institution_id,
        category_slug=category_slug,
        company_name=company_name,
        role_name=role_name,
        industry=industry,
        location=location,
        experience_level=experience_level,
        source_type=source_type,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/skills/trends")
def get_skill_trends(
    window_days: int = Query(default=30, ge=7, le=180),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return compute_and_store_skill_trends(
        db,
        institution_id=current_user.institution_id,
        window_days=window_days,
    )


@router.get("/skills/{skill_id}")
def get_skill_intelligence_detail(
    skill_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sk = db.query(Skill).filter(Skill.id == skill_id).first()
    if sk is None:
        raise HTTPException(status_code=404, detail="Skill not found.")

    demand = compute_skill_demand_analytics(db, institution_id=current_user.institution_id)
    entry = next((s for s in demand["skills"] if s["skill_id"] == skill_id or s["skill_name"] == sk.canonical_name), None)
    rows = (
        db.query(IndustryJobSkill, IndustryJobPosting)
        .join(IndustryJobPosting, IndustryJobPosting.id == IndustryJobSkill.posting_id)
        .filter(
            IndustryJobSkill.institution_id == current_user.institution_id,
            IndustryJobSkill.skill_id == skill_id,
            IndustryJobPosting.approval_status == "APPROVED",
        )
        .all()
    )
    return {
        "skill_id": sk.id,
        "canonical_name": sk.canonical_name,
        "demand_summary": entry,
        "evidence_postings": [
            {
                "posting_id": p.id,
                "title": p.title,
                "company_name": p.company_name,
                "role_name": p.role_name,
                "requirement_type": js.requirement_type,
                "explicit_proficiency": js.explicit_proficiency,
                "evidence_snippet": js.evidence_snippet,
            }
            for js, p in rows[:25]
        ],
    }


@router.get("/roles")
def get_industry_roles(
    refresh: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if refresh:
        return refresh_role_requirement_profiles(db, institution_id=current_user.institution_id)
    return list_role_profiles(db, institution_id=current_user.institution_id)


@router.get("/roles/{role_id}")
def get_industry_role_detail(
    role_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profiles = list_role_profiles(db, institution_id=current_user.institution_id)
    found = next((p for p in profiles if p["id"] == role_id), None)
    if found is None:
        raise HTTPException(status_code=404, detail="Role requirement profile not found.")
    return found


@router.post("/roles/{role_id}/approve")
def approve_role_for_gap(
    role_id: str,
    payload: RoleProfileApprovalRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return approve_role_profile_for_gap_agent(
        db,
        institution_id=current_user.institution_id,
        role_profile_id=role_id,
        actor_admin=current_user,
        sync_to_gap_agent=payload.sync_to_gap_agent if payload else True,
        limitations=payload.limitations if payload else None,
    )


@router.get("/companies/{company_id}/requirements")
def get_company_requirements(
    company_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    comp = _authorize_company_for_user(db, current_user, company_id)
    postings = (
        db.query(IndustryJobPosting)
        .filter(
            IndustryJobPosting.institution_id == current_user.institution_id,
            IndustryJobPosting.company_id == company_id,
        )
        .order_by(IndustryJobPosting.collected_at.desc())
        .all()
    )
    demand = compute_skill_demand_analytics(
        db,
        institution_id=current_user.institution_id,
        company_name=comp.name if comp else None,
    )
    return {
        "company_id": company_id,
        "company_name": comp.name if comp else None,
        "postings_count": len(postings),
        "postings": [_serialize_posting_summary(p) for p in postings],
        "skill_demand": demand,
    }


# ─────────────────────── 5. REVIEW QUEUE & MAPPINGS ───────────────────────


@router.get("/reviews")
def list_skill_reviews(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    q = (
        db.query(IndustrySkillReviewItem, IndustryJobPosting, IndustryJobSkill)
        .join(IndustryJobPosting, IndustryJobPosting.id == IndustrySkillReviewItem.posting_id)
        .join(IndustryJobSkill, IndustryJobSkill.id == IndustrySkillReviewItem.job_skill_id)
        .filter(IndustrySkillReviewItem.institution_id == current_user.institution_id)
    )
    if status:
        q = q.filter(IndustrySkillReviewItem.status == status)
    rows = q.order_by(IndustrySkillReviewItem.created_at.desc()).all()
    return [
        {
            "id": rev.id,
            "posting_id": p.id,
            "posting_title": p.title,
            "company_name": p.company_name,
            "job_skill_id": js.id,
            "reason": rev.reason,
            "proposed_term": rev.proposed_term,
            "suggested_skill_id": rev.suggested_skill_id,
            "proposed_requirement_type": rev.proposed_requirement_type,
            "confidence": js.confidence,
            "evidence_snippet": js.evidence_snippet,
            "status": rev.status,
            "review_note": rev.review_note,
            "created_at": rev.created_at.isoformat() if rev.created_at else None,
        }
        for rev, p, js in rows
    ]


@router.post("/reviews/{review_id}/approve")
def approve_skill_review(
    review_id: str,
    payload: IndustryReviewDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    p = payload or IndustryReviewDecisionRequest()
    return resolve_review_item(
        db,
        institution_id=current_user.institution_id,
        review_id=review_id,
        actor_admin=current_user,
        approve=True,
        target_skill_id=p.target_skill_id,
        new_canonical_name=p.new_canonical_name,
        category_slug=p.category_slug,
        requirement_type=p.requirement_type,
        create_alias=p.create_alias,
        review_note=p.review_note,
    )


@router.post("/reviews/{review_id}/reject")
def reject_skill_review(
    review_id: str,
    payload: IndustryReviewDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    p = payload or IndustryReviewDecisionRequest()
    return resolve_review_item(
        db,
        institution_id=current_user.institution_id,
        review_id=review_id,
        actor_admin=current_user,
        approve=False,
        review_note=p.review_note,
    )


@router.patch("/skills/{job_skill_id}/mapping")
def patch_job_skill_mapping(
    job_skill_id: str,
    payload: SkillMappingPatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin", "recruiter")),
):
    js = db.query(IndustryJobSkill).filter(IndustryJobSkill.id == job_skill_id).first()
    if js is None:
        raise HTTPException(status_code=404, detail="Job skill extraction record not found.")
    enforce_tenant_isolation(current_user.institution_id, js.institution_id)

    posting = db.query(IndustryJobPosting).filter(IndustryJobPosting.id == js.posting_id).first()
    if current_user.role == "recruiter" and posting:
        if posting.company_id:
            _enforce_recruiter_company(db, current_user, posting.company_id)
        elif posting.submitted_by_user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized to modify this skill mapping.")

    if payload.target_skill_id:
        sk = db.query(Skill).filter(Skill.id == payload.target_skill_id).first()
        if sk is None:
            raise HTTPException(status_code=404, detail="Target skill not found.")
        js.skill_id = sk.id
        js.canonical_name_candidate = sk.canonical_name
        js.mapping_confidence = 1.0
        if payload.create_alias and js.original_text:
            al_low = js.original_text.strip().lower()
            if (
                db.query(IndustrySkillAlias)
                .filter(
                    IndustrySkillAlias.institution_id == current_user.institution_id,
                    IndustrySkillAlias.alias_lower == al_low,
                )
                .first()
                is None
            ):
                db.add(
                    IndustrySkillAlias(
                        institution_id=current_user.institution_id,
                        alias_text=js.original_text.strip(),
                        alias_lower=al_low,
                        skill_id=sk.id,
                        created_by_user_id=current_user.id,
                    )
                )
    if payload.requirement_type:
        js.requirement_type = payload.requirement_type
    if payload.explicit_proficiency:
        js.explicit_proficiency = payload.explicit_proficiency
    js.review_status = "APPROVED" if current_user.role == "tnp_admin" else "PENDING_REVIEW"

    db.commit()
    refresh_role_requirement_profiles(db, institution_id=current_user.institution_id)
    return _serialize_job_skill(js)


# ─────────────────────── 6. DASHBOARD, QUALITY & LEARNING PATH SYNC ───────────────────────


@router.get("/dashboard")
def get_industry_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    inst_id = current_user.institution_id
    sources = ensure_default_sources(db, inst_id)
    demand = compute_skill_demand_analytics(db, institution_id=inst_id)
    quality = compute_industry_data_quality(db, institution_id=inst_id)
    trends = compute_and_store_skill_trends(db, institution_id=inst_id)
    last_job = (
        db.query(IndustryCollectionJob)
        .filter(IndustryCollectionJob.institution_id == inst_id)
        .order_by(IndustryCollectionJob.started_at.desc())
        .first()
    )
    return {
        "overview": {
            "total_postings": quality["total_postings"],
            "active_postings": quality["active_valid_postings"],
            "companies_represented": demand["companies_represented"],
            "roles_analyzed": demand["roles_represented"],
            "distinct_normalized_skills": demand["distinct_skills_count"],
            "last_successful_collection": last_job.finished_at.isoformat() if last_job and last_job.finished_at else None,
            "pending_reviews": quality["pending_human_reviews"],
        },
        "source_health": {
            "total": len(sources),
            "healthy": sum(1 for s in sources if s.health_status == "HEALTHY"),
            "blocked_or_degraded": sum(1 for s in sources if s.health_status in {"BLOCKED", "DEGRADED"}),
        },
        "demand": demand,
        "trends": trends,
        "data_quality": quality,
    }


@router.get("/analytics")
def get_industry_analytics(
    company_name: str | None = Query(default=None),
    role_name: str | None = Query(default=None),
    location: str | None = Query(default=None),
    experience_level: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return compute_skill_demand_analytics(
        db,
        institution_id=current_user.institution_id,
        company_name=company_name,
        role_name=role_name,
        location=location,
        experience_level=experience_level,
    )


@router.get("/data-quality")
def get_industry_data_quality(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_industry_data_quality(db, institution_id=current_user.institution_id)


@router.get("/learning-recommendations")
def get_learning_recommendations(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rows = (
        db.query(IndustryLearningRecommendation)
        .filter(IndustryLearningRecommendation.institution_id == current_user.institution_id)
        .order_by(IndustryLearningRecommendation.created_at.desc())
        .all()
    )
    return [serialize_learning_recommendation(r) for r in rows]


@router.post("/learning-recommendations/refresh")
def trigger_learning_recommendations_refresh(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return refresh_learning_recommendations(db, institution_id=current_user.institution_id)


@router.post("/learning-recommendations/{rec_id}/review")
def review_learning_recommendation(
    rec_id: str,
    payload: LearningRecommendationReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    rec = (
        db.query(IndustryLearningRecommendation)
        .filter(IndustryLearningRecommendation.id == rec_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Learning recommendation not found.")
    enforce_tenant_isolation(current_user.institution_id, rec.institution_id)
    rec.status = payload.status
    rec.reviewed_by_user_id = current_user.id
    rec.review_note = payload.review_note
    log_tnp_activity(
        db,
        admin=current_user,
        action="REVIEWED_INDUSTRY_LEARNING_RECOMMENDATION",
        entity_type="industry_learning_recommendation",
        entity_id=rec.id,
        new_value={"status": rec.status, "skill_name": rec.skill_name},
        reason=payload.review_note,
    )
    db.commit()
    db.refresh(rec)
    return serialize_learning_recommendation(rec)
