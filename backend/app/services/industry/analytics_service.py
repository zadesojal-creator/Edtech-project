from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.gap_models import JobRole
from app.models.industry_models import (
    IndustryCollectionJob,
    IndustryDataSource,
    IndustryJobPosting,
    IndustryJobSkill,
    IndustryRoleRequirementProfile,
    IndustryRoleRequirementVersion,
    IndustrySkillReviewItem,
    IndustrySkillTrend,
)
from app.services.skills.dictionaries import slugify

SMALL_SAMPLE_THRESHOLD = 5
MIN_TREND_WINDOW_POSTINGS = 2
MIN_TREND_SKILL_MENTIONS = 2


def _utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _filtered_valid_postings(
    db: Session,
    *,
    institution_id: str,
    include_pending: bool = False,
    company_name: Optional[str] = None,
    role_name: Optional[str] = None,
    industry: Optional[str] = None,
    location: Optional[str] = None,
    experience_level: Optional[str] = None,
    source_type: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> list[IndustryJobPosting]:
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    q = db.query(IndustryJobPosting).filter(
        IndustryJobPosting.institution_id == institution_id,
        IndustryJobPosting.is_active.is_(True),
        IndustryJobPosting.posting_status == "ACTIVE",
    )
    if not include_pending:
        q = q.filter(IndustryJobPosting.approval_status == "APPROVED")
    rows = q.all()

    df = _utc_naive(date_from)
    dt_end = _utc_naive(date_to)
    out = []
    for p in rows:
        exp_at = _utc_naive(p.expires_at)
        if exp_at and exp_at < now_naive:
            continue
        p_time = _utc_naive(p.posted_at) or _utc_naive(p.collected_at)
        if df and p_time and p_time < df:
            continue
        if dt_end and p_time and p_time > dt_end:
            continue
        if company_name and company_name.lower() not in p.company_name.lower():
            continue
        if role_name and role_name.lower() not in p.role_name.lower():
            continue
        if industry and (not p.industry or industry.lower() not in p.industry.lower()):
            continue
        if location and (not p.location or location.lower() not in p.location.lower()):
            continue
        if experience_level and p.experience_level != experience_level:
            continue
        if source_type and p.source_type != source_type:
            continue
        out.append(p)
    return out


def compute_skill_demand_analytics(
    db: Session,
    *,
    institution_id: str,
    category_slug: Optional[str] = None,
    company_name: Optional[str] = None,
    role_name: Optional[str] = None,
    industry: Optional[str] = None,
    location: Optional[str] = None,
    experience_level: Optional[str] = None,
    source_type: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> dict[str, Any]:
    """Calculate industry skill demand strictly from distinct valid persisted job postings."""
    postings = _filtered_valid_postings(
        db,
        institution_id=institution_id,
        company_name=company_name,
        role_name=role_name,
        industry=industry,
        location=location,
        experience_level=experience_level,
        source_type=source_type,
        date_from=date_from,
        date_to=date_to,
    )
    total_postings = len(postings)
    posting_ids = [p.id for p in postings]
    posting_map = {p.id: p for p in postings}

    skills = (
        db.query(IndustryJobSkill)
        .filter(
            IndustryJobSkill.institution_id == institution_id,
            IndustryJobSkill.posting_id.in_(posting_ids) if posting_ids else False,
            IndustryJobSkill.review_status != "REJECTED",
        )
        .all()
        if posting_ids
        else []
    )
    if category_slug:
        skills = [s for s in skills if s.category_slug == category_slug]

    # Deduplicate by (skill_key, posting_id) so one skill inside one JD counts once
    skill_postings: dict[str, set[str]] = defaultdict(set)
    skill_mandatory: dict[str, set[str]] = defaultdict(set)
    skill_preferred: dict[str, set[str]] = defaultdict(set)
    skill_optional: dict[str, set[str]] = defaultdict(set)
    skill_inferred: dict[str, set[str]] = defaultdict(set)
    skill_companies: dict[str, set[str]] = defaultdict(set)
    skill_roles: dict[str, set[str]] = defaultdict(set)
    skill_meta: dict[str, dict[str, Any]] = {}

    location_counts: Counter[str] = Counter()
    exp_counts: Counter[str] = Counter()
    company_skill_map: dict[str, Counter[str]] = defaultdict(Counter)
    role_skill_map: dict[str, Counter[str]] = defaultdict(Counter)
    location_skill_map: dict[str, Counter[str]] = defaultdict(Counter)

    for p in postings:
        location_counts[p.location or "Unspecified"] += 1
        exp_counts[p.experience_level] += 1

    seen_pair: set[tuple[str, str]] = set()
    for js in skills:
        sk_label = js.canonical_name_candidate
        if (sk_label, js.posting_id) in seen_pair:
            continue
        seen_pair.add((sk_label, js.posting_id))

        p = posting_map.get(js.posting_id)
        if not p:
            continue
        skill_postings[sk_label].add(p.id)
        skill_companies[sk_label].add(p.company_name)
        skill_roles[sk_label].add(p.role_name)
        if js.requirement_type == "MANDATORY":
            skill_mandatory[sk_label].add(p.id)
        elif js.requirement_type == "PREFERRED":
            skill_preferred[sk_label].add(p.id)
        elif js.requirement_type == "OPTIONAL":
            skill_optional[sk_label].add(p.id)
        else:
            skill_inferred[sk_label].add(p.id)

        skill_meta[sk_label] = {
            "skill_id": js.skill_id,
            "skill_name": sk_label,
            "category_slug": js.category_slug,
            "is_soft_skill": js.is_soft_skill,
        }
        company_skill_map[p.company_name][sk_label] += 1
        role_skill_map[p.role_name][sk_label] += 1
        location_skill_map[p.location or "Unspecified"][sk_label] += 1

    ranked = []
    for sk_label, pset in skill_postings.items():
        cnt = len(pset)
        meta = skill_meta[sk_label]
        ranked.append(
            {
                "skill_id": meta["skill_id"],
                "skill_name": sk_label,
                "category_slug": meta["category_slug"],
                "is_soft_skill": meta["is_soft_skill"],
                "postings_count": cnt,
                "demand_pct": round((cnt / total_postings) * 100.0, 1) if total_postings else 0.0,
                "companies_count": len(skill_companies[sk_label]),
                "roles_count": len(skill_roles[sk_label]),
                "mandatory_count": len(skill_mandatory[sk_label]),
                "preferred_count": len(skill_preferred[sk_label]),
                "optional_count": len(skill_optional[sk_label]),
                "inferred_count": len(skill_inferred[sk_label]),
            }
        )
    ranked.sort(key=lambda r: (r["postings_count"], r["mandatory_count"]), reverse=True)

    times = [_utc_naive(p.posted_at) or _utc_naive(p.collected_at) for p in postings]
    times = [t for t in times if t is not None]
    last_updated = max((_utc_naive(p.collected_at) for p in postings), default=None)
    companies_repr = len({p.company_name for p in postings})
    roles_repr = len({p.role_name for p in postings})
    sources_comp = dict(Counter(p.source_type for p in postings))

    if total_postings == 0:
        caveat = "INSUFFICIENT_DATA: No valid distinct job postings matched the active filters."
        confidence_flag = "INSUFFICIENT_DATA"
    elif total_postings < SMALL_SAMPLE_THRESHOLD:
        caveat = (
            f"Small sample disclosure: Computed across {total_postings} distinct posting(s) from "
            f"{companies_repr} company/companies. Do not extrapolate small-sample percentages as whole-market consensus."
        )
        confidence_flag = "SMALL_SAMPLE_CAUTION"
    else:
        caveat = (
            f"Computed across {total_postings} distinct active job postings from "
            f"{companies_repr} organizations."
        )
        confidence_flag = "SUFFICIENT_SAMPLE"

    return {
        "data_layer": "OBSERVED_POSTINGS_ACTUALS",
        "postings_analyzed": total_postings,
        "companies_represented": companies_repr,
        "roles_represented": roles_repr,
        "distinct_skills_count": len(ranked),
        "source_composition": sources_comp,
        "date_range": {
            "start": min(times).isoformat() if times else None,
            "end": max(times).isoformat() if times else None,
        },
        "last_updated_at": last_updated.isoformat() if last_updated else None,
        "sample_status": confidence_flag,
        "disclosure_note": caveat,
        "skills": ranked,
        "location_breakdown": [{"location": k, "postings": v} for k, v in location_counts.most_common()],
        "experience_breakdown": [{"experience_level": k, "postings": v} for k, v in exp_counts.most_common()],
        "by_company": {c: dict(cnt.most_common(8)) for c, cnt in company_skill_map.items()},
        "by_role": {r: dict(cnt.most_common(8)) for r, cnt in role_skill_map.items()},
        "by_location": {loc: dict(cnt.most_common(8)) for loc, cnt in location_skill_map.items()},
    }


def compute_and_store_skill_trends(
    db: Session,
    *,
    institution_id: str,
    window_days: int = 30,
) -> dict[str, Any]:
    """Compare skill demand across comparable prior and current windows without inventing spikes."""
    postings = _filtered_valid_postings(db, institution_id=institution_id)
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    cur_start = now_naive - timedelta(days=window_days)
    prev_start = cur_start - timedelta(days=window_days)

    cur_postings = []
    prev_postings = []
    for p in postings:
        ts = _utc_naive(p.posted_at) or _utc_naive(p.collected_at)
        if not ts:
            continue
        if ts >= cur_start:
            cur_postings.append(p)
        elif ts >= prev_start:
            prev_postings.append(p)

    cur_n = len(cur_postings)
    prev_n = len(prev_postings)

    if cur_n < MIN_TREND_WINDOW_POSTINGS or prev_n < MIN_TREND_WINDOW_POSTINGS:
        return {
            "status": "INSUFFICIENT_DATA",
            "window_days": window_days,
            "prior_postings_total": prev_n,
            "current_postings_total": cur_n,
            "message": (
                f"INSUFFICIENT_DATA: Comparing {window_days}-day windows requires at least "
                f"{MIN_TREND_WINDOW_POSTINGS} distinct postings in both the prior window (found {prev_n}) "
                f"and current window (found {cur_n})."
            ),
            "trends": [],
        }

    all_ids = [p.id for p in cur_postings + prev_postings]
    cur_ids = {p.id for p in cur_postings}
    prev_ids = {p.id for p in prev_postings}

    skills = (
        db.query(IndustryJobSkill)
        .filter(
            IndustryJobSkill.institution_id == institution_id,
            IndustryJobSkill.posting_id.in_(all_ids),
            IndustryJobSkill.review_status != "REJECTED",
        )
        .all()
    )
    cur_counts: dict[str, set[str]] = defaultdict(set)
    prev_counts: dict[str, set[str]] = defaultdict(set)
    sk_id_map: dict[str, Optional[str]] = {}
    for js in skills:
        sk_id_map[js.canonical_name_candidate] = js.skill_id
        if js.posting_id in cur_ids:
            cur_counts[js.canonical_name_candidate].add(js.posting_id)
        elif js.posting_id in prev_ids:
            prev_counts[js.canonical_name_candidate].add(js.posting_id)

    all_skills = sorted(set(cur_counts.keys()) | set(prev_counts.keys()))
    # Replace latest trend snapshot rows cleanly
    db.query(IndustrySkillTrend).filter(
        IndustrySkillTrend.institution_id == institution_id,
        IndustrySkillTrend.window_days == window_days,
    ).delete(synchronize_session=False)

    trends_out = []
    for sk_name in all_skills:
        c_cnt = len(cur_counts[sk_name])
        p_cnt = len(prev_counts[sk_name])
        c_pct = round((c_cnt / cur_n) * 100.0, 1)
        p_pct = round((p_cnt / prev_n) * 100.0, 1)
        delta = round(c_pct - p_pct, 1)

        if max(c_cnt, p_cnt) < MIN_TREND_SKILL_MENTIONS:
            status = "INSUFFICIENT_DATA"
            rationale = f"Mentioned in only {p_cnt} prior and {c_cnt} current posting(s); below minimum threshold ({MIN_TREND_SKILL_MENTIONS})."
        elif p_cnt == 0 and c_cnt >= MIN_TREND_SKILL_MENTIONS:
            status = "EMERGING"
            rationale = f"Appeared in {c_cnt}/{cur_n} ({c_pct}%) current postings after 0/{prev_n} in prior {window_days}-day window."
        elif delta >= 15.0:
            status = "INCREASING"
            rationale = f"Demand increased from {p_cnt}/{prev_n} ({p_pct}%) to {c_cnt}/{cur_n} ({c_pct}%)."
        elif delta <= -15.0:
            status = "DECLINING"
            rationale = f"Demand shifted from {p_cnt}/{prev_n} ({p_pct}%) to {c_cnt}/{cur_n} ({c_pct}%)."
        else:
            status = "STABLE"
            rationale = f"Consistent demand across windows ({p_pct}% -> {c_pct}%)."

        row = IndustrySkillTrend(
            institution_id=institution_id,
            skill_id=sk_id_map.get(sk_name),
            skill_name=sk_name,
            window_days=window_days,
            prior_postings_total=prev_n,
            current_postings_total=cur_n,
            prior_skill_count=p_cnt,
            current_skill_count=c_cnt,
            prior_demand_pct=p_pct,
            current_demand_pct=c_pct,
            pct_point_change=delta,
            trend_status=status,
            rationale=rationale,
        )
        db.add(row)
        trends_out.append(
            {
                "skill_id": row.skill_id,
                "skill_name": sk_name,
                "window_days": window_days,
                "prior_skill_count": p_cnt,
                "prior_postings_total": prev_n,
                "prior_demand_pct": p_pct,
                "current_skill_count": c_cnt,
                "current_postings_total": cur_n,
                "current_demand_pct": c_pct,
                "pct_point_change": delta,
                "trend_status": status,
                "rationale": rationale,
            }
        )

    db.commit()
    trends_out.sort(key=lambda t: (t["current_skill_count"], abs(t["pct_point_change"])), reverse=True)
    return {
        "status": "READY",
        "window_days": window_days,
        "prior_postings_total": prev_n,
        "current_postings_total": cur_n,
        "message": f"Analyzed {len(trends_out)} skills comparing prior {prev_n} vs current {cur_n} distinct postings.",
        "trends": trends_out,
    }


def refresh_role_requirement_profiles(db: Session, *, institution_id: str) -> list[dict[str, Any]]:
    """Aggregate valid postings into versioned Role Requirement Profiles cleanly."""
    postings = _filtered_valid_postings(db, institution_id=institution_id)
    if not postings:
        return []

    by_role: dict[str, list[IndustryJobPosting]] = defaultdict(list)
    for p in postings:
        by_role[p.role_name].append(p)

    posting_ids = [p.id for p in postings]
    all_js = (
        db.query(IndustryJobSkill)
        .filter(
            IndustryJobSkill.institution_id == institution_id,
            IndustryJobSkill.posting_id.in_(posting_ids),
            IndustryJobSkill.review_status != "REJECTED",
            IndustryJobSkill.skill_id.isnot(None),
        )
        .all()
    )
    js_by_posting: dict[str, list[IndustryJobSkill]] = defaultdict(list)
    for js in all_js:
        js_by_posting[js.posting_id].append(js)

    existing_profiles = {
        rp.role_slug: rp
        for rp in db.query(IndustryRoleRequirementProfile)
        .filter(IndustryRoleRequirementProfile.institution_id == institution_id)
        .all()
    }
    job_roles_by_slug = {
        jr.slug: jr
        for jr in db.query(JobRole).filter(JobRole.institution_id == institution_id).all()
    }

    for r_name, r_postings in by_role.items():
        r_slug = slugify(r_name)
        n = len(r_postings)
        companies_n = len({p.company_name for p in r_postings})

        req_stats: dict[str, dict[str, Any]] = {}
        exp_counter: Counter[str] = Counter()
        edu_set: list[str] = []
        src_refs: list[dict[str, Any]] = []

        for p in r_postings:
            exp_counter[p.experience_level] += 1
            if p.education_text and p.education_text not in edu_set:
                edu_set.append(p.education_text)
            src_refs.append(
                {
                    "posting_id": p.id,
                    "title": p.title,
                    "company_name": p.company_name,
                    "source_type": p.source_type,
                    "collected_at": p.collected_at.isoformat() if p.collected_at else None,
                }
            )
            seen_in_p: set[str] = set()
            for js in js_by_posting.get(p.id, []):
                if not js.skill_id or js.skill_id in seen_in_p:
                    continue
                seen_in_p.add(js.skill_id)
                st = req_stats.setdefault(
                    js.skill_id,
                    {
                        "skill_id": js.skill_id,
                        "skill_name": js.canonical_name_candidate,
                        "category_slug": js.category_slug,
                        "postings_count": 0,
                        "mandatory_votes": 0,
                        "preferred_votes": 0,
                        "optional_votes": 0,
                        "explicit_proficiencies": Counter(),
                    },
                )
                st["postings_count"] += 1
                if js.requirement_type == "MANDATORY":
                    st["mandatory_votes"] += 1
                elif js.requirement_type == "PREFERRED":
                    st["preferred_votes"] += 1
                else:
                    st["optional_votes"] += 1
                if js.explicit_proficiency:
                    st["explicit_proficiencies"][js.explicit_proficiency] += 1

        required_list = []
        preferred_list = []
        optional_list = []
        for st in req_stats.values():
            entry = {
                "skill_id": st["skill_id"],
                "skill_name": st["skill_name"],
                "category_slug": st["category_slug"],
                "postings_count": st["postings_count"],
                "demand_pct": round((st["postings_count"] / n) * 100.0, 1),
                "explicit_proficiency": st["explicit_proficiencies"].most_common(1)[0][0]
                if st["explicit_proficiencies"]
                else None,
            }
            if st["mandatory_votes"] >= max(st["preferred_votes"], st["optional_votes"]) and st["mandatory_votes"] > 0:
                required_list.append(entry)
            elif st["preferred_votes"] >= st["optional_votes"] and st["preferred_votes"] > 0:
                preferred_list.append(entry)
            else:
                optional_list.append(entry)

        required_list.sort(key=lambda x: x["postings_count"], reverse=True)
        preferred_list.sort(key=lambda x: x["postings_count"], reverse=True)
        optional_list.sort(key=lambda x: x["postings_count"], reverse=True)

        limitations = (
            f"Small sample size ({n} posting(s) across {companies_n} organization(s)); proficiency left unassumed unless explicitly stated in source JD."
            if n < SMALL_SAMPLE_THRESHOLD
            else f"Aggregated across {n} distinct postings from {companies_n} organization(s). Only explicitly stated proficiencies are preserved."
        )

        rp = existing_profiles.get(r_slug)
        if rp is None:
            jr = job_roles_by_slug.get(r_slug)
            rp = IndustryRoleRequirementProfile(
                institution_id=institution_id,
                job_role_id=jr.id if jr else None,
                role_name=r_name,
                role_slug=r_slug,
                description=f"Aggregated industry requirements for {r_name}.",
                sample_size=n,
                companies_count=companies_n,
                current_version=1,
                limitations=limitations,
            )
            db.add(rp)
            db.flush()
            existing_profiles[r_slug] = rp
            ver_num = 1
        else:
            ver_num = rp.current_version
            # Create new version when sample_size or skill composition changed
            latest_v = (
                db.query(IndustryRoleRequirementVersion)
                .filter(
                    IndustryRoleRequirementVersion.profile_id == rp.id,
                    IndustryRoleRequirementVersion.version_number == rp.current_version,
                )
                .first()
            )
            changed = (
                latest_v is None
                or latest_v.sample_size != n
                or len(latest_v.required_skills_json) != len(required_list)
                or len(latest_v.preferred_skills_json) != len(preferred_list)
            )
            if changed and latest_v is not None:
                ver_num = rp.current_version + 1
                rp.current_version = ver_num
            rp.sample_size = n
            rp.companies_count = companies_n
            rp.limitations = limitations

        existing_ver = (
            db.query(IndustryRoleRequirementVersion)
            .filter(
                IndustryRoleRequirementVersion.profile_id == rp.id,
                IndustryRoleRequirementVersion.version_number == ver_num,
            )
            .first()
        )
        if existing_ver is None:
            db.add(
                IndustryRoleRequirementVersion(
                    profile_id=rp.id,
                    version_number=ver_num,
                    sample_size=n,
                    required_skills_json=required_list,
                    preferred_skills_json=preferred_list,
                    optional_skills_json=optional_list,
                    experience_summary=dict(exp_counter),
                    education_summary=edu_set,
                    source_references=src_refs[:20],
                )
            )

    db.commit()
    return list_role_profiles(db, institution_id=institution_id)


def list_role_profiles(db: Session, *, institution_id: str) -> list[dict[str, Any]]:
    profiles = (
        db.query(IndustryRoleRequirementProfile)
        .filter(IndustryRoleRequirementProfile.institution_id == institution_id)
        .order_by(IndustryRoleRequirementProfile.sample_size.desc())
        .all()
    )
    out = []
    for rp in profiles:
        ver = (
            db.query(IndustryRoleRequirementVersion)
            .filter(
                IndustryRoleRequirementVersion.profile_id == rp.id,
                IndustryRoleRequirementVersion.version_number == rp.current_version,
            )
            .first()
        )
        out.append(
            {
                "id": rp.id,
                "job_role_id": rp.job_role_id,
                "synced_job_description_id": rp.synced_job_description_id,
                "role_name": rp.role_name,
                "role_slug": rp.role_slug,
                "description": rp.description,
                "sample_size": rp.sample_size,
                "companies_count": rp.companies_count,
                "current_version": rp.current_version,
                "is_approved_for_gap_agent": rp.is_approved_for_gap_agent,
                "approved_at": rp.approved_at.isoformat() if rp.approved_at else None,
                "limitations": rp.limitations,
                "updated_at": rp.updated_at.isoformat() if rp.updated_at else None,
                "required_skills": ver.required_skills_json if ver else [],
                "preferred_skills": ver.preferred_skills_json if ver else [],
                "optional_skills": ver.optional_skills_json if ver else [],
                "experience_summary": ver.experience_summary if ver else {},
                "education_summary": ver.education_summary if ver else [],
                "source_references": ver.source_references if ver else [],
            }
        )
    return out


def compute_industry_data_quality(db: Session, *, institution_id: str) -> dict[str, Any]:
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    all_postings = (
        db.query(IndustryJobPosting)
        .filter(IndustryJobPosting.institution_id == institution_id)
        .all()
    )
    expired = sum(
        1
        for p in all_postings
        if p.expires_at and _utc_naive(p.expires_at) and _utc_naive(p.expires_at) < now_naive
    )
    low_conf_postings = sum(1 for p in all_postings if p.extraction_confidence < 0.70)

    all_skills = (
        db.query(IndustryJobSkill)
        .filter(IndustryJobSkill.institution_id == institution_id)
        .all()
    )
    unmapped_skills = sum(1 for s in all_skills if s.skill_id is None and s.review_status != "REJECTED")
    low_conf_skills = sum(1 for s in all_skills if s.confidence < 0.70 and s.review_status != "REJECTED")

    pending_reviews = (
        db.query(IndustrySkillReviewItem)
        .filter(
            IndustrySkillReviewItem.institution_id == institution_id,
            IndustrySkillReviewItem.status == "PENDING",
        )
        .count()
    )
    sources = (
        db.query(IndustryDataSource)
        .filter(IndustryDataSource.institution_id == institution_id)
        .all()
    )
    jobs = (
        db.query(IndustryCollectionJob)
        .filter(IndustryCollectionJob.institution_id == institution_id)
        .all()
    )
    duplicate_skipped = sum(j.duplicate_skipped_count for j in jobs)
    failed_sources = [s.name for s in sources if s.health_status in {"DEGRADED", "BLOCKED"}]

    return {
        "total_postings": len(all_postings),
        "active_valid_postings": len(_filtered_valid_postings(db, institution_id=institution_id)),
        "expired_postings": expired,
        "duplicate_postings_prevented": duplicate_skipped,
        "low_confidence_postings": low_conf_postings,
        "unmapped_skill_mentions": unmapped_skills,
        "low_confidence_skill_extractions": low_conf_skills,
        "pending_human_reviews": pending_reviews,
        "sources_count": len(sources),
        "degraded_or_blocked_sources": failed_sources,
    }
