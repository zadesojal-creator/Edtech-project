from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any, Optional

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.gap_models import (
    JobDescription,
    JobRequiredSkill,
    JobRequirementVersion,
    JobRole,
    StudentRoleTarget,
)
from app.models.industry_models import (
    IndustryCollectionJob,
    IndustryCollectionLog,
    IndustryDataSource,
    IndustryJobSkill,
    IndustryLearningRecommendation,
    IndustryRoleRequirementProfile,
    IndustryRoleRequirementVersion,
    IndustrySkillAlias,
    IndustrySkillReviewItem,
    IndustrySkillTrend,
)
from app.models.learning_models import LearningResource
from app.models.skill_models import Skill
from app.services.industry.adapters import (
    SourceAdapterError,
    ensure_default_sources,
    get_source_adapter,
)
from app.services.industry.analytics_service import (
    compute_skill_demand_analytics,
    list_role_profiles,
    refresh_role_requirement_profiles,
)
from app.services.industry.extractor import persist_industry_posting
from app.services.skills.dictionaries import get_or_create_skill, slugify
from app.services.tnp.dashboard_service import log_tnp_activity

PROF_STR_TO_INT = {
    "BEGINNER": 1,
    "INTERMEDIATE": 2,
    "ADVANCED": 3,
    "EXPERT": 4,
}


def _audit(db: Session, *, admin: User, **kwargs) -> None:
    if admin.role == "tnp_admin":
        log_tnp_activity(db, admin=admin, **kwargs)


async def run_bounded_collection(
    db: Session,
    *,
    institution_id: str,
    actor_user: User,
    source_id: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Run an idempotent, bounded collection job across enabled adapters."""
    ensure_default_sources(db, institution_id)
    if source_id:
        sources = (
            db.query(IndustryDataSource)
            .filter(
                IndustryDataSource.institution_id == institution_id,
                IndustryDataSource.id == source_id,
            )
            .all()
        )
        if not sources:
            raise HTTPException(status_code=404, detail="Data source not found.")
    else:
        sources = (
            db.query(IndustryDataSource)
            .filter(
                IndustryDataSource.institution_id == institution_id,
                IndustryDataSource.is_enabled.is_(True),
            )
            .all()
        )

    job = IndustryCollectionJob(
        institution_id=institution_id,
        source_id=source_id,
        trigger_mode="MANUAL",
        status="RUNNING",
        triggered_by_user_id=actor_user.id,
    )
    db.add(job)
    db.flush()

    fetched_total = 0
    new_total = 0
    dup_total = 0
    err_total = 0
    progress: dict[str, Any] = {}
    errors: list[str] = []

    for src in sources:
        t0 = time.perf_counter()
        if not src.is_enabled and source_id is None:
            continue
        try:
            adapter = get_source_adapter(src)
            ok, val_msg = adapter.validate_source()
            if not ok:
                src.health_status = "BLOCKED" if "BLOCKED" in val_msg else "DEGRADED"
                src.last_error = val_msg
                err_total += 1
                errors.append(f"{src.name}: {val_msg}")
                progress[src.name] = {"status": src.health_status, "message": val_msg}
                db.add(
                    IndustryCollectionLog(
                        collection_job_id=job.id,
                        source_id=src.id,
                        source_name=src.name,
                        level="WARN",
                        status=src.health_status,
                        message=val_msg,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                    )
                )
                continue

            raw_jobs = await adapter.fetch_jobs(db, http_client=http_client)
            src_new = 0
            src_dup = 0
            for raw_item in raw_jobs:
                detailed = await adapter.fetch_job_details(raw_item)
                norm = adapter.normalize_job_record(detailed)
                if len(norm["raw_text"]) < 20:
                    continue
                _, created = persist_industry_posting(
                    db,
                    institution_id=institution_id,
                    title=norm["title"],
                    company_name=norm["company_name"],
                    role_name=norm["role_name"],
                    raw_text=norm["raw_text"],
                    source_type=norm["source_type"],
                    source_id=src.id,
                    source_url=norm["source_url"],
                    source_reliability=norm["source_reliability"],
                    company_id=norm["company_id"],
                    job_role_id=norm["job_role_id"],
                    job_description_id=norm["job_description_id"],
                    placement_drive_id=norm["placement_drive_id"],
                    industry=norm["industry"],
                    location=norm["location"],
                    submitted_by_user_id=actor_user.id,
                    submitted_by_role=actor_user.role,
                    posted_at=norm["posted_at"],
                    expires_at=norm["expires_at"],
                    external_posting_key=norm["external_posting_key"],
                )
                if created:
                    src_new += 1
                else:
                    src_dup += 1

            fetched_total += len(raw_jobs)
            new_total += src_new
            dup_total += src_dup
            src.health_status = "HEALTHY"
            src.last_error = None
            src.last_collected_at = datetime.now(timezone.utc)
            msg = f"Fetched {len(raw_jobs)} record(s): {src_new} new, {src_dup} deduplicated."
            progress[src.name] = {"status": "COMPLETED", "fetched": len(raw_jobs), "new": src_new, "duplicates": src_dup}
            db.add(
                IndustryCollectionLog(
                    collection_job_id=job.id,
                    source_id=src.id,
                    source_name=src.name,
                    level="INFO",
                    status="COMPLETED",
                    message=msg,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
        except SourceAdapterError as exc:
            err_total += 1
            src.health_status = "BLOCKED" if exc.blocked else "DEGRADED"
            src.last_error = str(exc)
            errors.append(f"{src.name}: {exc}")
            progress[src.name] = {"status": src.health_status, "error": str(exc)}
            db.add(
                IndustryCollectionLog(
                    collection_job_id=job.id,
                    source_id=src.id,
                    source_name=src.name,
                    level="ERROR",
                    status=src.health_status,
                    message=str(exc),
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
        except Exception as exc:
            err_total += 1
            src.health_status = "DEGRADED"
            src.last_error = str(exc)
            errors.append(f"{src.name}: {exc}")
            progress[src.name] = {"status": "FAILED", "error": str(exc)}
            db.add(
                IndustryCollectionLog(
                    collection_job_id=job.id,
                    source_id=src.id,
                    source_name=src.name,
                    level="ERROR",
                    status="FAILED",
                    message=str(exc),
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )

    job.fetched_count = fetched_total
    job.new_postings_count = new_total
    job.duplicate_skipped_count = dup_total
    job.error_count = err_total
    job.source_progress = progress
    job.error_summary = "; ".join(errors) if errors else None
    job.finished_at = datetime.now(timezone.utc)
    if err_total == 0:
        job.status = "COMPLETED"
    elif len(sources) > err_total:
        job.status = "PARTIALLY_COMPLETED"
    else:
        job.status = "FAILED"

    _audit(
        db,
        admin=actor_user,
        action="RAN_INDUSTRY_SKILL_COLLECTION",
        entity_type="industry_collection_job",
        entity_id=job.id,
        new_value={"status": job.status, "new_postings": new_total, "errors": err_total},
    )
    db.commit()
    db.refresh(job)
    refresh_role_requirement_profiles(db, institution_id=institution_id)
    return serialize_collection_job(db, job)


def serialize_collection_job(db: Session, job: IndustryCollectionJob) -> dict[str, Any]:
    logs = (
        db.query(IndustryCollectionLog)
        .filter(IndustryCollectionLog.collection_job_id == job.id)
        .order_by(IndustryCollectionLog.created_at.asc())
        .all()
    )
    return {
        "id": job.id,
        "source_id": job.source_id,
        "trigger_mode": job.trigger_mode,
        "status": job.status,
        "fetched_count": job.fetched_count,
        "new_postings_count": job.new_postings_count,
        "duplicate_skipped_count": job.duplicate_skipped_count,
        "error_count": job.error_count,
        "source_progress": job.source_progress,
        "error_summary": job.error_summary,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "logs": [
            {
                "id": lg.id,
                "source_name": lg.source_name,
                "level": lg.level,
                "status": lg.status,
                "message": lg.message,
                "duration_ms": lg.duration_ms,
                "created_at": lg.created_at.isoformat() if lg.created_at else None,
            }
            for lg in logs
        ],
    }


def approve_role_profile_for_gap_agent(
    db: Session,
    *,
    institution_id: str,
    role_profile_id: str,
    actor_admin: User,
    sync_to_gap_agent: bool = True,
    limitations: Optional[str] = None,
) -> dict[str, Any]:
    rp = (
        db.query(IndustryRoleRequirementProfile)
        .filter(
            IndustryRoleRequirementProfile.id == role_profile_id,
            IndustryRoleRequirementProfile.institution_id == institution_id,
        )
        .first()
    )
    if rp is None:
        raise HTTPException(status_code=404, detail="Role requirement profile not found.")

    ver = (
        db.query(IndustryRoleRequirementVersion)
        .filter(
            IndustryRoleRequirementVersion.profile_id == rp.id,
            IndustryRoleRequirementVersion.version_number == rp.current_version,
        )
        .first()
    )
    if ver is None or (not ver.required_skills_json and not ver.preferred_skills_json):
        raise HTTPException(
            status_code=400,
            detail="Role profile has no extracted skills to approve for the Skill Gap Agent.",
        )

    rp.is_approved_for_gap_agent = True
    rp.approved_by_user_id = actor_admin.id
    rp.approved_at = datetime.now(timezone.utc)
    if limitations:
        rp.limitations = limitations

    if sync_to_gap_agent:
        # Ensure a JobRole exists
        jr = None
        if rp.job_role_id:
            jr = db.query(JobRole).filter(JobRole.id == rp.job_role_id).first()
        if jr is None:
            jr = (
                db.query(JobRole)
                .filter(JobRole.institution_id == institution_id, JobRole.slug == rp.role_slug)
                .first()
            )
            if jr is None:
                jr = JobRole(
                    institution_id=institution_id,
                    title=rp.role_name,
                    slug=rp.role_slug,
                    role_category=rp.role_name,
                    description=rp.description,
                )
                db.add(jr)
                db.flush()
            rp.job_role_id = jr.id

        req_names = [s["skill_name"] for s in ver.required_skills_json]
        pref_names = [s["skill_name"] for s in ver.preferred_skills_json]
        desc_text = (
            f"Approved Industry Demand Profile ({rp.role_name}, sample size={rp.sample_size} postings, "
            f"{rp.companies_count} companies). Mandatory Skills: {', '.join(req_names) or 'None'}. "
            f"Preferred Skills: {', '.join(pref_names) or 'None'}."
        )

        jd = (
            db.query(JobDescription)
            .filter(JobDescription.id == rp.synced_job_description_id)
            .first()
            if rp.synced_job_description_id
            else None
        )
        if jd is None:
            jd = JobDescription(
                institution_id=institution_id,
                company_id=None,  # Keeps company NULL so recruiter drive JDs remain untouched!
                job_role_id=jr.id,
                submitted_by_user_id=actor_admin.id,
                submitted_by_role=actor_admin.role,
                title=f"{rp.role_name} (Approved Industry Demand Feed)",
                raw_description=desc_text,
                source_type="INDUSTRY_DEMAND_APPROVED",
                source_reliability="HIGH" if rp.sample_size >= 5 else "MEDIUM",
                current_version=1,
            )
            db.add(jd)
            db.flush()
            rp.synced_job_description_id = jd.id
        else:
            jd.raw_description = desc_text
            jd.current_version += 1
            jd.source_reliability = "HIGH" if rp.sample_size >= 5 else "MEDIUM"

        req_ver = JobRequirementVersion(
            job_description_id=jd.id,
            version_number=jd.current_version,
            raw_description_snapshot=desc_text,
            extraction_metadata={
                "source": "INDUSTRY_SKILL_DEMAND_AGENT",
                "role_profile_id": rp.id,
                "role_profile_version": rp.current_version,
                "sample_size": rp.sample_size,
            },
            created_by_user_id=actor_admin.id,
        )
        db.add(req_ver)
        db.flush()

        for req_type, items in (
            ("MANDATORY", ver.required_skills_json),
            ("PREFERRED", ver.preferred_skills_json),
        ):
            for sk_item in items:
                exp_prof = sk_item.get("explicit_proficiency")
                prof_int = (
                    PROF_STR_TO_INT[exp_prof]
                    if exp_prof in PROF_STR_TO_INT
                    else (2 if req_type == "MANDATORY" else 1)
                )
                prof_lbl = exp_prof if exp_prof in PROF_STR_TO_INT else ("INTERMEDIATE" if req_type == "MANDATORY" else "BEGINNER")
                db.add(
                    JobRequiredSkill(
                        job_description_id=jd.id,
                        version_id=req_ver.id,
                        skill_id=sk_item["skill_id"],
                        original_term=sk_item["skill_name"],
                        requirement_type=req_type,
                        minimum_proficiency_level=prof_int,
                        minimum_proficiency_label=prof_lbl,
                        weight=1.0 if req_type == "MANDATORY" else 0.5,
                        extraction_rationale=(
                            f"Aggregated industry demand ({sk_item['postings_count']}/{rp.sample_size} postings, "
                            f"{sk_item['demand_pct']}%). Explicit proficiency: {exp_prof or 'Unstated (default baseline)'}."
                        ),
                        source_identifier=f"industry_role_profile:{rp.id}:v{rp.current_version}",
                    )
                )

    _audit(
        db,
        admin=actor_admin,
        action="APPROVED_INDUSTRY_ROLE_PROFILE_FOR_GAP",
        entity_type="industry_role_requirement_profile",
        entity_id=rp.id,
        new_value={"role_name": rp.role_name, "synced_jd_id": rp.synced_job_description_id},
    )
    db.commit()
    return next(p for p in list_role_profiles(db, institution_id=institution_id) if p["id"] == rp.id)


def refresh_learning_recommendations(
    db: Session,
    *,
    institution_id: str,
) -> list[dict[str, Any]]:
    """Recommend Learning Path updates based on observed skill demand changes & verified resources."""
    demand = compute_skill_demand_analytics(db, institution_id=institution_id)
    trends = (
        db.query(IndustrySkillTrend)
        .filter(IndustrySkillTrend.institution_id == institution_id)
        .all()
    )
    trend_by_skill = {t.skill_name: t.trend_status for t in trends}

    role_targets = (
        db.query(StudentRoleTarget)
        .filter(
            StudentRoleTarget.institution_id == institution_id,
            StudentRoleTarget.is_active.is_(True),
        )
        .all()
    )
    profiles = (
        db.query(IndustryRoleRequirementProfile)
        .filter(IndustryRoleRequirementProfile.institution_id == institution_id)
        .all()
    )
    all_resources = db.query(LearningResource).all()

    out_recs: list[IndustryLearningRecommendation] = []
    for sk_item in demand["skills"][:15]:
        sk_name = sk_item["skill_name"]
        sk_id = sk_item["skill_id"]
        t_status = trend_by_skill.get(sk_name, "DEMANDED_MANDATORY" if sk_item["mandatory_count"] > 0 else "OBSERVED")
        if t_status not in {"EMERGING", "INCREASING", "DEMANDED_MANDATORY"} and sk_item["demand_pct"] < 40.0:
            continue

        # Find affected roles & target student counts
        matching_roles = [
            r_title for r_title, sk_counts in demand["by_role"].items() if sk_name in sk_counts
        ]
        target_role = matching_roles[0] if matching_roles else (profiles[0].role_name if profiles else "Industry Role")
        affected_students = {
            rt.student_id
            for rt in role_targets
            if any(mr.lower() in rt.target_title.lower() or rt.target_title.lower() in mr.lower() for mr in matching_roles)
        }

        # Match verified accessible resources from Learning Path catalog (never fake free status!)
        matched_res = [
            {
                "id": res.id,
                "title": res.title,
                "url": res.url,
                "provider": res.provider,
                "cost_status": res.cost_status,
                "is_free": res.cost_status == "FREE",
                "is_verified_accessible": res.is_verified_accessible,
            }
            for res in all_resources
            if (res.skill_name or "").lower() == sk_name.lower()
            and res.is_verified_accessible
        ][:4]

        existing = (
            db.query(IndustryLearningRecommendation)
            .filter(
                IndustryLearningRecommendation.institution_id == institution_id,
                IndustryLearningRecommendation.skill_name == sk_name,
                IndustryLearningRecommendation.role_name == target_role,
            )
            .first()
        )
        rationale = (
            f"Skill '{sk_name}' appeared in {sk_item['postings_count']}/{demand['postings_analyzed']} "
            f"({sk_item['demand_pct']}%) distinct valid postings ({t_status}); {len(matched_res)} verified resource(s) matched."
        )
        if existing is None:
            rec = IndustryLearningRecommendation(
                institution_id=institution_id,
                role_name=target_role,
                skill_id=sk_id,
                skill_name=sk_name,
                trend_status=t_status,
                affected_students_count=len(affected_students),
                verified_resources_json=matched_res,
                rationale=rationale,
                status="PENDING_REVIEW",
            )
            db.add(rec)
            out_recs.append(rec)
        else:
            existing.affected_students_count = len(affected_students)
            existing.verified_resources_json = matched_res
            existing.trend_status = t_status
            existing.rationale = rationale
            out_recs.append(existing)

    db.commit()
    rows = (
        db.query(IndustryLearningRecommendation)
        .filter(IndustryLearningRecommendation.institution_id == institution_id)
        .order_by(IndustryLearningRecommendation.created_at.desc())
        .all()
    )
    return [serialize_learning_recommendation(r) for r in rows]


def serialize_learning_recommendation(r: IndustryLearningRecommendation) -> dict[str, Any]:
    return {
        "id": r.id,
        "role_name": r.role_name,
        "skill_id": r.skill_id,
        "skill_name": r.skill_name,
        "trend_status": r.trend_status,
        "affected_students_count": r.affected_students_count,
        "verified_resources": r.verified_resources_json,
        "rationale": r.rationale,
        "status": r.status,
        "review_note": r.review_note,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def resolve_review_item(
    db: Session,
    *,
    institution_id: str,
    review_id: str,
    actor_admin: User,
    approve: bool,
    target_skill_id: Optional[str] = None,
    new_canonical_name: Optional[str] = None,
    category_slug: Optional[str] = None,
    requirement_type: Optional[str] = None,
    create_alias: bool = True,
    review_note: Optional[str] = None,
) -> dict[str, Any]:
    rev = (
        db.query(IndustrySkillReviewItem)
        .filter(
            IndustrySkillReviewItem.id == review_id,
            IndustrySkillReviewItem.institution_id == institution_id,
        )
        .first()
    )
    if rev is None:
        raise HTTPException(status_code=404, detail="Review item not found.")

    js = db.query(IndustryJobSkill).filter(IndustryJobSkill.id == rev.job_skill_id).first()
    if js is None:
        raise HTTPException(status_code=404, detail="Linked job skill record not found.")

    if approve:
        resolved_skill: Optional[Skill] = None
        if target_skill_id:
            resolved_skill = db.query(Skill).filter(Skill.id == target_skill_id).first()
            if resolved_skill is None:
                raise HTTPException(status_code=404, detail="Target skill_id not found.")
        elif new_canonical_name:
            resolved_skill = get_or_create_skill(
                db, new_canonical_name, preferred_category_slug=category_slug or "other-technical"
            )
        elif js.skill_id:
            resolved_skill = db.query(Skill).filter(Skill.id == js.skill_id).first()
        else:
            resolved_skill = get_or_create_skill(
                db, rev.proposed_term, preferred_category_slug=category_slug or "other-technical"
            )

        js.skill_id = resolved_skill.id
        js.canonical_name_candidate = resolved_skill.canonical_name
        js.mapping_confidence = 1.0
        js.review_status = "APPROVED"
        if requirement_type:
            js.requirement_type = requirement_type

        if create_alias and js.original_text:
            al_low = js.original_text.strip().lower()
            existing_al = (
                db.query(IndustrySkillAlias)
                .filter(
                    IndustrySkillAlias.institution_id == institution_id,
                    IndustrySkillAlias.alias_lower == al_low,
                )
                .first()
            )
            if existing_al is None:
                db.add(
                    IndustrySkillAlias(
                        institution_id=institution_id,
                        alias_text=js.original_text.strip(),
                        alias_lower=al_low,
                        skill_id=resolved_skill.id,
                        created_by_user_id=actor_admin.id,
                    )
                )
        rev.status = "APPROVED"
    else:
        js.review_status = "REJECTED"
        rev.status = "REJECTED"

    rev.reviewed_by_user_id = actor_admin.id
    rev.review_note = review_note
    rev.reviewed_at = datetime.now(timezone.utc)

    _audit(
        db,
        admin=actor_admin,
        action="APPROVED_INDUSTRY_SKILL_MAPPING" if approve else "REJECTED_INDUSTRY_SKILL_MAPPING",
        entity_type="industry_skill_review_item",
        entity_id=rev.id,
        new_value={
            "status": rev.status,
            "canonical_name": js.canonical_name_candidate,
            "requirement_type": js.requirement_type,
        },
        reason=review_note,
    )
    db.commit()
    refresh_role_requirement_profiles(db, institution_id=institution_id)
    return {
        "id": rev.id,
        "status": rev.status,
        "job_skill_id": js.id,
        "skill_id": js.skill_id,
        "canonical_name": js.canonical_name_candidate,
        "requirement_type": js.requirement_type,
        "review_status": js.review_status,
        "review_note": rev.review_note,
    }
