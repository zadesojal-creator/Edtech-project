from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import (
    ProfileMetric,
    ShowcasePermission,
    StudentPlatformAccount,
    User,
)
from app.services.eligibility.evaluator import serialize_evaluation_report

router = APIRouter(prefix="/api/recruiter", tags=["recruiter"])


@router.get("/students")
def list_recruiter_eligible_students(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    """
    List students within the recruiter's institution along with counts of
    ONLY backend-permitted showcase profiles. Restricted profiles are never exposed.
    """
    students = (
        db.query(User)
        .filter(
            User.institution_id == current_user.institution_id,
            User.role == "student",
            User.is_active.is_(True),
        )
        .order_by(User.full_name.asc())
        .all()
    )

    permitted_rows = (
        db.query(ShowcasePermission, StudentPlatformAccount)
        .join(StudentPlatformAccount, StudentPlatformAccount.id == ShowcasePermission.profile_account_id)
        .filter(
            ShowcasePermission.institution_id == current_user.institution_id,
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .all()
    )

    by_student: dict[str, list[dict]] = {}
    for perm, acc in permitted_rows:
        by_student.setdefault(perm.student_id, []).append(
            {
                "profile_id": acc.id,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "verification_status": acc.verification_status,
                "verification_score": acc.verification_score,
                "showcase_as_verified": perm.showcase_as_verified,
                "visibility_label": perm.visibility_label,
            }
        )

    result = []
    for s in students:
        showcased = by_student.get(s.id, [])
        result.append(
            {
                "student_id": s.id,
                "full_name": s.full_name,
                "department": s.department,
                "graduation_year": s.graduation_year,
                "student_roll_no": s.student_roll_no,
                "is_synthetic_demo": s.is_synthetic_demo,
                "showcased_profiles_count": len(showcased),
                "verified_platforms": [p["platform"] for p in showcased if p["showcase_as_verified"]],
            }
        )
    return {"students": result}


@router.get("/students/{student_id}/profiles")
def get_student_showcased_profiles(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    """
    Strictly enforce backend showcase policy:
    - Tenant isolation on student.institution_id
    - Only return profiles where ShowcasePermission.can_showcase_to_recruiter == True
    """
    student = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(current_user.institution_id, student.institution_id)

    rows = (
        db.query(StudentPlatformAccount, ShowcasePermission)
        .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(
            StudentPlatformAccount.student_id == student.id,
            StudentPlatformAccount.institution_id == current_user.institution_id,
            ShowcasePermission.can_showcase_to_recruiter.is_(True),
        )
        .order_by(StudentPlatformAccount.verification_score.desc())
        .all()
    )

    profiles = []
    for acc, perm in rows:
        metrics = (
            db.query(ProfileMetric)
            .filter(
                ProfileMetric.profile_account_id == acc.id,
                ProfileMetric.collected_successfully.is_(True),
            )
            .order_by(ProfileMetric.collected_at.desc())
            .all()
        )
        dedup_metrics = {}
        for m in metrics:
            if m.metric_name not in dedup_metrics:
                dedup_metrics[m.metric_name] = {
                    "metric_name": m.metric_name,
                    "metric_value": m.metric_value,
                    "metric_unit": m.metric_unit,
                    "normalized_score": m.normalized_score,
                }

        profiles.append(
            {
                "profile_id": acc.id,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "verification_status": acc.verification_status,
                "verification_level": acc.verification_level,
                "verification_score": acc.verification_score,
                "evidence_coverage": acc.evidence_coverage,
                "ownership_verified": acc.ownership_status in ("VERIFIED", "MANUAL_VERIFIED"),
                "showcase_as_verified": perm.showcase_as_verified,
                "visibility_label": perm.visibility_label,
                "policy_note": perm.policy_reason,
                "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
                "metrics": list(dedup_metrics.values()),
            }
        )

    return {
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "department": student.department,
            "graduation_year": student.graduation_year,
            "student_roll_no": student.student_roll_no,
            "is_synthetic_demo": student.is_synthetic_demo,
        },
        "profiles": profiles,
        "count": len(profiles),
    }


@router.get("/profiles/{profile_id}")
def get_single_showcased_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    """Direct profile lookup by recruiter; explicitly rejects restricted or cross-tenant profiles."""
    row = (
        db.query(StudentPlatformAccount, ShowcasePermission)
        .join(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(StudentPlatformAccount.id == profile_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Profile not found.")
    acc, perm = row
    enforce_tenant_isolation(current_user.institution_id, acc.institution_id)

    if not perm.can_showcase_to_recruiter:
        raise HTTPException(
            status_code=403,
            detail="Access denied: this student profile is not permitted for recruiter showcase.",
        )

    return {
        "profile_id": acc.id,
        "student_id": acc.student_id,
        "platform": acc.platform,
        "username": acc.username,
        "url": acc.normalized_url,
        "verification_status": acc.verification_status,
        "verification_level": acc.verification_level,
        "verification_score": acc.verification_score,
        "evidence_coverage": acc.evidence_coverage,
        "showcase_as_verified": perm.showcase_as_verified,
        "visibility_label": perm.visibility_label,
        "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
    }


@router.get("/drives/{drive_id}/eligible-candidates")
def list_recruiter_eligible_drive_candidates(
    drive_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("recruiter")),
):
    """
    Expose ONLY authorized ELIGIBLE / CONDITIONALLY_ELIGIBLE candidate summaries for a drive
    within the recruiter's institution. Private raw academic records, ineligible students,
    backlogs, and appeals are never exposed.
    """
    drive = db.query(PlacementDrive).filter(PlacementDrive.id == drive_id).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Placement drive not found.")
    enforce_tenant_isolation(current_user.institution_id, drive.institution_id)

    evals = (
        db.query(EligibilityEvaluation, User)
        .join(User, User.id == EligibilityEvaluation.student_id)
        .filter(
            EligibilityEvaluation.drive_id == drive.id,
            EligibilityEvaluation.is_latest.is_(True),
        )
        .all()
    )

    cleared = []
    for ev, st in evals:
        rep = serialize_evaluation_report(db, ev, drive=drive, student=st)
        if rep["effective_status"] not in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}:
            continue
        cleared.append(
            {
                "student_id": st.id,
                "full_name": st.full_name,
                "department": st.department,
                "graduation_year": st.graduation_year,
                "eligibility_status": rep["effective_status"],
                "rule_set_version": rep["rule_set_version"],
                "passed_rules_count": rep["counts"]["passed"],
            }
        )

    return {
        "drive_id": drive.id,
        "company_name": drive.company_name,
        "role_title": drive.role_title,
        "eligible_candidates": cleared,
        "count": len(cleared),
    }
