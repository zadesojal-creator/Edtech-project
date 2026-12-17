"""Deterministic Placement Eligibility Evaluator & Cross-Agent Evidence Collector."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentResult
from app.models.eligibility_models import (
    EligibilityAuditLog,
    EligibilityEvaluation,
    EligibilityEvidence,
    EligibilityOverride,
    EligibilityRule,
    EligibilityRuleResult,
    PlacementDrive,
    PlacementDriveRuleSet,
)
from app.models.entities import StudentPlatformAccount, User
from app.models.enums import ProficiencyLevel, SkillEvidenceStatus, VerificationStatus
from app.models.gap_models import SkillGapAnalysis, SkillGapResult
from app.models.skill_models import StudentAcademicDetail, StudentProfile, StudentProject, StudentSkill
from app.services.eligibility.rule_validator import format_requirement_display

PROFICIENCY_RANK = {
    ProficiencyLevel.INSUFFICIENT_EVIDENCE.value: 0,
    ProficiencyLevel.BEGINNER.value: 1,
    ProficiencyLevel.INTERMEDIATE.value: 2,
    ProficiencyLevel.ADVANCED.value: 3,
    ProficiencyLevel.EXPERT.value: 4,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def collect_student_eligibility_facts(db: Session, student: User) -> dict[str, Any]:
    """
    Collect actual persisted records across Academic, Skill Profiling, Profile Verification,
    Assessment & Mock Interview, and Skill Gap Analysis (context only).
    Missing fields remain `None` (never defaulted to 0).
    """
    acad = (
        db.query(StudentAcademicDetail)
        .filter(StudentAcademicDetail.student_id == student.id)
        .first()
    )
    profile = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()

    # Active skills + verification statuses
    st_skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True))
        .all()
    )
    skill_map: dict[str, dict[str, Any]] = {}
    for sk_row in st_skills:
        if sk_row.skill:
            key = sk_row.skill.canonical_name.lower()
            skill_map[key] = {
                "canonical_name": sk_row.skill.canonical_name,
                "proficiency": sk_row.proficiency_level,
                "proficiency_rank": PROFICIENCY_RANK.get(sk_row.proficiency_level, 0),
                "evidence_status": sk_row.evidence_status,
                "is_verified": sk_row.evidence_status == SkillEvidenceStatus.VERIFIED.value,
                "is_confirmed": sk_row.confirmation_status == "CONFIRMED",
            }

    # Verified external profiles
    ext_accounts = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == student.id)
        .all()
    )
    verified_platform_count = sum(
        1 for a in ext_accounts if a.verification_status == VerificationStatus.VERIFIED.value
    )

    # Projects
    projects = db.query(StudentProject).filter(StudentProject.student_id == student.id).all()

    # Assessments (latest/best scores per type)
    assess_rows = (
        db.query(AssessmentResult)
        .filter(AssessmentResult.student_id == student.id)
        .order_by(AssessmentResult.created_at.desc())
        .all()
    )
    best_by_type: dict[str, AssessmentResult] = {}
    for ar in assess_rows:
        cur = best_by_type.get(ar.assessment_type)
        if cur is None or ar.percentage > cur.percentage:
            best_by_type[ar.assessment_type] = ar

    # Gap analysis explanatory context (never used to auto-reject unless rule exists)
    latest_gaps = (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.student_id == student.id, SkillGapAnalysis.is_latest.is_(True))
        .order_by(SkillGapAnalysis.analyzed_at.desc())
        .all()
    )
    gap_context: dict[str, Any] = {"analyses": []}
    for ga in latest_gaps[:2]:
        unmet = (
            db.query(SkillGapResult)
            .filter(
                SkillGapResult.analysis_id == ga.id,
                SkillGapResult.gap_category != "MEETING_REQUIREMENT",
            )
            .all()
        )
        gap_context["analyses"].append(
            {
                "target_role": ga.target_role_title,
                "role_match_score": ga.role_match_score,
                "unmet_skills": [
                    (u.skill.canonical_name if u.skill else u.original_required_term) for u in unmet
                ],
            }
        )

    internships = (profile.internships or []) if profile else []
    certs_raw = (profile.certifications or []) if profile else []
    cert_names = [
        (c.get("name") if isinstance(c, dict) else str(c)).strip()
        for c in certs_raw
        if (c.get("name") if isinstance(c, dict) else str(c)).strip()
    ]
    docs_raw = (acad.verified_documents or []) if acad else []
    doc_names = [
        (d.get("name") if isinstance(d, dict) else str(d)).strip()
        for d in docs_raw
        if (d.get("name") if isinstance(d, dict) else str(d)).strip()
    ]

    branch_val = (acad.department if acad else None) or student.department
    grad_year_val = (acad.graduation_year if acad else None) or student.graduation_year

    facts: dict[str, Any] = {
        "cgpa": acad.cgpa if acad else None,
        "percentage": acad.percentage if acad else None,
        "graduation_year": grad_year_val,
        "branch": branch_val,
        "degree": acad.degree if acad else None,
        "tenth_percentage": acad.tenth_percentage if acad else None,
        "twelfth_percentage": acad.twelfth_percentage if acad else None,
        "active_backlogs": acad.active_backlogs if acad else None,
        "historical_backlogs": acad.historical_backlogs if acad else None,
        "academic_verified": acad.academic_verified if acad else False,
        "required_skills": [v["canonical_name"] for v in skill_map.values()],
        "skill_details": skill_map,
        "mandatory_certifications": cert_names,
        "verified_platforms": verified_platform_count,
        "aptitude_score": best_by_type["APTITUDE"].score if "APTITUDE" in best_by_type else None,
        "aptitude_pct": best_by_type["APTITUDE"].percentage if "APTITUDE" in best_by_type else None,
        "coding_score": best_by_type["CODING"].score if "CODING" in best_by_type else None,
        "interview_score": (
            best_by_type["TECHNICAL_INTERVIEW"].score if "TECHNICAL_INTERVIEW" in best_by_type else None
        ),
        "internship_count": len(internships) if profile else None,
        "project_count": len(projects),
        "verified_documents": doc_names,
        "gap_context": gap_context,
        "evidence_records": [
            {
                "source_module": "AcademicRecords",
                "record_id": acad.id if acad else None,
                "summary": f"CGPA={acad.cgpa if acad else None}, Branch={branch_val}, ActiveBacklogs={acad.active_backlogs if acad else None}",
                "verification_status": "VERIFIED" if (acad and acad.academic_verified) else "STUDENT_PROVIDED",
            },
            {
                "source_module": "SkillProfiling",
                "record_id": profile.id if profile else None,
                "summary": f"{len(skill_map)} active skills ({sum(1 for v in skill_map.values() if v['is_verified'])} verified), {len(projects)} projects",
                "verification_status": "VERIFIED" if any(v["is_verified"] for v in skill_map.values()) else "PARTIALLY_SUPPORTED",
            },
            {
                "source_module": "AssessmentAgent",
                "record_id": None,
                "summary": f"Completed tracks: {', '.join(sorted(best_by_type.keys())) or 'None'}",
                "verification_status": "INTERNAL_EVALUATED" if best_by_type else "UNAVAILABLE",
            },
        ],
    }
    return facts


def _eval_single_rule(rule: EligibilityRule, facts: dict[str, Any]) -> dict[str, Any]:
    fk = rule.field_key
    op = rule.operator
    target = rule.target_value
    req_disp = format_requirement_display(op, target)

    # Special handling for skill checks & minimum skill proficiency
    if fk == "required_skills":
        req_list = target if isinstance(target, list) else [str(target)]
        req_lower = [str(x).strip().lower() for x in req_list if str(x).strip()]
        skill_details: dict[str, dict[str, Any]] = facts["skill_details"]

        present = [r for r in req_lower if r in skill_details]
        missing = [r for r in req_lower if r not in skill_details]
        unverified = [
            r for r in present if rule.requires_verified and not skill_details[r]["is_verified"]
        ]

        if not skill_details and len(present) == 0:
            return {
                "student_value_display": "No skill profile data",
                "requirement_display": req_disp,
                "outcome": "INSUFFICIENT_DATA",
                "explanation": f"No active skills recorded in student profile to evaluate {', '.join(req_list)}.",
            }
        if missing:
            outcome = "CONDITIONAL" if (rule.allow_conditional or not rule.is_mandatory) else "FAIL"
            return {
                "student_value_display": f"Matched {len(present)}/{len(req_lower)} ({', '.join(present) or 'none'})",
                "requirement_display": req_disp,
                "outcome": outcome,
                "explanation": f"Missing required skill(s): {', '.join(missing)}.",
            }
        if unverified:
            return {
                "student_value_display": f"Present but unverified: {', '.join(unverified)}",
                "requirement_display": f"{req_disp} (Verified required)",
                "outcome": "PENDING_REVIEW",
                "explanation": (
                    f"Skill(s) {', '.join(unverified)} exist in student profile but lack independent VERIFIED evidence."
                ),
            }
        return {
            "student_value_display": f"All {len(req_lower)} verified/present",
            "requirement_display": req_disp,
            "outcome": "PASS",
            "explanation": f"Student satisfies required skill criteria ({', '.join(req_list)}).",
        }

    if fk == "min_skill_proficiency" and isinstance(target, dict):
        sk_name = str(target.get("skill") or "").strip()
        min_lvl = str(target.get("min_level") or "INTERMEDIATE").strip().upper()
        min_rank = PROFICIENCY_RANK.get(min_lvl, 2)
        entry = facts["skill_details"].get(sk_name.lower())
        if not entry:
            return {
                "student_value_display": f"{sk_name}: Not recorded",
                "requirement_display": f"{sk_name} >= {min_lvl}",
                "outcome": "FAIL" if rule.is_mandatory else "CONDITIONAL",
                "explanation": f"Required skill '{sk_name}' (>= {min_lvl}) is not in student's profile.",
            }
        if entry["proficiency_rank"] == 0:
            return {
                "student_value_display": f"{sk_name}: INSUFFICIENT_EVIDENCE",
                "requirement_display": f"{sk_name} >= {min_lvl}",
                "outcome": "INSUFFICIENT_DATA",
                "explanation": f"'{sk_name}' has INSUFFICIENT_EVIDENCE; practical/verified proof needed.",
            }
        if rule.requires_verified and not entry["is_verified"]:
            return {
                "student_value_display": f"{sk_name}: {entry['proficiency']} ({entry['evidence_status']})",
                "requirement_display": f"{sk_name} >= {min_lvl} (Verified)",
                "outcome": "PENDING_REVIEW",
                "explanation": f"'{sk_name}' proficiency {entry['proficiency']} requires independent verification.",
            }
        if entry["proficiency_rank"] >= min_rank:
            return {
                "student_value_display": f"{sk_name}: {entry['proficiency']}",
                "requirement_display": f"{sk_name} >= {min_lvl}",
                "outcome": "PASS",
                "explanation": f"'{sk_name}' proficiency ({entry['proficiency']}) meets minimum {min_lvl}.",
            }
        return {
            "student_value_display": f"{sk_name}: {entry['proficiency']}",
            "requirement_display": f"{sk_name} >= {min_lvl}",
            "outcome": "CONDITIONAL" if rule.allow_conditional else "FAIL",
            "explanation": f"'{sk_name}' proficiency ({entry['proficiency']}) is below required {min_lvl}.",
        }

    actual = facts.get(fk)

    # EXISTS / NOT_EXISTS operators
    if op == "EXISTS":
        if actual is None or actual == [] or actual == "":
            return {
                "student_value_display": "Missing / Unavailable",
                "requirement_display": req_disp,
                "outcome": "INSUFFICIENT_DATA",
                "explanation": f"Required data for '{rule.criterion_label}' is missing or unavailable.",
            }
        return {
            "student_value_display": str(actual),
            "requirement_display": req_disp,
            "outcome": "PASS",
            "explanation": f"'{rule.criterion_label}' record exists ({actual}).",
        }

    if op == "NOT_EXISTS":
        if actual is None or actual == [] or actual == "":
            return {
                "student_value_display": "None",
                "requirement_display": req_disp,
                "outcome": "PASS",
                "explanation": f"'{rule.criterion_label}' is absent as required.",
            }
        return {
            "student_value_display": str(actual),
            "requirement_display": req_disp,
            "outcome": "FAIL",
            "explanation": f"'{rule.criterion_label}' exists ({actual}) when NOT_EXISTS was required.",
        }

    # Missing required field -> NEVER convert silently into FAIL!
    if actual is None:
        return {
            "student_value_display": "Unavailable / Not Provided",
            "requirement_display": req_disp,
            "outcome": "INSUFFICIENT_DATA",
            "explanation": (
                f"Student record for '{rule.criterion_label}' is missing or unavailable; "
                "cannot evaluate pass/fail without data."
            ),
        }

    # Unverified check when verification is explicitly required
    if rule.requires_verified and fk in {
        "cgpa", "percentage", "active_backlogs", "historical_backlogs", "tenth_percentage", "twelfth_percentage"
    } and not facts.get("academic_verified"):
        return {
            "student_value_display": f"{actual} (Unverified self-reported)",
            "requirement_display": f"{req_disp} (Verified)",
            "outcome": "PENDING_REVIEW",
            "explanation": f"'{rule.criterion_label}' ({actual}) requires T&P verification before final clearance.",
        }

    # List membership checks (e.g. verified_documents, mandatory_certifications)
    if isinstance(actual, list):
        actual_lower = {str(x).strip().lower() for x in actual}
        if isinstance(target, list):
            req_lower = [str(x).strip().lower() for x in target]
            if op == "IN":
                missing_items = [x for x in req_lower if x not in actual_lower]
                if not missing_items:
                    return {
                        "student_value_display": ", ".join(str(x) for x in actual) or "None",
                        "requirement_display": req_disp,
                        "outcome": "PASS",
                        "explanation": f"All required items present in '{rule.criterion_label}'.",
                    }
                outcome = "CONDITIONAL" if (rule.allow_conditional or fk == "verified_documents") else "FAIL"
                return {
                    "student_value_display": ", ".join(str(x) for x in actual) or "None",
                    "requirement_display": req_disp,
                    "outcome": outcome,
                    "explanation": f"Missing required items in '{rule.criterion_label}': {', '.join(missing_items)}.",
                }

    # Scalar comparisons (numeric or string)
    passed = False
    try:
        if op in {"GREATER_THAN", "GREATER_THAN_OR_EQUAL", "LESS_THAN", "LESS_THAN_OR_EQUAL"}:
            a_num = float(actual)
            t_num = float(target)
            if op == "GREATER_THAN":
                passed = a_num > t_num
            elif op == "GREATER_THAN_OR_EQUAL":
                passed = a_num >= t_num
            elif op == "LESS_THAN":
                passed = a_num < t_num
            elif op == "LESS_THAN_OR_EQUAL":
                passed = a_num <= t_num
        elif op == "EQUALS":
            passed = str(actual).strip().lower() == str(target).strip().lower()
        elif op == "NOT_EQUALS":
            passed = str(actual).strip().lower() != str(target).strip().lower()
        elif op == "IN":
            allowed_norm = {str(x).strip().lower() for x in (target or [])}
            passed = str(actual).strip().lower() in allowed_norm
        elif op == "NOT_IN":
            blocked_norm = {str(x).strip().lower() for x in (target or [])}
            passed = str(actual).strip().lower() not in blocked_norm
    except (TypeError, ValueError):
        return {
            "student_value_display": str(actual),
            "requirement_display": req_disp,
            "outcome": "INSUFFICIENT_DATA",
            "explanation": f"Could not compare '{actual}' against '{target}' for '{rule.criterion_label}'.",
        }

    if passed:
        return {
            "student_value_display": str(actual),
            "requirement_display": req_disp,
            "outcome": "PASS",
            "explanation": f"'{rule.criterion_label}' ({actual}) satisfies configured criterion ({req_disp}).",
        }

    outcome = "CONDITIONAL" if (rule.allow_conditional or not rule.is_mandatory) else "FAIL"
    return {
        "student_value_display": str(actual),
        "requirement_display": req_disp,
        "outcome": outcome,
        "explanation": (
            f"'{rule.criterion_label}' ({actual}) does not satisfy configured requirement ({req_disp})."
            + (f" Condition: {rule.conditional_note}" if (outcome == "CONDITIONAL" and rule.conditional_note) else "")
        ),
    }


def _aggregate_group_outcome(outcomes: list[str], logic_op: str) -> str:
    """Evaluate AND / OR group over list of rule outcomes."""
    if not outcomes:
        return "PASS"
    if logic_op == "OR":
        if "PASS" in outcomes:
            return "PASS"
        if "CONDITIONAL" in outcomes:
            return "CONDITIONAL"
        if "PENDING_REVIEW" in outcomes:
            return "PENDING_REVIEW"
        if "INSUFFICIENT_DATA" in outcomes:
            return "INSUFFICIENT_DATA"
        return "FAIL"
    # AND logic
    if "FAIL" in outcomes:
        return "FAIL"
    if "INSUFFICIENT_DATA" in outcomes:
        return "INSUFFICIENT_DATA"
    if "PENDING_REVIEW" in outcomes or "UNVERIFIED" in outcomes:
        return "PENDING_REVIEW"
    if "CONDITIONAL" in outcomes:
        return "CONDITIONAL"
    return "PASS"


def evaluate_student_for_drive(
    db: Session,
    student: User,
    drive: PlacementDrive,
    actor: User | None = None,
) -> EligibilityEvaluation:
    """
    Deterministic evaluation of a student against the active rule-set version
    of a configured PlacementDrive. Preserves previous evaluation snapshots.
    """
    rule_set = (
        db.query(PlacementDriveRuleSet)
        .filter(
            PlacementDriveRuleSet.drive_id == drive.id,
            PlacementDriveRuleSet.status == "ACTIVE",
        )
        .order_by(PlacementDriveRuleSet.version_number.desc())
        .first()
    )
    if not rule_set:
        raise ValueError("Placement drive has no ACTIVE eligibility rule set.")

    facts = collect_student_eligibility_facts(db, student)
    now = _utcnow()
    is_closed = drive.drive_status in {"CLOSED", "APPLICATION_CLOSED", "CANCELLED", "ARCHIVED", "COMPLETED"} or (
        drive.application_deadline is not None and now > _as_utc(drive.application_deadline)
    )

    # Mark previous latest evaluation for (drive, student) as historical
    db.query(EligibilityEvaluation).filter(
        EligibilityEvaluation.drive_id == drive.id,
        EligibilityEvaluation.student_id == student.id,
        EligibilityEvaluation.is_latest.is_(True),
    ).update({"is_latest": False})

    rule_evaluations: list[tuple[EligibilityRule, dict[str, Any]]] = []
    passed_c = failed_c = missing_c = unverified_c = cond_c = 0

    group_logic_by_key = {g.group_key: g.logic_operator for g in rule_set.groups}
    grouped_mandatory: dict[str, list[str]] = {}
    ungrouped_mandatory: list[str] = []

    for rule in rule_set.rules:
        ev = _eval_single_rule(rule, facts)
        rule_evaluations.append((rule, ev))
        oc = ev["outcome"]
        if oc == "PASS":
            passed_c += 1
        elif oc == "FAIL":
            failed_c += 1
        elif oc == "INSUFFICIENT_DATA":
            missing_c += 1
        elif oc in {"PENDING_REVIEW", "UNVERIFIED"}:
            unverified_c += 1
        elif oc == "CONDITIONAL":
            cond_c += 1

        if rule.is_mandatory:
            if rule.group_key:
                grouped_mandatory.setdefault(rule.group_key, []).append(oc)
            else:
                ungrouped_mandatory.append(oc)

    # Evaluate grouped rules (supporting AND / OR rule groups) + root group_logic
    combined_outcomes = list(ungrouped_mandatory)
    for gkey, g_outcomes in grouped_mandatory.items():
        g_op = group_logic_by_key.get(gkey, "AND")
        combined_outcomes.append(_aggregate_group_outcome(g_outcomes, g_op))

    if is_closed:
        final_status = "APPLICATION_CLOSED"
        summary = (
            f"Drive '{drive.title}' ({drive.company_name}) is closed or past application deadline."
        )
    else:
        agg = _aggregate_group_outcome(combined_outcomes, rule_set.group_logic or "AND")
        if agg == "PASS":
            final_status = "ELIGIBLE"
            summary = f"All mandatory rules passed for {drive.company_name} — {drive.role_title} (v{rule_set.version_number})."
        elif agg == "FAIL":
            final_status = "NOT_ELIGIBLE"
            summary = f"Not eligible: {failed_c} mandatory rule(s) failed under rule v{rule_set.version_number}."
        elif agg == "INSUFFICIENT_DATA":
            final_status = "INSUFFICIENT_DATA"
            summary = (
                f"Insufficient student data: {missing_c} required field(s) unavailable; "
                "missing data is not treated as automatic failure."
            )
        elif agg == "PENDING_REVIEW":
            final_status = "PENDING_REVIEW"
            summary = f"Pending review: {unverified_c} criterion requires verification or T&P review."
        else:
            final_status = "CONDITIONALLY_ELIGIBLE" if rule_set.allow_conditional else "NOT_ELIGIBLE"
            summary = (
                f"Conditionally eligible ({cond_c} unresolved condition(s) allowed under drive rules)."
                if final_status == "CONDITIONALLY_ELIGIBLE"
                else "Conditional eligibility not permitted by drive rule set."
            )

    evaluation = EligibilityEvaluation(
        institution_id=drive.institution_id,
        drive_id=drive.id,
        rule_set_id=rule_set.id,
        rule_set_version=rule_set.version_number,
        student_id=student.id,
        status=final_status,
        passed_count=passed_c,
        failed_count=failed_c,
        missing_count=missing_c,
        unverified_count=unverified_c,
        conditional_count=cond_c,
        summary_explanation=summary,
        gap_context=facts["gap_context"],
        is_latest=True,
    )
    db.add(evaluation)
    db.flush()

    for rule, ev in rule_evaluations:
        db.add(
            EligibilityRuleResult(
                evaluation_id=evaluation.id,
                rule_id=rule.id,
                rule_code=rule.rule_code,
                category=rule.category,
                criterion_label=rule.criterion_label,
                student_value_display=ev["student_value_display"],
                requirement_display=ev["requirement_display"],
                outcome=ev["outcome"],
                is_mandatory=rule.is_mandatory,
                explanation=ev["explanation"],
            )
        )

    for ev_item in facts["evidence_records"]:
        db.add(
            EligibilityEvidence(
                evaluation_id=evaluation.id,
                source_module=ev_item["source_module"],
                record_id=ev_item["record_id"],
                summary=ev_item["summary"],
                verification_status=ev_item["verification_status"],
            )
        )

    db.add(
        EligibilityAuditLog(
            institution_id=drive.institution_id,
            drive_id=drive.id,
            evaluation_id=evaluation.id,
            actor_user_id=actor.id if actor else student.id,
            actor_role=actor.role if actor else student.role,
            action="ELIGIBILITY_EVALUATED",
            details={
                "student_id": student.id,
                "rule_set_version": rule_set.version_number,
                "status": final_status,
                "passed": passed_c,
                "failed": failed_c,
                "missing": missing_c,
            },
        )
    )
    db.commit()
    db.refresh(evaluation)
    return evaluation


def serialize_evaluation_report(
    db: Session,
    ev: EligibilityEvaluation,
    drive: PlacementDrive | None = None,
    student: User | None = None,
) -> dict[str, Any]:
    """Serialize full explainable report, preserving original rule evaluation alongside any active override."""
    d = drive or db.query(PlacementDrive).filter(PlacementDrive.id == ev.drive_id).first()
    st = student or db.query(User).filter(User.id == ev.student_id).first()

    override = (
        db.query(EligibilityOverride)
        .filter(
            EligibilityOverride.evaluation_id == ev.id,
            EligibilityOverride.is_active.is_(True),
        )
        .order_by(EligibilityOverride.created_at.desc())
        .first()
    )
    effective_status = override.new_status if override else ev.status

    passed_rules = []
    failed_rules = []
    missing_info = []
    unverified_reqs = []
    pending_items = []
    checklist = []

    for rr in ev.rule_results:
        item = {
            "rule_code": rr.rule_code,
            "category": rr.category,
            "criterion": rr.criterion_label,
            "student_value": rr.student_value_display,
            "requirement": rr.requirement_display,
            "result": rr.outcome,
            "is_mandatory": rr.is_mandatory,
            "explanation": rr.explanation,
        }
        checklist.append(item)
        if rr.outcome == "PASS":
            passed_rules.append(item)
        elif rr.outcome == "FAIL":
            failed_rules.append(item)
        elif rr.outcome == "INSUFFICIENT_DATA":
            missing_info.append(item)
        elif rr.outcome in {"PENDING_REVIEW", "UNVERIFIED"}:
            unverified_reqs.append(item)
            pending_items.append(item)
        elif rr.outcome == "CONDITIONAL":
            pending_items.append(item)

    return {
        "evaluation_id": ev.id,
        "student_id": ev.student_id,
        "student_name": st.full_name if st else None,
        "department": st.department if st else None,
        "graduation_year": st.graduation_year if st else None,
        "drive_id": ev.drive_id,
        "drive_title": d.title if d else None,
        "company_name": d.company_name if d else None,
        "role_title": d.role_title if d else None,
        "application_deadline": d.application_deadline.isoformat() if (d and d.application_deadline) else None,
        "drive_status": d.drive_status if d else None,
        "rule_set_version": ev.rule_set_version,
        "evaluated_at": ev.evaluated_at.isoformat() if ev.evaluated_at else None,
        "original_status": ev.status,
        "effective_status": effective_status,
        "has_admin_override": override is not None,
        "override": (
            {
                "id": override.id,
                "previous_status": override.previous_status,
                "new_status": override.new_status,
                "reason": override.reason,
                "evidence_reference": override.evidence_reference,
                "rule_set_version": override.rule_set_version,
                "created_at": override.created_at.isoformat() if override.created_at else None,
            }
            if override
            else None
        ),
        "summary_explanation": ev.summary_explanation,
        "counts": {
            "passed": ev.passed_count,
            "failed": ev.failed_count,
            "missing": ev.missing_count,
            "unverified": ev.unverified_count,
            "conditional": ev.conditional_count,
        },
        "checklist": checklist,
        "passed_rules": passed_rules,
        "failed_rules": failed_rules,
        "missing_information": missing_info,
        "unverified_requirements": unverified_reqs,
        "pending_review_items": pending_items,
        "supporting_evidence": [
            {
                "source_module": ei.source_module,
                "summary": ei.summary,
                "verification_status": ei.verification_status,
            }
            for ei in ev.evidence_items
        ],
        "gap_context": ev.gap_context,
    }
