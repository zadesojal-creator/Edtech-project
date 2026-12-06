from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.models.entities import ShowcasePermission, StudentPlatformAccount, VerificationThreshold
from app.models.enums import ShowcaseVisibility, VerificationStatus
from app.services.scoring import get_active_rule_and_threshold


def evaluate_showcase_policy(
    status: str,
    threshold: VerificationThreshold,
) -> tuple[bool, bool, str, str]:
    """
    Determine (can_showcase_to_recruiter, showcase_as_verified, visibility_label, policy_reason).
    """
    if status == VerificationStatus.VERIFIED.value:
        return (
            True,
            True,
            ShowcaseVisibility.ALLOWED.value,
            "Profile satisfies all mandatory VERIFIED conditions and is permitted for recruiter showcase.",
        )

    if status == VerificationStatus.PARTIALLY_VERIFIED.value:
        if threshold.allow_partial_showcase:
            return (
                True,
                False,
                ShowcaseVisibility.PARTIAL_LABELED.value,
                "Partially verified profile permitted by institution policy; clearly labeled as NOT fully verified.",
            )
        return (
            False,
            False,
            ShowcaseVisibility.RESTRICTED.value,
            "Partially verified profile is withheld from verified recruiter showcase under institution policy.",
        )

    if status in (
        VerificationStatus.NEEDS_REVIEW.value,
        VerificationStatus.PENDING.value,
        VerificationStatus.PROCESSING.value,
    ):
        return (
            False,
            False,
            ShowcaseVisibility.PENDING_REVIEW.value,
            f"Profile status is {status}; restricted from recruiter view until review/verification completes.",
        )

    return (
        False,
        False,
        ShowcaseVisibility.RESTRICTED.value,
        f"Profile status is {status}; not eligible for recruiter showcase.",
    )


def sync_showcase_permission(
    db: Session,
    account: StudentPlatformAccount,
    threshold: VerificationThreshold | None = None,
    preserve_admin_override: bool = False,
) -> ShowcasePermission:
    """Persist or update backend showcase permissions for a student platform account."""
    if threshold is None:
        _, threshold = get_active_rule_and_threshold(db, account.institution_id, account.platform)

    existing = (
        db.query(ShowcasePermission)
        .filter(ShowcasePermission.profile_account_id == account.id)
        .first()
    )

    if existing and existing.is_admin_override and preserve_admin_override:
        return existing

    can_show, as_verified, label, reason = evaluate_showcase_policy(account.verification_status, threshold)
    now = datetime.now(timezone.utc)

    if existing:
        existing.can_showcase_to_recruiter = can_show
        existing.showcase_as_verified = as_verified
        existing.visibility_label = label
        existing.policy_reason = reason
        existing.is_admin_override = False
        existing.updated_at = now
        return existing

    perm = ShowcasePermission(
        institution_id=account.institution_id,
        student_id=account.student_id,
        profile_account_id=account.id,
        can_showcase_to_recruiter=can_show,
        showcase_as_verified=as_verified,
        visibility_label=label,
        policy_reason=reason,
        is_admin_override=False,
        updated_at=now,
    )
    db.add(perm)
    return perm


def reevaluate_institution_showcase_permissions(
    db: Session,
    institution_id: str,
    platform: str | None = None,
) -> int:
    """Recalculate showcase permissions whenever thresholds or policies change."""
    query = db.query(StudentPlatformAccount).filter(
        StudentPlatformAccount.institution_id == institution_id
    )
    if platform:
        query = query.filter(StudentPlatformAccount.platform == platform)

    accounts = query.all()
    count = 0
    for acc in accounts:
        sync_showcase_permission(db, acc, preserve_admin_override=True)
        count += 1
    db.flush()
    return count
