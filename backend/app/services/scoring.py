from dataclasses import dataclass
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import VerificationRule, VerificationThreshold
from app.models.enums import VerificationStatus
from app.services.adapters.base import AdapterVerificationOutput, CollectedMetric


DEFAULT_PLATFORM_WEIGHTS: dict[str, dict[str, float]] = {
    "github": {
        "ownership_verification": 15.0,
        "repository_quality": 20.0,
        "contribution_consistency": 15.0,
        "code_originality_indicators": 20.0,
        "documentation_and_testing": 10.0,
        "activity_consistency": 10.0,
        "security_indicators": 10.0,
    },
    "codeforces": {
        "ownership_verification": 15.0,
        "contest_participation": 20.0,
        "rating_progression": 20.0,
        "submission_consistency": 15.0,
        "difficulty_distribution": 15.0,
        "recent_activity": 15.0,
    },
    "leetcode": {
        "ownership_verification": 20.0,
        "problems_solved": 30.0,
        "difficulty_balance": 25.0,
        "contest_performance": 15.0,
        "recent_activity": 10.0,
    },
    "kaggle": {
        "ownership_verification": 15.0,
        "public_notebooks": 25.0,
        "public_datasets": 20.0,
        "competition_participation": 25.0,
        "medals_and_achievements": 15.0,
    },
    "codechef": {
        "ownership_verification": 20.0,
        "contest_rating": 30.0,
        "contest_history": 25.0,
        "problem_solving_activity": 25.0,
    },
    "hackerrank": {
        "ownership_verification": 20.0,
        "skill_badges": 25.0,
        "verified_certificates": 30.0,
        "problem_solving_activity": 25.0,
    },
    "linkedin": {
        "ownership_verification": 20.0,
        "profile_completeness": 30.0,
        "education_consistency": 25.0,
        "verifiable_credentials": 25.0,
    },
    "generic": {
        "ownership_verification": 30.0,
        "website_reachability": 30.0,
        "platform_structured_metrics": 40.0,
    },
}

DEFAULT_THRESHOLDS: dict[str, dict[str, Any]] = {
    "github": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 55.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "codeforces": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 55.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "leetcode": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 50.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "kaggle": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 50.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "codechef": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 50.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "hackerrank": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 50.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "linkedin": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 50.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
    "generic": {"verified_min_score": 80.0, "partially_verified_min_score": 60.0, "min_evidence_coverage": 70.0, "require_ownership_for_verified": True, "allow_partial_showcase": False},
}


@dataclass
class ScoringOutcome:
    score: float | None
    evidence_coverage: float
    available_metrics_count: int
    unavailable_metrics_count: int
    verification_level: int
    verification_status: str
    rule_version: int
    explanation: str
    mandatory_checks: dict[str, bool]
    breakdown: list[dict[str, Any]]
    missing_metrics: list[str]


def ensure_default_rules_and_thresholds(db: Session, institution_id: str) -> None:
    """Seed v1 rules and thresholds for an institution if missing."""
    existing_rules = {
        r.platform
        for r in db.query(VerificationRule).filter(
            VerificationRule.institution_id == institution_id,
            VerificationRule.is_active.is_(True),
        )
    }
    for platform, weights in DEFAULT_PLATFORM_WEIGHTS.items():
        if platform not in existing_rules:
            db.add(
                VerificationRule(
                    institution_id=institution_id,
                    platform=platform,
                    version=1,
                    weights=weights,
                    is_active=True,
                )
            )

    existing_thresh = {
        t.platform
        for t in db.query(VerificationThreshold).filter(
            VerificationThreshold.institution_id == institution_id,
            VerificationThreshold.is_active.is_(True),
        )
    }
    for platform, cfg in DEFAULT_THRESHOLDS.items():
        if platform not in existing_thresh:
            db.add(
                VerificationThreshold(
                    institution_id=institution_id,
                    platform=platform,
                    version=1,
                    **cfg,
                    is_active=True,
                )
            )
    db.flush()


def get_active_rule_and_threshold(
    db: Session,
    institution_id: str,
    platform: str,
) -> tuple[VerificationRule, VerificationThreshold]:
    ensure_default_rules_and_thresholds(db, institution_id)
    rule = (
        db.query(VerificationRule)
        .filter(
            VerificationRule.institution_id == institution_id,
            VerificationRule.platform == platform,
            VerificationRule.is_active.is_(True),
        )
        .order_by(VerificationRule.version.desc())
        .first()
    )
    thresh = (
        db.query(VerificationThreshold)
        .filter(
            VerificationThreshold.institution_id == institution_id,
            VerificationThreshold.platform == platform,
            VerificationThreshold.is_active.is_(True),
        )
        .order_by(VerificationThreshold.version.desc())
        .first()
    )
    if not rule:
        rule = VerificationRule(
            institution_id=institution_id,
            platform=platform,
            version=1,
            weights=DEFAULT_PLATFORM_WEIGHTS.get(platform, DEFAULT_PLATFORM_WEIGHTS["generic"]),
            is_active=True,
        )
    if not thresh:
        cfg = DEFAULT_THRESHOLDS.get(platform, DEFAULT_THRESHOLDS["generic"])
        thresh = VerificationThreshold(
            institution_id=institution_id,
            platform=platform,
            version=1,
            **cfg,
            is_active=True,
        )
    return rule, thresh


def evaluate_profile_score(
    output: AdapterVerificationOutput,
    rule: VerificationRule,
    threshold: VerificationThreshold,
    is_supported: bool,
) -> ScoringOutcome:
    """
    Calculate an explainable score out of 100 from collected metrics.
    Unavailable metrics (metric_value=None) are NEVER treated as 0; they reduce
    evidence coverage and are excluded from the weighted denominator.
    """
    weights: dict[str, float] = rule.weights or {}
    metric_map: dict[str, CollectedMetric] = {m.metric_name: m for m in output.metrics}

    total_weight = sum(float(w) for w in weights.values()) or 100.0
    collected_weight = 0.0
    weighted_sum = 0.0
    available_count = 0
    unavailable_count = 0
    breakdown: list[dict[str, Any]] = []
    missing_metrics: list[str] = []

    for metric_name, weight in weights.items():
        w = float(weight)
        m = metric_map.get(metric_name)
        if m and m.collected_successfully and m.normalized_score is not None:
            available_count += 1
            collected_weight += w
            contribution = (m.normalized_score * w) / total_weight
            weighted_sum += m.normalized_score * w
            breakdown.append(
                {
                    "metric_name": metric_name,
                    "weight": w,
                    "raw_value": m.metric_value,
                    "unit": m.metric_unit,
                    "normalized_score": round(m.normalized_score, 2),
                    "weighted_contribution_of_100": round(contribution, 2),
                    "collected": True,
                    "evidence_source": m.evidence_source,
                }
            )
        else:
            unavailable_count += 1
            missing_metrics.append(metric_name)
            breakdown.append(
                {
                    "metric_name": metric_name,
                    "weight": w,
                    "raw_value": None,
                    "unit": m.metric_unit if m else None,
                    "normalized_score": None,
                    "weighted_contribution_of_100": None,
                    "collected": False,
                    "evidence_source": m.evidence_source if m else "unavailable",
                }
            )

    coverage = round((collected_weight / total_weight) * 100.0, 2) if total_weight > 0 else 0.0
    score = round(weighted_sum / collected_weight, 2) if collected_weight > 0 else None

    # Mandatory conditions for Level 3 VERIFIED
    cond_exists = output.account_exists is True
    cond_supported = is_supported and output.platform != "generic"
    cond_ownership = (not threshold.require_ownership_for_verified) or output.ownership.verified
    cond_coverage = coverage >= threshold.min_evidence_coverage
    cond_score = score is not None and score >= threshold.verified_min_score
    cond_no_critical_anomalies = len(output.anomalies) == 0

    mandatory_checks = {
        "account_exists": cond_exists,
        "supported_platform": cond_supported,
        "ownership_verified": cond_ownership,
        "min_evidence_coverage_met": cond_coverage,
        "score_threshold_met": cond_score,
        "no_unresolved_anomalies": cond_no_critical_anomalies,
    }

    # Determine status and verification level (never assign VERIFIED unless ALL mandatory conditions hold)
    if output.api_failed and available_count <= 1 and output.account_exists is None:
        status = VerificationStatus.VERIFICATION_FAILED.value
        level = 1
        explanation = (
            f"Verification could not complete due to upstream API or network issue: {output.api_error}. "
            "Your other profiles are unaffected; retry later or submit authorized evidence."
        )
    elif output.account_exists is False:
        status = VerificationStatus.UNVERIFIED.value
        level = 1
        explanation = (
            f"External account was not found ({output.api_error or 'HTTP 404'}). "
            "Check the URL spelling and ensure the profile is public."
        )
    elif not is_supported or output.platform == "generic":
        if not cond_exists:
            status = VerificationStatus.INSUFFICIENT_EVIDENCE.value
        else:
            status = VerificationStatus.UNSUPPORTED.value
        level = 1
        explanation = (
            "This domain is not an integrated verification platform. It is marked UNSUPPORTED and cannot be showcased as verified without manual T&P approval."
        )
    elif output.anomalies:
        status = VerificationStatus.NEEDS_REVIEW.value
        level = 2 if (score is not None and score >= threshold.partially_verified_min_score) else 1
        codes = ", ".join(a.anomaly_code for a in output.anomalies)
        explanation = (
            f"Score computed ({score}/100 across {coverage}% evidence coverage), "
            f"but profile requires T&P review due to indicator(s): {codes}."
        )
    elif not cond_coverage or score is None:
        status = VerificationStatus.INSUFFICIENT_EVIDENCE.value
        level = 1
        explanation = (
            f"Collected evidence covers {coverage}% of configured weights (minimum required: {threshold.min_evidence_coverage}%). "
            "Missing metrics were recorded as null (not zero). Provide authorized evidence or verify ownership."
        )
    elif all(mandatory_checks.values()):
        status = VerificationStatus.VERIFIED.value
        level = 3
        explanation = (
            f"All mandatory conditions satisfied: account exists, ownership verified ({output.ownership.method}), "
            f"evidence coverage {coverage}% (>= {threshold.min_evidence_coverage}%), score {score}/100 (>= {threshold.verified_min_score})."
        )
    elif score >= threshold.verified_min_score and not cond_ownership:
        status = VerificationStatus.PARTIALLY_VERIFIED.value
        level = 2
        explanation = (
            f"Evidence score is {score}/100 (coverage {coverage}%), but account ownership is '{output.ownership.ownership_status}'. "
            "Complete ownership verification to upgrade from PARTIALLY_VERIFIED to VERIFIED."
        )
    elif score >= threshold.partially_verified_min_score:
        status = VerificationStatus.PARTIALLY_VERIFIED.value
        level = 2
        explanation = (
            f"Profile achieved {score}/100 across {coverage}% available evidence, meeting Level 2 PARTIALLY_VERIFIED "
            f"(>= {threshold.partially_verified_min_score}, below VERIFIED threshold {threshold.verified_min_score})."
        )
    else:
        status = VerificationStatus.UNVERIFIED.value
        level = 1
        explanation = (
            f"Profile scored {score}/100 (coverage {coverage}%), below the PARTIALLY_VERIFIED threshold ({threshold.partially_verified_min_score})."
        )

    return ScoringOutcome(
        score=score,
        evidence_coverage=coverage,
        available_metrics_count=available_count,
        unavailable_metrics_count=unavailable_count,
        verification_level=level,
        verification_status=status,
        rule_version=max(rule.version, threshold.version),
        explanation=explanation,
        mandatory_checks=mandatory_checks,
        breakdown=breakdown,
        missing_metrics=missing_metrics,
    )
