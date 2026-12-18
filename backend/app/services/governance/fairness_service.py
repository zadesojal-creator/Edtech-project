from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.analytics_models import StudentPlacementPrediction
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import PlacementOffer, StudentApplication
from app.models.eligibility_models import EligibilityEvaluation
from app.models.entities import User
from app.models.enums import UserRole
from app.models.governance_models import (
    GovernanceFairnessAlert,
    GovernanceFairnessRun,
    GovernancePolicyVersion,
    GovernanceReviewCase,
)
from app.services.governance.audit_service import record_governance_event

LAWFUL_OPERATIONAL_GROUPINGS = {"department", "graduation_year"}
RESTRICTED_DEMOGRAPHIC_ATTRIBUTES = {
    "gender",
    "caste",
    "religion",
    "disability",
    "health_status",
    "political_affiliation",
    "ethnicity",
}


def get_or_create_active_policy(db: Session, institution_id: str) -> GovernancePolicyVersion:
    pol = (
        db.query(GovernancePolicyVersion)
        .filter(
            GovernancePolicyVersion.institution_id == institution_id,
            GovernancePolicyVersion.is_active.is_(True),
        )
        .order_by(GovernancePolicyVersion.version_number.desc())
        .first()
    )
    if pol is None:
        pol = GovernancePolicyVersion(
            institution_id=institution_id,
            version_number=1,
            fairness_min_sample_size=5,
            four_fifths_threshold=0.80,
            audit_retention_days=1825,
            recruiter_explanation_redaction=True,
            sensitive_demographic_collection_enabled=False,
            notes="Default institutional governance & fairness policy (no sensitive demographics inferred).",
            is_active=True,
        )
        db.add(pol)
        db.commit()
        db.refresh(pol)
    return pol


def _wilson_ci(successes: int, total: int, z: float = 1.96) -> Optional[list[float]]:
    if total <= 0:
        return None
    p = successes / total
    denom = 1.0 + (z ** 2) / total
    center = (p + (z ** 2) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z ** 2) / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def run_fairness_analysis(
    db: Session,
    *,
    institution_id: str,
    actor_user: User,
    outcome_metric: str = "PLACEMENT_ELIGIBILITY",
    grouping_attribute: str = "department",
    reference_group: Optional[str] = None,
    min_sample_size: Optional[int] = None,
    disparity_threshold: Optional[float] = None,
    include_synthetic_demo: bool = False,
) -> dict[str, Any]:
    """Screen authorized institutional cohorts for outcome disparities via the 4/5ths benchmark."""
    policy = get_or_create_active_policy(db, institution_id)
    eff_min_n = min_sample_size if min_sample_size is not None else policy.fairness_min_sample_size
    eff_thresh = disparity_threshold if disparity_threshold is not None else policy.four_fifths_threshold
    grp_attr = grouping_attribute.strip().lower()

    # Strict privacy protection: never infer sensitive demographics from names/emails/profiles
    if grp_attr in RESTRICTED_DEMOGRAPHIC_ATTRIBUTES or grp_attr not in LAWFUL_OPERATIONAL_GROUPINGS:
        msg = (
            f"NOT_MEASURABLE: Grouping attribute '{grouping_attribute}' is not collected as lawful authorized "
            "demographic data and will NEVER be inferred from student names, emails, or behavior."
        )
        run = GovernanceFairnessRun(
            institution_id=institution_id,
            outcome_metric=outcome_metric,
            grouping_attribute=grp_attr,
            reference_group=reference_group,
            status="NOT_MEASURABLE",
            overall_sample_size=0,
            missing_group_count=0,
            min_sample_size=eff_min_n,
            disparity_threshold=eff_thresh,
            config_version=policy.version_number,
            include_synthetic_demo=include_synthetic_demo,
            group_metrics_json=[],
            limitations=msg,
            created_by_user_id=actor_user.id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        record_governance_event(
            db,
            institution_id=institution_id,
            actor_user_id=actor_user.id,
            actor_role=actor_user.role,
            action="RAN_FAIRNESS_ANALYSIS_NOT_MEASURABLE",
            entity_type="governance_fairness_run",
            entity_id=run.id,
            source_module="FAIRNESS_MONITORING",
            after_state={"outcome_metric": outcome_metric, "grouping_attribute": grp_attr, "status": "NOT_MEASURABLE"},
            policy_or_model_version=f"policy-v{policy.version_number}",
        )
        return serialize_fairness_run(run)

    stu_q = db.query(User).filter(
        User.institution_id == institution_id,
        User.role == UserRole.STUDENT.value,
        User.is_active.is_(True),
    )
    if not include_synthetic_demo:
        stu_q = stu_q.filter(User.is_synthetic_demo.is_(False))
    students = stu_q.all()
    stu_map = {s.id: s for s in students}
    student_ids = list(stu_map.keys())

    # Map each evaluated student record -> binary outcome (True / False)
    records: list[tuple[str, bool]] = []
    if student_ids:
        if outcome_metric == "PLACEMENT_ELIGIBILITY":
            evals = (
                db.query(EligibilityEvaluation)
                .filter(
                    EligibilityEvaluation.institution_id == institution_id,
                    EligibilityEvaluation.student_id.in_(student_ids),
                    EligibilityEvaluation.is_latest.is_(True),
                    EligibilityEvaluation.status.in_(["ELIGIBLE", "CONDITIONALLY_ELIGIBLE", "NOT_ELIGIBLE"]),
                )
                .all()
            )
            by_stu: dict[str, bool] = {}
            for ev in evals:
                if ev.status in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
                    by_stu[ev.student_id] = True
                else:
                    by_stu.setdefault(ev.student_id, False)
            records = list(by_stu.items())

        elif outcome_metric == "ASSESSMENT_PASS":
            atts = (
                db.query(AssessmentAttempt)
                .filter(
                    AssessmentAttempt.institution_id == institution_id,
                    AssessmentAttempt.student_id.in_(student_ids),
                    AssessmentAttempt.status == "SUBMITTED",
                    AssessmentAttempt.percentage.isnot(None),
                )
                .all()
            )
            by_stu_scores: dict[str, list[float]] = {}
            for a in atts:
                by_stu_scores.setdefault(a.student_id, []).append(float(a.percentage))
            records = [
                (sid, (sum(vals) / len(vals)) >= 50.0) for sid, vals in by_stu_scores.items()
            ]

        elif outcome_metric == "CANDIDATE_SHORTLISTING":
            apps = (
                db.query(StudentApplication)
                .filter(
                    StudentApplication.institution_id == institution_id,
                    StudentApplication.student_id.in_(student_ids),
                    StudentApplication.status != "WITHDRAWN",
                )
                .all()
            )
            pos_statuses = {
                "SHORTLISTED",
                "ASSESSMENT_PENDING",
                "INTERVIEW_SCHEDULED",
                "INTERVIEW_COMPLETED",
                "SELECTED",
                "OFFER_RELEASED",
                "OFFER_ACCEPTED",
            }
            by_stu = {}
            for ap in apps:
                by_stu[ap.student_id] = by_stu.get(ap.student_id, False) or (ap.status in pos_statuses)
            records = list(by_stu.items())

        elif outcome_metric == "OFFER_RATE":
            apps = (
                db.query(StudentApplication)
                .filter(
                    StudentApplication.institution_id == institution_id,
                    StudentApplication.student_id.in_(student_ids),
                    StudentApplication.status != "WITHDRAWN",
                )
                .all()
            )
            offers = (
                db.query(PlacementOffer)
                .filter(
                    PlacementOffer.institution_id == institution_id,
                    PlacementOffer.student_id.in_(student_ids),
                    PlacementOffer.offer_status.in_(["RELEASED", "ACCEPTED"]),
                )
                .all()
            )
            offer_stus = {o.student_id for o in offers}
            participants = {a.student_id for a in apps} | offer_stus
            records = [(sid, sid in offer_stus) for sid in participants]

        elif outcome_metric == "PREDICTIVE_READINESS":
            preds = (
                db.query(StudentPlacementPrediction)
                .filter(
                    StudentPlacementPrediction.institution_id == institution_id,
                    StudentPlacementPrediction.student_id.in_(student_ids),
                    StudentPlacementPrediction.is_latest.is_(True),
                    StudentPlacementPrediction.readiness_label != "INSUFFICIENT_DATA",
                )
                .all()
            )
            records = [
                (p.student_id, p.readiness_label == "HIGHER_ESTIMATED_READINESS")
                for p in preds
            ]

    missing_group_count = 0
    grouped: dict[str, list[bool]] = {}
    for sid, is_pos in records:
        stu = stu_map.get(sid)
        if not stu:
            continue
        raw_val = stu.department if grp_attr == "department" else stu.graduation_year
        if raw_val is None or str(raw_val).strip() == "":
            missing_group_count += 1
            continue
        grouped.setdefault(str(raw_val).strip(), []).append(is_pos)

    group_rows: list[dict[str, Any]] = []
    for gname, outcomes in sorted(grouped.items()):
        denom = len(outcomes)
        num = sum(1 for o in outcomes if o)
        rate = round(num / denom, 4) if denom > 0 else 0.0
        group_rows.append(
            {
                "group": gname,
                "numerator": num,
                "denominator": denom,
                "selection_rate": rate,
                "selection_rate_pct": round(rate * 100.0, 2),
                "ci_95": _wilson_ci(num, denom),
                "meets_min_sample": denom >= eff_min_n,
                "selection_rate_ratio": None,
                "flagged": False,
            }
        )

    qualifying = [g for g in group_rows if g["meets_min_sample"]]
    resolved_ref = None
    if qualifying:
        if reference_group and any(g["group"] == reference_group for g in qualifying):
            resolved_ref = reference_group
        else:
            # Default reference group: highest rate among largest/qualifying groups
            best = max(qualifying, key=lambda g: (g["selection_rate"], g["denominator"]))
            resolved_ref = best["group"]

        ref_row = next(g for g in qualifying if g["group"] == resolved_ref)
        ref_rate = ref_row["selection_rate"]
        for g in group_rows:
            if not g["meets_min_sample"]:
                continue
            if ref_rate > 0:
                ratio = round(g["selection_rate"] / ref_rate, 4)
                g["selection_rate_ratio"] = ratio
                g["flagged"] = ratio < eff_thresh
            else:
                # Reference rate is 0% -> zero across qualifying groups, cannot compute ratio
                g["selection_rate_ratio"] = None
                g["flagged"] = False

    flagged_rows = [g for g in group_rows if g["flagged"]]
    if len(qualifying) < 2:
        status = "INSUFFICIENT_SAMPLE"
        limitations = (
            f"INSUFFICIENT_SAMPLE: Only {len(qualifying)} cohort group(s) met the minimum sample size "
            f"threshold ({eff_min_n} records) across {len(records)} evaluated students. At least 2 qualifying groups are required."
        )
    elif flagged_rows:
        status = "POTENTIAL_DISPARITY"
        limitations = (
            f"{len(flagged_rows)} group(s) fell below the {eff_thresh:.2f} four-fifths screening threshold relative to '{resolved_ref}'. "
            "Screening ratio is not legal proof of discrimination and never auto-modifies individual decisions; human review required."
        )
    else:
        status = "NO_FLAG_DETECTED"
        limitations = (
            f"All {len(qualifying)} qualifying groups are >= {eff_thresh:.2f} relative to '{resolved_ref}'. "
            "Screening indicator does not constitute blanket legal proof of fairness."
        )

    run = GovernanceFairnessRun(
        institution_id=institution_id,
        outcome_metric=outcome_metric,
        grouping_attribute=grp_attr,
        reference_group=resolved_ref,
        status=status,
        overall_sample_size=len(records),
        missing_group_count=missing_group_count,
        min_sample_size=eff_min_n,
        disparity_threshold=eff_thresh,
        config_version=policy.version_number,
        include_synthetic_demo=include_synthetic_demo,
        group_metrics_json=group_rows,
        limitations=limitations,
        created_by_user_id=actor_user.id,
    )
    db.add(run)
    db.flush()

    created_alerts = []
    for fg in flagged_rows:
        alert = GovernanceFairnessAlert(
            institution_id=institution_id,
            run_id=run.id,
            outcome_metric=outcome_metric,
            flagged_group=fg["group"],
            reference_group=resolved_ref or "Unknown",
            selection_rate_ratio=fg["selection_rate_ratio"],
            status="OPEN",
        )
        db.add(alert)
        db.flush()
        created_alerts.append(alert)
        db.add(
            GovernanceReviewCase(
                institution_id=institution_id,
                trigger_type="FAIRNESS_DISPARITY",
                priority="HIGH",
                status="OPEN",
                entity_type="governance_fairness_alert",
                entity_id=alert.id,
                submitted_by_user_id=actor_user.id,
                title=f"Fairness Screening Alert: {outcome_metric} ({fg['group']} vs {resolved_ref})",
                description=(
                    f"Group '{fg['group']}' ({fg['numerator']}/{fg['denominator']} = {fg['selection_rate_pct']}%) "
                    f"had ratio {fg['selection_rate_ratio']} (< {eff_thresh}) vs '{resolved_ref}'. "
                    "Requires human inspection without altering student outcomes."
                ),
                evidence_references=[fg],
            )
        )

    db.commit()
    db.refresh(run)
    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_user.id,
        actor_role=actor_user.role,
        action="RAN_FAIRNESS_MONITORING",
        entity_type="governance_fairness_run",
        entity_id=run.id,
        source_module="FAIRNESS_MONITORING",
        after_state={
            "outcome_metric": outcome_metric,
            "grouping_attribute": grp_attr,
            "status": status,
            "alerts_created": len(created_alerts),
        },
        policy_or_model_version=f"policy-v{policy.version_number}",
    )
    return serialize_fairness_run(run)


def serialize_fairness_run(run: GovernanceFairnessRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "outcome_metric": run.outcome_metric,
        "grouping_attribute": run.grouping_attribute,
        "reference_group": run.reference_group,
        "status": run.status,
        "overall_sample_size": run.overall_sample_size,
        "missing_group_count": run.missing_group_count,
        "min_sample_size": run.min_sample_size,
        "disparity_threshold": run.disparity_threshold,
        "config_version": run.config_version,
        "include_synthetic_demo": run.include_synthetic_demo,
        "group_metrics": run.group_metrics_json,
        "limitations": run.limitations,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def serialize_fairness_alert(a: GovernanceFairnessAlert) -> dict[str, Any]:
    return {
        "id": a.id,
        "run_id": a.run_id,
        "outcome_metric": a.outcome_metric,
        "flagged_group": a.flagged_group,
        "reference_group": a.reference_group,
        "selection_rate_ratio": a.selection_rate_ratio,
        "status": a.status,
        "reviewed_by_user_id": a.reviewed_by_user_id,
        "review_note": a.review_note,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
    }


def review_fairness_alert(
    db: Session,
    *,
    institution_id: str,
    alert_id: str,
    actor_user: User,
    status: str,
    review_note: Optional[str] = None,
) -> dict[str, Any]:
    alert = (
        db.query(GovernanceFairnessAlert)
        .filter(
            GovernanceFairnessAlert.id == alert_id,
            GovernanceFairnessAlert.institution_id == institution_id,
        )
        .first()
    )
    if alert is None:
        raise HTTPException(status_code=404, detail="Fairness alert not found.")
    prev = alert.status
    alert.status = status
    alert.reviewed_by_user_id = actor_user.id
    alert.review_note = review_note
    alert.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(alert)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_user.id,
        actor_role=actor_user.role,
        action="REVIEWED_FAIRNESS_ALERT",
        entity_type="governance_fairness_alert",
        entity_id=alert.id,
        source_module="FAIRNESS_MONITORING",
        before_state={"status": prev},
        after_state={"status": status},
        reason=review_note,
    )
    return serialize_fairness_alert(alert)
