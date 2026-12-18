from __future__ import annotations

from datetime import datetime, timezone
import threading
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.analytics_models import PredictiveModelVersion, StudentPlacementPrediction
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    CompanyRecruiterMembership,
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import (
    EligibilityEvaluation,
    EligibilityOverride,
    EligibilityRuleResult,
    PlacementDrive,
)
from app.models.entities import StudentPlatformAccount, User
from app.models.gap_models import SkillGapAnalysis, SkillGapResult
from app.models.governance_models import GovernanceDecisionExplanation
from app.models.industry_models import (
    IndustryRoleRequirementProfile,
    IndustryRoleRequirementVersion,
)
from app.models.learning_models import LearningObjective, LearningPath
from app.models.skill_models import Skill, SkillEvidence, StudentSkill

SUPPORTED_DECISION_TYPES = {
    "SKILL_PROFICIENCY",
    "PROFILE_VERIFICATION",
    "SKILL_GAP_ANALYSIS",
    "LEARNING_PATH_PRIORITIZATION",
    "APTITUDE_ASSESSMENT",
    "CODING_ASSESSMENT",
    "TECHNICAL_INTERVIEW",
    "PLACEMENT_ELIGIBILITY",
    "PREDICTIVE_PLACEMENT",
    "CANDIDATE_SHORTLISTING",
    "INDUSTRY_SKILL_DEMAND",
}


def _upsert_explanation(
    db: Session,
    *,
    institution_id: str,
    decision_type: str,
    source_module: str,
    student_id: Optional[str],
    entity_type: str,
    entity_id: str,
    company_id: Optional[str],
    decision_status: str,
    applied_version: str,
    input_data_references: list[dict[str, Any]],
    evidence_references: list[dict[str, Any]],
    positive_factors: list[dict[str, Any]],
    negative_factors: list[dict[str, Any]],
    missing_information: list[str],
    confidence_or_uncertainty: Optional[str],
    limitations: str,
    human_review_status: str,
    decision_timestamp: Optional[datetime],
    existing_map: dict[tuple[str, str], GovernanceDecisionExplanation],
) -> GovernanceDecisionExplanation:
    key = (decision_type, str(entity_id))
    obj = existing_map.get(key)
    ts = decision_timestamp or datetime.now(timezone.utc)
    if obj is None:
        obj = GovernanceDecisionExplanation(
            institution_id=institution_id,
            decision_type=decision_type,
            source_module=source_module,
            student_id=student_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
            company_id=company_id,
            decision_status=decision_status,
            applied_version=applied_version,
            input_data_references=input_data_references,
            evidence_references=evidence_references,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            missing_information=missing_information,
            confidence_or_uncertainty=confidence_or_uncertainty,
            limitations=limitations,
            human_review_status=human_review_status,
            decision_timestamp=ts,
        )
        db.add(obj)
        existing_map[key] = obj
    else:
        obj.decision_status = decision_status
        obj.applied_version = applied_version
        obj.input_data_references = input_data_references
        obj.evidence_references = evidence_references
        obj.positive_factors = positive_factors
        obj.negative_factors = negative_factors
        obj.missing_information = missing_information
        obj.confidence_or_uncertainty = confidence_or_uncertainty
        obj.limitations = limitations
        obj.human_review_status = human_review_status
        obj.decision_timestamp = ts
    return obj


_EXPLANATION_SYNC_LOCK = threading.Lock()


def build_and_sync_explanations(db: Session, *, institution_id: str) -> int:
    """Materialize explainability records strictly from actual persisted source-of-truth rows."""
    with _EXPLANATION_SYNC_LOCK:
        return _build_and_sync_explanations_locked(db, institution_id=institution_id)


def _build_and_sync_explanations_locked(db: Session, *, institution_id: str) -> int:
    existing_map = {
        (row.decision_type, row.entity_id): row
        for row in db.query(GovernanceDecisionExplanation)
        .filter(GovernanceDecisionExplanation.institution_id == institution_id)
        .all()
    }
    count = 0

    # 1. SKILL_PROFICIENCY
    skill_map = {s.id: s for s in db.query(Skill).all()}
    for st_sk in (
        db.query(StudentSkill)
        .filter(StudentSkill.institution_id == institution_id, StudentSkill.is_active.is_(True))
        .all()
    ):
        sk_name = skill_map[st_sk.skill_id].canonical_name if st_sk.skill_id in skill_map else st_sk.skill_id
        ev_rows = (
            db.query(SkillEvidence)
            .filter(SkillEvidence.student_skill_id == st_sk.id)
            .all()
        )
        ev_refs = [
            {
                "source": ev.evidence_source,
                "reference": ev.evidence_reference,
                "verification_status": ev.verification_status,
                "extraction_confidence": ev.extraction_confidence,
            }
            for ev in ev_rows
            if not ev.is_revoked
        ]
        pos = []
        neg = []
        missing = []
        if st_sk.evidence_status == "VERIFIED":
            pos.append({"factor": f"{sk_name} backed by verified evidence", "sources": st_sk.sources})
        elif st_sk.evidence_status in {"STUDENT_PROVIDED", "SYSTEM_DETECTED"}:
            pos.append({"factor": f"{sk_name} recorded from {st_sk.evidence_status.lower()} signals (not independently verified)", "sources": st_sk.sources})
        if st_sk.proficiency_level == "INSUFFICIENT_EVIDENCE":
            missing.append("No verified practical projects, assessments, or external verification supporting mastery.")
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="SKILL_PROFICIENCY",
            source_module="Student Skill Profiling Agent",
            student_id=st_sk.student_id,
            entity_type="student_skill",
            entity_id=st_sk.id,
            company_id=None,
            decision_status=f"{st_sk.proficiency_level} ({st_sk.evidence_status})",
            applied_version="skill-proficiency-v1.0",
            input_data_references=[{"skill_name": sk_name, "evidence_count": st_sk.evidence_count}],
            evidence_references=ev_refs,
            positive_factors=pos,
            negative_factors=neg,
            missing_information=missing,
            confidence_or_uncertainty=f"Evidence confidence={round(float(st_sk.evidence_confidence or 0.0), 2)}",
            limitations="Resume keywords or self-declared skills alone never trigger verified mastery without project, assessment, or platform verification evidence.",
            human_review_status="CONFIRMED" if st_sk.confirmation_status == "CONFIRMED" else "PENDING_STUDENT_CONFIRMATION",
            decision_timestamp=st_sk.updated_at or st_sk.last_extracted_at,
            existing_map=existing_map,
        )
        count += 1

    # 2. PROFILE_VERIFICATION
    for acc in (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.institution_id == institution_id)
        .all()
    ):
        pos = []
        neg = []
        missing = []
        if acc.verification_status == "VERIFIED":
            pos.append({"factor": f"{acc.platform} verified (score={acc.verification_score})", "ownership": acc.ownership_status})
        else:
            neg.append({"factor": f"{acc.platform} status is {acc.verification_status}", "explanation": acc.status_explanation})
        if acc.ownership_status != "VERIFIED":
            missing.append(f"Account ownership currently '{acc.ownership_status}' (challenge or OAuth confirmation incomplete).")
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="PROFILE_VERIFICATION",
            source_module="Multi-Platform Profile Verification Agent",
            student_id=acc.student_id,
            entity_type="student_platform_account",
            entity_id=acc.id,
            company_id=None,
            decision_status=acc.verification_status,
            applied_version=f"verification-rule-v{acc.rule_version}",
            input_data_references=[{"platform": acc.platform, "url": acc.normalized_url, "score": acc.verification_score}],
            evidence_references=[{"ownership_method": acc.ownership_method, "ownership_ref": acc.ownership_evidence_ref, "coverage": acc.evidence_coverage}],
            positive_factors=pos,
            negative_factors=neg,
            missing_information=missing,
            confidence_or_uncertainty=f"Evidence coverage={round(float(acc.evidence_coverage or 0.0), 2)}",
            limitations=acc.status_explanation or "Verification checks public platform evidence and ownership; private repository contents remain excluded.",
            human_review_status="VERIFIED" if acc.verification_status == "VERIFIED" else "REVIEW_ELIGIBLE",
            decision_timestamp=acc.last_verified_at or acc.updated_at,
            existing_map=existing_map,
        )
        count += 1

    # 3. SKILL_GAP_ANALYSIS
    for ga in (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.institution_id == institution_id)
        .all()
    ):
        res_rows = db.query(SkillGapResult).filter(SkillGapResult.analysis_id == ga.id).all()
        pos = [{"factor": f"{r.original_required_term} meets requirement ({r.actual_label})", "skill_id": r.skill_id} for r in res_rows if r.gap_category == "MEETS_REQUIREMENT"]
        neg = [{"factor": f"{r.original_required_term}: {r.gap_category}", "required": r.required_label, "actual": r.actual_label, "rationale": r.requirement_rationale} for r in res_rows if r.gap_category in {"MISSING", "NEEDS_IMPROVEMENT"}]
        missing = [f"{r.original_required_term}: INSUFFICIENT_EVIDENCE ({r.recommendation_trace})" for r in res_rows if r.gap_category == "INSUFFICIENT_EVIDENCE"]
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="SKILL_GAP_ANALYSIS",
            source_module="Industry Skill Gap Analysis Agent",
            student_id=ga.student_id,
            entity_type="skill_gap_analysis",
            entity_id=ga.id,
            company_id=None,
            decision_status=f"Match {ga.role_match_score:.1f}% ({ga.target_role_title})",
            applied_version=ga.scoring_formula_version,
            input_data_references=[{"job_description_id": ga.job_description_id, "requirement_version_id": ga.requirement_version_id}],
            evidence_references=[{"mandatory_coverage_pct": ga.mandatory_coverage_pct, "preferred_coverage_pct": ga.preferred_coverage_pct, "evidence_coverage_pct": ga.evidence_coverage_pct}],
            positive_factors=pos,
            negative_factors=neg,
            missing_information=missing,
            confidence_or_uncertainty=f"Evidence coverage={ga.evidence_coverage_pct:.1f}%",
            limitations="Role-match score reflects deterministic weighted coverage of the referenced JD version, not a hiring verdict.",
            human_review_status="NOT_REQUIRED",
            decision_timestamp=ga.analyzed_at,
            existing_map=existing_map,
        )
        count += 1

    # 4. LEARNING_PATH_PRIORITIZATION
    for lp in (
        db.query(LearningPath)
        .filter(LearningPath.institution_id == institution_id)
        .all()
    ):
        objs = (
            db.query(LearningObjective)
            .filter(LearningObjective.learning_path_id == lp.id)
            .order_by(LearningObjective.order_index.asc())
            .all()
        )
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="LEARNING_PATH_PRIORITIZATION",
            source_module="Personalized Learning Path Agent",
            student_id=lp.student_id,
            entity_type="learning_path",
            entity_id=lp.id,
            company_id=None,
            decision_status=f"{lp.status} ({lp.overall_progress_pct:.1f}%)",
            applied_version=f"roadmap-v{lp.current_version}",
            input_data_references=[{"target_role": lp.target_role, "gap_analysis_id": lp.gap_analysis_id}],
            evidence_references=[{"skill": o.skill_name, "priority": o.priority_label, "rationale": o.priority_rationale} for o in objs[:8]],
            positive_factors=[{"factor": f"{o.skill_name} prioritized ({o.priority_label})", "hours": o.estimated_hours} for o in objs[:5]],
            negative_factors=[],
            missing_information=[] if objs else ["No learning objectives generated yet."],
            confidence_or_uncertainty="Deterministic prerequisite & mandatory-gap weighted ranking.",
            limitations="Progress reflects verified/completed activities rather than passive link clicks.",
            human_review_status="NOT_REQUIRED",
            decision_timestamp=lp.updated_at or lp.created_at,
            existing_map=existing_map,
        )
        count += 1

    # 5, 6, 7. APTITUDE / CODING / TECHNICAL_INTERVIEW
    for att in (
        db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.institution_id == institution_id)
        .all()
    ):
        atype = (att.assessment_type or "").upper()
        if atype == "APTITUDE":
            dtype = "APTITUDE_ASSESSMENT"
        elif atype == "CODING":
            dtype = "CODING_ASSESSMENT"
        elif atype in {"INTERVIEW", "MOCK_INTERVIEW"}:
            dtype = "TECHNICAL_INTERVIEW"
        else:
            continue
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type=dtype,
            source_module="Assessment & Mock Interview Agent",
            student_id=att.student_id,
            entity_type="assessment_attempt",
            entity_id=att.id,
            company_id=None,
            decision_status=f"{att.status} ({att.percentage:.1f}%)" if att.percentage is not None else att.status,
            applied_version=f"difficulty-{att.difficulty_selected}",
            input_data_references=[{"title": att.title, "target_role": att.target_role, "target_skills": att.target_skills}],
            evidence_references=[{"total_score": att.total_score, "max_score": att.max_score, "scoring_formula": att.scoring_formula}],
            positive_factors=[{"factor": att.difficulty_rationale}],
            negative_factors=[] if (att.percentage or 0) >= 50 else [{"factor": "Score below 50% benchmark threshold"}],
            missing_information=["Attempt not yet submitted."] if att.status != "SUBMITTED" else [],
            confidence_or_uncertainty=att.scoring_formula or "Deterministic rubric evaluation",
            limitations="Assessment results serve as skill evidence and never auto-reject candidates unilaterally.",
            human_review_status="APPEALABLE",
            decision_timestamp=att.submitted_at or att.started_at,
            existing_map=existing_map,
        )
        count += 1

    # 8. PLACEMENT_ELIGIBILITY
    drives_map = {
        d.id: d
        for d in db.query(PlacementDrive).filter(PlacementDrive.institution_id == institution_id).all()
    }
    for ev in (
        db.query(EligibilityEvaluation)
        .filter(EligibilityEvaluation.institution_id == institution_id)
        .all()
    ):
        drv = drives_map.get(ev.drive_id)
        rules = db.query(EligibilityRuleResult).filter(EligibilityRuleResult.evaluation_id == ev.id).all()
        overrides = db.query(EligibilityOverride).filter(EligibilityOverride.evaluation_id == ev.id).all()
        pos = [{"rule": r.criterion_label, "student_value": r.student_value_display, "requirement": r.requirement_display} for r in rules if r.outcome == "PASS"]
        neg = [{"rule": r.criterion_label, "student_value": r.student_value_display, "requirement": r.requirement_display, "explanation": r.explanation} for r in rules if r.outcome == "FAIL"]
        missing = [f"{r.criterion_label}: {r.outcome} ({r.explanation})" for r in rules if r.outcome in {"INSUFFICIENT_DATA", "UNVERIFIED", "PENDING_REVIEW"}]
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="PLACEMENT_ELIGIBILITY",
            source_module="Placement Eligibility Agent",
            student_id=ev.student_id,
            entity_type="eligibility_evaluation",
            entity_id=ev.id,
            company_id=drv.company_id if drv else None,
            decision_status=ev.status,
            applied_version=f"rule-set-v{ev.rule_set_version}",
            input_data_references=[{"drive_id": ev.drive_id, "drive_title": drv.title if drv else ev.drive_id, "company": drv.company_name if drv else None}],
            evidence_references=[{"passed": ev.passed_count, "failed": ev.failed_count, "missing": ev.missing_count, "overrides_count": len(overrides)}],
            positive_factors=pos,
            negative_factors=neg,
            missing_information=missing,
            confidence_or_uncertainty=f"Deterministic rule engine ({ev.passed_count} passed / {ev.failed_count} failed / {ev.missing_count} missing)",
            limitations=ev.summary_explanation,
            human_review_status="OVERRIDDEN" if overrides else ("PENDING_REVIEW" if ev.status in {"INSUFFICIENT_DATA", "PENDING_REVIEW"} else "AUTOMATED_DETERMINISTIC"),
            decision_timestamp=ev.evaluated_at,
            existing_map=existing_map,
        )
        count += 1

    # 9. PREDICTIVE_PLACEMENT
    models_map = {
        m.id: m
        for m in db.query(PredictiveModelVersion).filter(PredictiveModelVersion.institution_id == institution_id).all()
    }
    for pred in (
        db.query(StudentPlacementPrediction)
        .filter(StudentPlacementPrediction.institution_id == institution_id, StudentPlacementPrediction.is_latest.is_(True))
        .all()
    ):
        mv = models_map.get(pred.model_version_id)
        cf = pred.contributing_features or {}
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="PREDICTIVE_PLACEMENT",
            source_module="Predictive Placement Analytics Agent",
            student_id=pred.student_id,
            entity_type="student_placement_prediction",
            entity_id=pred.id,
            company_id=None,
            decision_status=pred.readiness_label,
            applied_version=f"{mv.algorithm}-v{mv.version_number}" if mv else pred.model_version_id,
            input_data_references=[{"target": pred.prediction_target, "data_completeness_pct": pred.data_completeness_pct}],
            evidence_references=[{"model_metrics": mv.metrics_json if mv else {}}],
            positive_factors=[f for f in cf.get("top_factors", []) if f.get("value") is not None],
            negative_factors=[],
            missing_information=[f"Missing signal: {m}" for m in cf.get("missing_features", [])],
            confidence_or_uncertainty=pred.confidence_note,
            limitations=f"{pred.limitations} Correlation in historical cohorts does not establish causation.",
            human_review_status="ADVISORY_ONLY",
            decision_timestamp=pred.predicted_at,
            existing_map=existing_map,
        )
        count += 1

    # 10. CANDIDATE_SHORTLISTING
    offers_by_app = {
        o.application_id: o
        for o in db.query(PlacementOffer).filter(PlacementOffer.institution_id == institution_id).all()
    }
    for app in (
        db.query(StudentApplication)
        .filter(StudentApplication.institution_id == institution_id)
        .all()
    ):
        drv = drives_map.get(app.drive_id)
        off = offers_by_app.get(app.id)
        pos = []
        neg = []
        if app.status in {"SHORTLISTED", "SELECTED", "OFFER_RELEASED", "OFFER_ACCEPTED"}:
            pos.append({"stage": app.current_stage, "feedback": app.recruiter_feedback})
        if app.status == "REJECTED":
            neg.append({"rejection_reason": app.rejection_reason or "Recorded by recruiter workflow", "feedback": app.recruiter_feedback})
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="CANDIDATE_SHORTLISTING",
            source_module="Placement Drive & Recruiter Portal",
            student_id=app.student_id,
            entity_type="student_application",
            entity_id=app.id,
            company_id=drv.company_id if drv else None,
            decision_status=app.status,
            applied_version=f"drive-v{drv.active_version}" if drv else "drive-v1",
            input_data_references=[{"drive_id": app.drive_id, "eligibility_evaluation_id": app.eligibility_evaluation_id}],
            evidence_references=[{"offer_status": off.offer_status}] if off else [],
            positive_factors=pos,
            negative_factors=neg,
            missing_information=[],
            confidence_or_uncertainty="Human recruiter selection stage",
            limitations="Recruiter decisions are governed by company criteria and student consent rules; AI scores never auto-select candidates.",
            human_review_status="HUMAN_DECISION",
            decision_timestamp=app.updated_at or app.applied_at,
            existing_map=existing_map,
        )
        count += 1

    # 11. INDUSTRY_SKILL_DEMAND
    for rp in (
        db.query(IndustryRoleRequirementProfile)
        .filter(IndustryRoleRequirementProfile.institution_id == institution_id)
        .all()
    ):
        ver = (
            db.query(IndustryRoleRequirementVersion)
            .filter(
                IndustryRoleRequirementVersion.profile_id == rp.id,
                IndustryRoleRequirementVersion.version_number == rp.current_version,
            )
            .first()
        )
        _upsert_explanation(
            db,
            institution_id=institution_id,
            decision_type="INDUSTRY_SKILL_DEMAND",
            source_module="Industry Skill Demand Intelligence Agent",
            student_id=None,
            entity_type="industry_role_requirement_profile",
            entity_id=rp.id,
            company_id=None,
            decision_status="APPROVED_FOR_GAP" if rp.is_approved_for_gap_agent else "AGGREGATED_DRAFT",
            applied_version=f"role-profile-v{rp.current_version}",
            input_data_references=[{"role_name": rp.role_name, "sample_size": rp.sample_size, "companies_count": rp.companies_count}],
            evidence_references=(ver.source_references[:6] if ver else []),
            positive_factors=[{"skill": s["skill_name"], "demand_pct": s["demand_pct"]} for s in (ver.required_skills_json if ver else [])[:8]],
            negative_factors=[],
            missing_information=[] if rp.sample_size >= 5 else [f"Small sample size ({rp.sample_size} posting(s))."],
            confidence_or_uncertainty=f"Derived from {rp.sample_size} distinct valid postings",
            limitations=rp.limitations or "Reflects ingested postings only, not total labor market.",
            human_review_status="APPROVED" if rp.is_approved_for_gap_agent else "PENDING_TNP_APPROVAL",
            decision_timestamp=rp.updated_at,
            existing_map=existing_map,
        )
        count += 1

    db.commit()
    return count


def serialize_explanation(exp: GovernanceDecisionExplanation, redact_for_recruiter: bool = False) -> dict[str, Any]:
    return {
        "id": exp.id,
        "institution_id": exp.institution_id,
        "decision_type": exp.decision_type,
        "source_module": exp.source_module,
        "student_id": exp.student_id,
        "entity_type": exp.entity_type,
        "entity_id": exp.entity_id,
        "company_id": exp.company_id,
        "decision_status": exp.decision_status,
        "applied_version": exp.applied_version,
        "input_data_references": exp.input_data_references,
        "evidence_references": exp.evidence_references,
        "positive_factors": exp.positive_factors,
        "negative_factors": exp.negative_factors,
        "missing_information": exp.missing_information,
        "confidence_or_uncertainty": exp.confidence_or_uncertainty,
        "limitations": exp.limitations if not redact_for_recruiter else "Company-scoped candidate decision record.",
        "human_review_status": exp.human_review_status,
        "decision_timestamp": exp.decision_timestamp.isoformat() if exp.decision_timestamp else None,
    }


def authorize_decision_access(db: Session, exp: GovernanceDecisionExplanation, user: User) -> bool:
    if exp.institution_id != user.institution_id:
        raise HTTPException(status_code=403, detail="Cross-tenant decision access denied.")
    if user.role == "tnp_admin":
        return False
    if user.role == "student":
        if exp.decision_type == "INDUSTRY_SKILL_DEMAND" and exp.decision_status == "APPROVED_FOR_GAP":
            return False
        if exp.student_id != user.id:
            raise HTTPException(status_code=403, detail="Students can inspect only their own decision explanations.")
        # Never expose predictive risk outputs directly as hiring verdict if withheld; internal recruiter feedback also guarded
        if exp.decision_type == "PREDICTIVE_PLACEMENT":
            raise HTTPException(status_code=403, detail="Institutional predictive readiness estimates are restricted to T&P governance officers.")
        return False
    if user.role == "recruiter":
        if exp.decision_type == "PREDICTIVE_PLACEMENT":
            raise HTTPException(status_code=403, detail="Predictors cannot be exposed to recruiters.")
        if not exp.company_id:
            raise HTTPException(status_code=403, detail="Recruiter access requires a company-authorized decision record.")
        mem = (
            db.query(CompanyRecruiterMembership)
            .filter(
                CompanyRecruiterMembership.company_id == exp.company_id,
                CompanyRecruiterMembership.user_id == user.id,
                CompanyRecruiterMembership.is_active.is_(True),
            )
            .first()
        )
        if not mem:
            raise HTTPException(status_code=403, detail="Recruiter is not authorized for this company's decision record.")
        return True
    raise HTTPException(status_code=403, detail="Unauthorized role.")
