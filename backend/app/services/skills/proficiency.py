from dataclasses import dataclass
from typing import Any

from app.models.enums import ProficiencyLevel, SkillEvidenceStatus


@dataclass(frozen=True)
class CategoryProficiencyRule:
    min_practical_for_intermediate: int = 1
    min_sources_for_advanced: int = 2
    requires_verification_for_expert: bool = True


CATEGORY_PROFICIENCY_RULES: dict[str, CategoryProficiencyRule] = {
    "dsa": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "programming-languages": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "backend-development": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "frontend-development": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "database-management": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "machine-learning": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=True),
    "soft-skills": CategoryProficiencyRule(min_practical_for_intermediate=1, min_sources_for_advanced=2, requires_verification_for_expert=False),
}


@dataclass
class ProficiencyEstimation:
    proficiency_level: str
    evidence_confidence: float  # 0..1: reliability of collected evidence (NOT skill mastery)
    evidence_status: str
    explanation: str


def estimate_skill_proficiency(
    category_slug: str,
    evidence_records: list[dict[str, Any]],
) -> ProficiencyEstimation:
    """
    Estimate proficiency separately from evidence confidence and profile completeness.
    Never infers expertise solely from resume keywords, repo counts, or account age.
    Returns INSUFFICIENT_EVIDENCE when evidence lacks practical verification depth.
    """
    active = [e for e in evidence_records if not e.get("is_revoked")]
    if not active:
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.INSUFFICIENT_EVIDENCE.value,
            evidence_confidence=0.0,
            evidence_status=SkillEvidenceStatus.UNVERIFIED.value,
            explanation="No active evidence records found for this skill.",
        )

    sources = {e["evidence_source"] for e in active}
    reliabilities = [e.get("source_reliability", "MEDIUM") for e in active]
    confidences = [float(e.get("extraction_confidence", 0.5)) for e in active]
    ver_statuses = {e.get("verification_status", "UNVERIFIED") for e in active}

    # Evidence confidence reflects reliability & corroboration across sources
    base_conf = sum(confidences) / len(confidences)
    corroboration_bonus = min(0.18, max(0, len(sources) - 1) * 0.08)
    evidence_confidence = round(min(0.99, base_conf + corroboration_bonus), 2)

    # Practical / verified signal counting
    has_verified = SkillEvidenceStatus.VERIFIED.value in ver_statuses
    has_system = SkillEvidenceStatus.SYSTEM_DETECTED.value in ver_statuses
    practical_items = [
        e for e in active
        if e["evidence_source"] in ("github", "project", "assessment", "external_profile")
    ]
    deep_practical = [
        e for e in practical_items
        if (e.get("raw_metadata") or {}).get("has_tests")
        or (e.get("raw_metadata") or {}).get("has_documentation")
        or (e.get("raw_metadata") or {}).get("has_live_deployment")
        or (e.get("raw_metadata") or {}).get("verified_contest_or_assessment")
        or e.get("verification_status") == SkillEvidenceStatus.VERIFIED.value
    ]
    only_student_claims = sources.issubset({"resume", "student_input", "certification"})

    # Determine overall skill evidence_status
    if has_verified and len(practical_items) >= 1:
        evidence_status = SkillEvidenceStatus.VERIFIED.value
    elif has_verified or (has_system and len(sources) >= 2):
        evidence_status = SkillEvidenceStatus.PARTIALLY_SUPPORTED.value
    elif has_system:
        evidence_status = SkillEvidenceStatus.SYSTEM_DETECTED.value
    elif SkillEvidenceStatus.NEEDS_REVIEW.value in ver_statuses:
        evidence_status = SkillEvidenceStatus.NEEDS_REVIEW.value
    elif only_student_claims:
        evidence_status = SkillEvidenceStatus.STUDENT_PROVIDED.value
    else:
        evidence_status = SkillEvidenceStatus.UNVERIFIED.value

    rule = CATEGORY_PROFICIENCY_RULES.get(category_slug, CategoryProficiencyRule())

    # Proficiency logic: resume keywords or self-entered lists alone CANNOT infer proficiency
    if only_student_claims and not (
        "certification" in sources and len(active) >= 2
    ):
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.INSUFFICIENT_EVIDENCE.value,
            evidence_confidence=evidence_confidence,
            evidence_status=evidence_status,
            explanation=(
                "Skill appears only in student-provided text (resume/profile). "
                "Add a linked project, GitHub repository, or assessment result to estimate proficiency."
            ),
        )

    if only_student_claims and "certification" in sources:
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.BEGINNER.value,
            evidence_confidence=evidence_confidence,
            evidence_status=evidence_status,
            explanation=(
                "Supported by certification and student claim; practical project or repository implementation is needed for higher proficiency."
            ),
        )

    # Check verified assessment / high-tier multi-source evidence -> EXPERT
    has_assessment_high = any(
        e["evidence_source"] == "assessment" and float((e.get("raw_metadata") or {}).get("score", 0)) >= 85
        for e in active
    )
    has_high_external = any(
        (e.get("raw_metadata") or {}).get("expert_signal") is True for e in active
    )

    if (
        len(sources) >= 3
        and len(deep_practical) >= 2
        and (has_verified or not rule.requires_verification_for_expert)
        and (has_assessment_high or has_high_external or len(practical_items) >= 3)
    ):
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.EXPERT.value,
            evidence_confidence=evidence_confidence,
            evidence_status=evidence_status,
            explanation=(
                f"Corroborated across {len(sources)} sources ({', '.join(sorted(sources))}) with verified practical/tested work and strong assessment/platform depth."
            ),
        )

    if len(sources) >= rule.min_sources_for_advanced and len(deep_practical) >= 1 and len(practical_items) >= 2:
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.ADVANCED.value,
            evidence_confidence=evidence_confidence,
            evidence_status=evidence_status,
            explanation=(
                f"Demonstrated in {len(practical_items)} practical implementations across {len(sources)} independent sources with documentation/testing/verified activity."
            ),
        )

    if len(practical_items) >= rule.min_practical_for_intermediate:
        return ProficiencyEstimation(
            proficiency_level=ProficiencyLevel.INTERMEDIATE.value,
            evidence_confidence=evidence_confidence,
            evidence_status=evidence_status,
            explanation=(
                f"Backed by {len(practical_items)} practical repository/project/platform evidence record(s) from {', '.join(sorted(sources))}."
            ),
        )

    return ProficiencyEstimation(
        proficiency_level=ProficiencyLevel.BEGINNER.value,
        evidence_confidence=evidence_confidence,
        evidence_status=evidence_status,
        explanation="Initial supporting evidence detected; additional documented or verified work will refine proficiency.",
    )
