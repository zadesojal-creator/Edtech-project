from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.gap_models import (
    JobDescription,
    JobRequiredSkill,
    JobRequirementVersion,
    SkillGapAnalysis,
    SkillGapAnalysisHistory,
    SkillGapEvidence,
    SkillGapResult,
    SkillTaxonomyMapping,
)
from app.models.skill_models import SkillEvidence, StudentSkill

PROFICIENCY_TO_INT = {
    "BEGINNER": 1,
    "INTERMEDIATE": 2,
    "ADVANCED": 3,
    "EXPERT": 4,
}


def _skill_weight_for_jd(req: JobRequiredSkill, jd: JobDescription, mand_count: int, pref_count: int) -> float:
    if mand_count > 0 and pref_count > 0:
        if req.requirement_type == "MANDATORY":
            return jd.mandatory_weight / mand_count
        return jd.preferred_weight / pref_count
    total = mand_count + pref_count or 1
    return 1.0 / total


def run_gap_analysis_for_student(
    db: Session,
    student: User,
    jd: JobDescription,
) -> dict[str, Any]:
    """
    Deterministic, explainable Skill Gap Analysis comparing an authenticated student's
    persisted Skill Profiling Agent data against a persisted JobDescription version.
    """
    latest_ver = (
        db.query(JobRequirementVersion)
        .filter(
            JobRequirementVersion.job_description_id == jd.id,
            JobRequirementVersion.version_number == jd.current_version,
        )
        .first()
    )
    if not latest_ver:
        raise ValueError("Job description has no requirement version.")

    req_skills = (
        db.query(JobRequiredSkill)
        .filter(JobRequiredSkill.version_id == latest_ver.id)
        .all()
    )
    if not req_skills:
        raise ValueError("Job description contains no extracted required skills.")

    # Retrieve ONLY persisted active student skills & non-revoked evidence
    student_skills = (
        db.query(StudentSkill)
        .filter(
            StudentSkill.student_id == student.id,
            StudentSkill.institution_id == student.institution_id,
            StudentSkill.is_active.is_(True),
        )
        .all()
    )
    student_skill_map: dict[str, StudentSkill] = {s.skill_id: s for s in student_skills}

    taxonomy_map = {
        m.skill_id: m
        for m in db.query(SkillTaxonomyMapping)
        .filter(SkillTaxonomyMapping.skill_id.in_([r.skill_id for r in req_skills]))
        .all()
    }

    mand_reqs = [r for r in req_skills if r.requirement_type == "MANDATORY"]
    pref_reqs = [r for r in req_skills if r.requirement_type == "PREFERRED"]
    mand_count = len(mand_reqs)
    pref_count = len(pref_reqs)

    # Mark prior analyses for (student, jd) as non-latest while preserving history
    db.query(SkillGapAnalysis).filter(
        SkillGapAnalysis.student_id == student.id,
        SkillGapAnalysis.job_description_id == jd.id,
        SkillGapAnalysis.is_latest.is_(True),
    ).update({"is_latest": False})

    weighted_credit_sum = 0.0
    total_weight_sum = 0.0
    mand_met = 0
    pref_met = 0
    evidenced_req_count = 0

    counts = {
        "meeting_requirement": 0,
        "missing": 0,
        "requires_improvement": 0,
        "insufficient_evidence": 0,
    }
    formula_items: list[dict[str, Any]] = []
    pending_results: list[tuple[SkillGapResult, list[SkillEvidence]]] = []

    for req in req_skills:
        w = _skill_weight_for_jd(req, jd, mand_count, pref_count)
        total_weight_sum += w
        st_sk = student_skill_map.get(req.skill_id)
        req_lvl = int(req.minimum_proficiency_level)
        skill_name = req.skill.canonical_name if req.skill else req.original_term

        if st_sk is None:
            # Genuinely absent from student's profile -> MISSING (Level 0 = No supporting evidence)
            counts["missing"] += 1
            credit = 0.0
            gap_cat = "MISSING"
            actual_lvl: int | None = 0
            actual_lbl = "NO_EVIDENCE"
            prof_gap: int | None = req_lvl
            ev_status = "UNVERIFIED"
            ev_conf = 0.0
            priority = "HIGH" if req.requirement_type == "MANDATORY" else "MEDIUM"
            trace = (
                f"Skill '{skill_name}' is required ({req.requirement_type}, min {req.minimum_proficiency_label}) "
                f"based on requirement source '{jd.title}' and is not present in the student's active skill profile."
            )
            ev_rows: list[SkillEvidence] = []
        else:
            ev_rows = (
                db.query(SkillEvidence)
                .filter(
                    SkillEvidence.student_skill_id == st_sk.id,
                    SkillEvidence.is_revoked.is_(False),
                )
                .all()
            )
            ev_status = st_sk.evidence_status
            ev_conf = float(st_sk.evidence_confidence or 0.0)

            if st_sk.proficiency_level == "INSUFFICIENT_EVIDENCE":
                # NEVER silently convert INSUFFICIENT_EVIDENCE into confirmed 0!
                counts["insufficient_evidence"] += 1
                credit = 0.0
                gap_cat = "INSUFFICIENT_EVIDENCE"
                actual_lvl = None
                actual_lbl = "INSUFFICIENT_EVIDENCE"
                prof_gap = None
                priority = "HIGH" if req.requirement_type == "MANDATORY" else "MEDIUM"
                trace = (
                    f"Skill '{skill_name}' appears in student profile ({ev_status}) but lacks practical project/GitHub/assessment "
                    f"evidence to evaluate against required level {req.minimum_proficiency_label}. Add documented implementation or assessment."
                )
            else:
                actual_lvl = PROFICIENCY_TO_INT.get(st_sk.proficiency_level, 1)
                actual_lbl = st_sk.proficiency_level
                if ev_status in ("VERIFIED", "PARTIALLY_SUPPORTED", "SYSTEM_DETECTED"):
                    evidenced_req_count += 1

                if actual_lvl >= req_lvl:
                    counts["meeting_requirement"] += 1
                    gap_cat = "MEETING_REQUIREMENT"
                    prof_gap = 0
                    base_match = 1.0
                    priority = "LOW"
                    if req.requirement_type == "MANDATORY":
                        mand_met += 1
                    else:
                        pref_met += 1
                    trace = (
                        f"Meets {req.requirement_type} target ({actual_lbl} >= {req.minimum_proficiency_label}) "
                        f"with {len(ev_rows)} supporting evidence item(s)."
                    )
                else:
                    counts["requires_improvement"] += 1
                    gap_cat = "REQUIRES_IMPROVEMENT"
                    prof_gap = req_lvl - actual_lvl
                    base_match = actual_lvl / max(1, req_lvl)
                    priority = "HIGH" if (req.requirement_type == "MANDATORY" or prof_gap >= 2) else "MEDIUM"
                    trace = (
                        f"Current proficiency {actual_lbl} (level {actual_lvl}) is {prof_gap} level(s) below "
                        f"required {req.minimum_proficiency_label} (level {req_lvl})."
                    )

                conf_mult = (0.70 + 0.30 * ev_conf) if jd.confidence_factor_enabled else 1.0
                credit = round(base_match * conf_mult, 4)

        weighted_credit_sum += w * credit
        formula_items.append(
            {
                "skill": skill_name,
                "original_term": req.original_term,
                "requirement_type": req.requirement_type,
                "weight_share": round(w, 4),
                "required_level": req_lvl,
                "actual_level": actual_lvl,
                "actual_label": actual_lbl,
                "evidence_confidence": ev_conf,
                "effective_credit": round(credit, 4),
                "gap_category": gap_cat,
            }
        )

        res_obj = SkillGapResult(
            skill_id=req.skill_id,
            original_required_term=req.original_term,
            requirement_type=req.requirement_type,
            gap_category=gap_cat,
            required_level=req_lvl,
            required_label=req.minimum_proficiency_label,
            actual_level=actual_lvl,
            actual_label=actual_lbl,
            proficiency_gap=prof_gap,
            evidence_status=ev_status,
            evidence_confidence=ev_conf,
            requirement_rationale=req.extraction_rationale,
            recommendation_trace=trace,
            priority=priority,
        )
        pending_results.append((res_obj, ev_rows))

    role_match_score = round((weighted_credit_sum / total_weight_sum) * 100.0, 2) if total_weight_sum > 0 else 0.0
    mandatory_coverage_pct = round((mand_met / mand_count) * 100.0, 2) if mand_count > 0 else 100.0
    preferred_coverage_pct = round((pref_met / pref_count) * 100.0, 2) if pref_count > 0 else 100.0
    evidence_coverage_pct = round((evidenced_req_count / len(req_skills)) * 100.0, 2) if req_skills else 0.0

    readiness_notes = [
        "Role-match score reflects alignment between your current skill profile and this job description, NOT a placement eligibility decision.",
    ]
    if counts["insufficient_evidence"] > 0:
        readiness_notes.append(
            f"{counts['insufficient_evidence']} required skill(s) exist in your profile with INSUFFICIENT_EVIDENCE (not counted as zero, withheld from mastery credit until verified/documented)."
        )
    if evidence_coverage_pct < 50.0:
        readiness_notes.append(
            "Evidence coverage is below 50%; link verified GitHub projects or assessments to strengthen confidence."
        )

    scoring_breakdown = {
        "formula": "role_match_score = 100 * sum(W_i * effective_credit_i) / sum(W_i); where effective_credit_i = (actual/required) * (0.70 + 0.30 * confidence) for evidenced skills, and 0 for MISSING or INSUFFICIENT_EVIDENCE.",
        "mandatory_weight": jd.mandatory_weight,
        "preferred_weight": jd.preferred_weight,
        "confidence_factor_enabled": jd.confidence_factor_enabled,
        "items": formula_items,
    }

    analysis = SkillGapAnalysis(
        institution_id=student.institution_id,
        student_id=student.id,
        job_description_id=jd.id,
        requirement_version_id=latest_ver.id,
        target_role_title=jd.title,
        role_match_score=role_match_score,
        mandatory_coverage_pct=mandatory_coverage_pct,
        preferred_coverage_pct=preferred_coverage_pct,
        evidence_coverage_pct=evidence_coverage_pct,
        scoring_formula_version="v1.0",
        scoring_breakdown=scoring_breakdown,
        summary_counts=counts,
        readiness_notes=readiness_notes,
        is_latest=True,
        analyzed_at=datetime.now(timezone.utc),
    )
    db.add(analysis)
    db.flush()

    for res_obj, ev_rows in pending_results:
        res_obj.analysis_id = analysis.id
        db.add(res_obj)
        db.flush()
        for ev in ev_rows:
            db.add(
                SkillGapEvidence(
                    gap_result_id=res_obj.id,
                    skill_evidence_id=ev.id,
                    evidence_source=ev.evidence_source,
                    evidence_reference=ev.evidence_reference,
                    evidence_description=ev.evidence_description,
                    verification_status=ev.verification_status,
                    source_reliability=ev.source_reliability,
                )
            )

    db.add(
        SkillGapAnalysisHistory(
            analysis_id=analysis.id,
            student_id=student.id,
            job_description_id=jd.id,
            role_match_score=role_match_score,
            mandatory_coverage_pct=mandatory_coverage_pct,
            preferred_coverage_pct=preferred_coverage_pct,
            snapshot={
                "summary_counts": counts,
                "evidence_coverage_pct": evidence_coverage_pct,
                "version": latest_ver.version_number,
            },
        )
    )
    db.commit()
    return serialize_gap_analysis(db, analysis, taxonomy_map)


def serialize_gap_analysis(
    db: Session,
    analysis: SkillGapAnalysis,
    taxonomy_map: dict[str, SkillTaxonomyMapping] | None = None,
) -> dict[str, Any]:
    results = (
        db.query(SkillGapResult)
        .filter(SkillGapResult.analysis_id == analysis.id)
        .all()
    )
    if taxonomy_map is None:
        taxonomy_map = {
            m.skill_id: m
            for m in db.query(SkillTaxonomyMapping)
            .filter(SkillTaxonomyMapping.skill_id.in_([r.skill_id for r in results]))
            .all()
        }

    sections = {
        "meeting_requirements": [],
        "missing_skills": [],
        "requires_improvement": [],
        "insufficient_evidence": [],
    }

    for r in results:
        ev_rows = (
            db.query(SkillGapEvidence)
            .filter(SkillGapEvidence.gap_result_id == r.id)
            .all()
        )
        tax = taxonomy_map.get(r.skill_id)
        entry = {
            "gap_result_id": r.id,
            "skill_id": r.skill_id,
            "skill_name": r.skill.canonical_name if r.skill else r.original_required_term,
            "original_required_term": r.original_required_term,
            "category": r.skill.category.name if (r.skill and r.skill.category) else None,
            "requirement_type": r.requirement_type,
            "gap_category": r.gap_category,
            "required_level": r.required_level,
            "required_label": r.required_label,
            "actual_level": r.actual_level,
            "actual_label": r.actual_label,
            "proficiency_gap": r.proficiency_gap,
            "evidence_status": r.evidence_status,
            "evidence_confidence": r.evidence_confidence,
            "requirement_rationale": r.requirement_rationale,
            "recommendation_trace": r.recommendation_trace,
            "priority": r.priority,
            "taxonomy": {
                "esco_uri": tax.esco_uri if tax else None,
                "esco_label": tax.esco_label if tax else None,
                "onet_element_id": tax.onet_element_id if tax else None,
                "nsqf_reference": tax.nsqf_reference if tax else None,
                "mapped": bool(tax and tax.mapping_verified),
            },
            "supporting_evidence": [
                {
                    "source": e.evidence_source,
                    "reference": e.evidence_reference,
                    "description": e.evidence_description,
                    "verification_status": e.verification_status,
                    "reliability": e.source_reliability,
                }
                for e in ev_rows
            ],
        }
        if r.gap_category == "MEETING_REQUIREMENT":
            sections["meeting_requirements"].append(entry)
        elif r.gap_category == "MISSING":
            sections["missing_skills"].append(entry)
        elif r.gap_category == "REQUIRES_IMPROVEMENT":
            sections["requires_improvement"].append(entry)
        else:
            sections["insufficient_evidence"].append(entry)

    jd = analysis.job_description
    return {
        "analysis_id": analysis.id,
        "student_id": analysis.student_id,
        "job_description_id": analysis.job_description_id,
        "target_role_title": analysis.target_role_title,
        "company_name": jd.company.name if (jd and jd.company) else None,
        "role_category": jd.job_role.role_category if (jd and jd.job_role) else None,
        "source_type": jd.source_type if jd else None,
        "source_url": jd.source_url if jd else None,
        "source_reliability": jd.source_reliability if jd else None,
        "requirement_version": jd.current_version if jd else None,
        "retrieved_at": jd.retrieved_at.isoformat() if (jd and jd.retrieved_at) else None,
        "role_match_score": analysis.role_match_score,
        "mandatory_coverage_pct": analysis.mandatory_coverage_pct,
        "preferred_coverage_pct": analysis.preferred_coverage_pct,
        "evidence_coverage_pct": analysis.evidence_coverage_pct,
        "scoring_formula_version": analysis.scoring_formula_version,
        "scoring_breakdown": analysis.scoring_breakdown,
        "summary_counts": analysis.summary_counts,
        "readiness_notes": analysis.readiness_notes,
        "sections": sections,
        "analyzed_at": analysis.analyzed_at.isoformat() if analysis.analyzed_at else None,
    }
