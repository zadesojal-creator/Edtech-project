from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import (
    ProfileAnomaly,
    ProfileMetric,
    ShowcasePermission,
    StudentPlatformAccount,
    User,
    VerificationReport,
)
from app.models.enums import VerificationStatus


def build_individual_report_payload(
    db: Session,
    account: StudentPlatformAccount,
    scoring_breakdown: list[dict[str, Any]] | None = None,
    mandatory_checks: dict[str, bool] | None = None,
    activity_summary: dict[str, Any] | None = None,
    recommendations: list[str] | None = None,
) -> dict[str, Any]:
    metrics = (
        db.query(ProfileMetric)
        .filter(ProfileMetric.profile_account_id == account.id)
        .order_by(ProfileMetric.collected_at.desc())
        .all()
    )
    # Deduplicate latest per metric_name
    latest_metrics: dict[str, ProfileMetric] = {}
    for m in metrics:
        if m.metric_name not in latest_metrics:
            latest_metrics[m.metric_name] = m

    collected_metrics = []
    missing_metrics = []
    for m in latest_metrics.values():
        entry = {
            "metric_name": m.metric_name,
            "metric_value": m.metric_value,
            "metric_unit": m.metric_unit,
            "normalized_score": m.normalized_score,
            "source_platform": m.source_platform,
            "evidence_source": m.evidence_source,
            "evidence_url": m.evidence_url,
            "confidence": m.confidence,
            "collected_successfully": m.collected_successfully,
            "collected_at": m.collected_at.isoformat() if m.collected_at else None,
        }
        if m.collected_successfully and m.metric_value is not None:
            collected_metrics.append(entry)
        else:
            missing_metrics.append(entry)

    anomalies = (
        db.query(ProfileAnomaly)
        .filter(
            ProfileAnomaly.profile_account_id == account.id,
            ProfileAnomaly.is_resolved.is_(False),
        )
        .all()
    )
    anomaly_list = [
        {
            "id": a.id,
            "anomaly_code": a.anomaly_code,
            "severity": a.severity,
            "description": a.description,
            "evidence_detail": a.evidence_detail,
            "detected_at": a.detected_at.isoformat() if a.detected_at else None,
        }
        for a in anomalies
    ]

    perm = (
        db.query(ShowcasePermission)
        .filter(ShowcasePermission.profile_account_id == account.id)
        .first()
    )

    return {
        "report_type": "INDIVIDUAL",
        "profile_id": account.id,
        "student_id": account.student_id,
        "platform": account.platform,
        "submitted_url": account.submitted_url,
        "normalized_url": account.normalized_url,
        "username": account.username,
        "is_supported": account.is_supported,
        "account_existence": account.verification_status != VerificationStatus.VERIFICATION_FAILED.value
        and "not found" not in (account.status_explanation or "").lower(),
        "ownership": {
            "status": account.ownership_status,
            "method": account.ownership_method,
            "evidence_ref": account.ownership_evidence_ref,
            "verified_at": account.ownership_verified_at.isoformat() if account.ownership_verified_at else None,
        },
        "verification_score": account.verification_score,
        "evidence_coverage": account.evidence_coverage,
        "verification_level": account.verification_level,
        "rule_version": account.rule_version,
        "final_status": account.verification_status,
        "verification_explanation": account.status_explanation,
        "collected_metrics": collected_metrics,
        "missing_metrics": missing_metrics,
        "suspicious_indicators": anomaly_list,
        "scoring_breakdown": scoring_breakdown or [],
        "mandatory_checks": mandatory_checks or {},
        "activity_summary": activity_summary or {},
        "recommendations": recommendations or [],
        "recruiter_showcase": {
            "can_showcase": perm.can_showcase_to_recruiter if perm else False,
            "showcase_as_verified": perm.showcase_as_verified if perm else False,
            "visibility_label": perm.visibility_label if perm else "RESTRICTED",
            "policy_reason": perm.policy_reason if perm else "No showcase permission evaluated yet.",
            "is_admin_override": perm.is_admin_override if perm else False,
        },
        "last_verified_at": account.last_verified_at.isoformat() if account.last_verified_at else None,
        "is_synthetic_demo": account.is_synthetic_demo,
    }


def save_individual_report(
    db: Session,
    account: StudentPlatformAccount,
    scoring_breakdown: list[dict[str, Any]] | None = None,
    mandatory_checks: dict[str, bool] | None = None,
    activity_summary: dict[str, Any] | None = None,
    recommendations: list[str] | None = None,
) -> VerificationReport:
    payload = build_individual_report_payload(
        db,
        account,
        scoring_breakdown=scoring_breakdown,
        mandatory_checks=mandatory_checks,
        activity_summary=activity_summary,
        recommendations=recommendations,
    )
    rep = VerificationReport(
        institution_id=account.institution_id,
        student_id=account.student_id,
        profile_account_id=account.id,
        report_type="INDIVIDUAL",
        rule_version=account.rule_version,
        report_payload=payload,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rep)
    db.flush()
    return rep


def build_consolidated_student_report(db: Session, student: User) -> dict[str, Any]:
    accounts = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == student.id)
        .order_by(StudentPlatformAccount.created_at.asc())
        .all()
    )

    perms = {
        p.profile_account_id: p
        for p in db.query(ShowcasePermission).filter(ShowcasePermission.student_id == student.id).all()
    }

    status_counts = {
        "verified": 0,
        "partially_verified": 0,
        "needs_review": 0,
        "insufficient_evidence": 0,
        "unsupported": 0,
        "unverified": 0,
        "verification_failed": 0,
        "pending_or_processing": 0,
    }

    supported_count = 0
    coverages = []
    profile_summaries = []
    recommendations = []

    for acc in accounts:
        if acc.is_supported:
            supported_count += 1
        if acc.evidence_coverage is not None:
            coverages.append(acc.evidence_coverage)

        st = acc.verification_status
        if st == VerificationStatus.VERIFIED.value:
            status_counts["verified"] += 1
        elif st == VerificationStatus.PARTIALLY_VERIFIED.value:
            status_counts["partially_verified"] += 1
        elif st == VerificationStatus.NEEDS_REVIEW.value:
            status_counts["needs_review"] += 1
        elif st == VerificationStatus.INSUFFICIENT_EVIDENCE.value:
            status_counts["insufficient_evidence"] += 1
            recommendations.append(
                f"{acc.platform.title()} ({acc.normalized_url}): Supply authorized evidence or complete ownership challenge to increase coverage."
            )
        elif st == VerificationStatus.UNSUPPORTED.value:
            status_counts["unsupported"] += 1
        elif st == VerificationStatus.VERIFICATION_FAILED.value:
            status_counts["verification_failed"] += 1
            recommendations.append(
                f"{acc.platform.title()} ({acc.normalized_url}): Re-run verification once upstream platform API recovers."
            )
        elif st in (VerificationStatus.PENDING.value, VerificationStatus.PROCESSING.value):
            status_counts["pending_or_processing"] += 1
        else:
            status_counts["unverified"] += 1

        if acc.ownership_status not in ("VERIFIED", "MANUAL_VERIFIED") and acc.is_supported:
            recommendations.append(
                f"{acc.platform.title()} ({acc.username or acc.normalized_url}): Complete ownership verification to enable verified recruiter showcase."
            )

        perm = perms.get(acc.id)
        profile_summaries.append(
            {
                "profile_id": acc.id,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "is_supported": acc.is_supported,
                "score": acc.verification_score,
                "evidence_coverage": acc.evidence_coverage,
                "verification_level": acc.verification_level,
                "status": acc.verification_status,
                "ownership_status": acc.ownership_status,
                "explanation": acc.status_explanation,
                "visibility": {
                    "can_showcase": perm.can_showcase_to_recruiter if perm else False,
                    "showcase_as_verified": perm.showcase_as_verified if perm else False,
                    "visibility_label": perm.visibility_label if perm else "RESTRICTED",
                },
                "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
            }
        )

    avg_coverage = round(sum(coverages) / len(coverages), 2) if coverages else 0.0

    # Deduplicate recommendations while preserving order
    dedup_recs = list(dict.fromkeys(recommendations))

    payload = {
        "report_type": "CONSOLIDATED",
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "email": student.email,
            "student_roll_no": student.student_roll_no,
            "department": student.department,
            "graduation_year": student.graduation_year,
            "is_synthetic_demo": student.is_synthetic_demo,
        },
        "summary": {
            "total_profiles_submitted": len(accounts),
            "supported_platforms_count": supported_count,
            "verified_profiles": status_counts["verified"],
            "partially_verified_profiles": status_counts["partially_verified"],
            "unverified_profiles": status_counts["unverified"],
            "requiring_review": status_counts["needs_review"],
            "insufficient_evidence_profiles": status_counts["insufficient_evidence"],
            "unsupported_profiles": status_counts["unsupported"],
            "failed_profiles": status_counts["verification_failed"],
            "average_evidence_coverage": avg_coverage,
            "note": "Platform scores are evaluated and reported independently; no single cross-platform average hides individual results.",
        },
        "profiles": profile_summaries,
        "recommendations": dedup_recs,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    return payload


def save_consolidated_report(db: Session, student: User) -> VerificationReport:
    payload = build_consolidated_student_report(db, student)
    rep = VerificationReport(
        institution_id=student.institution_id,
        student_id=student.id,
        profile_account_id=None,
        report_type="CONSOLIDATED",
        rule_version=1,
        report_payload=payload,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rep)
    db.flush()
    return rep
