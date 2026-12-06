import secrets
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_roles
from app.core.ssrf import UnsafeURLError
from app.models.entities import (
    ShowcasePermission,
    StudentPlatformAccount,
    User,
    VerificationAuditLog,
)
from app.models.enums import OwnershipStatus, VerificationStage, VerificationStatus
from app.schemas.verification import (
    AuthorizedEvidenceRequest,
    DetectUrlRequest,
    ProfileSubmitRequest,
)
from app.services.adapters.registry import get_default_registry
from app.services.platform_detector import detect_platform
from app.services.showcase import sync_showcase_permission

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


def _serialize_account(acc: StudentPlatformAccount, perm: ShowcasePermission | None) -> dict:
    return {
        "id": acc.id,
        "student_id": acc.student_id,
        "institution_id": acc.institution_id,
        "submitted_url": acc.submitted_url,
        "normalized_url": acc.normalized_url,
        "platform": acc.platform,
        "username": acc.username,
        "is_supported": acc.is_supported,
        "verification_status": acc.verification_status,
        "processing_stage": acc.processing_stage,
        "verification_level": acc.verification_level,
        "verification_score": acc.verification_score,
        "evidence_coverage": acc.evidence_coverage,
        "rule_version": acc.rule_version,
        "status_explanation": acc.status_explanation,
        "ownership_status": acc.ownership_status,
        "ownership_method": acc.ownership_method,
        "ownership_challenge_token": acc.ownership_challenge_token,
        "ownership_evidence_ref": acc.ownership_evidence_ref,
        "ownership_verified_at": acc.ownership_verified_at.isoformat() if acc.ownership_verified_at else None,
        "has_authorized_evidence": bool(acc.authorized_evidence),
        "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
        "is_synthetic_demo": acc.is_synthetic_demo,
        "created_at": acc.created_at.isoformat() if acc.created_at else None,
        "showcase": {
            "can_showcase_to_recruiter": perm.can_showcase_to_recruiter if perm else False,
            "showcase_as_verified": perm.showcase_as_verified if perm else False,
            "visibility_label": perm.visibility_label if perm else "RESTRICTED",
            "policy_reason": perm.policy_reason if perm else "Pending initial verification.",
        },
    }


@router.get("/platforms")
def list_supported_platforms():
    reg = get_default_registry()
    return {"platforms": reg.list_platforms()}


@router.post("/detect")
def detect_submitted_urls(
    payload: DetectUrlRequest,
    _user: User = Depends(require_roles("student", "tnp_admin")),
):
    results = []
    seen_normalized = set()
    for raw in payload.urls:
        try:
            det = detect_platform(raw, resolve_dns=False)
            is_dup = det.normalized_url in seen_normalized
            seen_normalized.add(det.normalized_url)
            item = det.to_dict()
            item["valid"] = True
            item["duplicate_in_batch"] = is_dup
            results.append(item)
        except UnsafeURLError as exc:
            results.append(
                {
                    "submitted_url": raw,
                    "normalized_url": None,
                    "domain": None,
                    "platform": None,
                    "username": None,
                    "supported": False,
                    "valid": False,
                    "duplicate_in_batch": False,
                    "reason": str(exc),
                }
            )
    return {"results": results}


@router.post("/submit", status_code=status.HTTP_201_CREATED)
def submit_profiles(
    payload: ProfileSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    created = []
    skipped_duplicates = []
    rejected = []

    existing_urls = {
        a.normalized_url
        for a in db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == current_user.id)
        .all()
    }

    for raw in payload.urls:
        try:
            det = detect_platform(raw, resolve_dns=False)
        except UnsafeURLError as exc:
            rejected.append({"url": raw, "reason": str(exc)})
            continue

        if det.normalized_url in existing_urls:
            skipped_duplicates.append({"url": raw, "normalized_url": det.normalized_url, "reason": "Duplicate profile URL already submitted."})
            continue

        existing_urls.add(det.normalized_url)
        acc = StudentPlatformAccount(
            institution_id=current_user.institution_id,
            student_id=current_user.id,
            submitted_url=raw.strip(),
            normalized_url=det.normalized_url,
            platform=det.platform,
            username=det.username,
            is_supported=det.supported,
            verification_status=VerificationStatus.PENDING.value,
            processing_stage=VerificationStage.WAITING.value,
            verification_level=0,
            ownership_status=OwnershipStatus.UNVERIFIED.value,
            is_synthetic_demo=current_user.is_synthetic_demo,
        )
        db.add(acc)
        db.flush()
        perm = sync_showcase_permission(db, acc)
        created.append(_serialize_account(acc, perm))

    if created:
        db.add(
            VerificationAuditLog(
                institution_id=current_user.institution_id,
                actor_user_id=current_user.id,
                actor_role=current_user.role,
                action="PROFILES_SUBMITTED",
                entity_type="student_platform_account",
                entity_id=current_user.id,
                new_state={"submitted_count": len(created), "platforms": [c["platform"] for c in created]},
                reason="Student submitted external platform profile URLs.",
            )
        )

    db.commit()
    return {
        "submitted": created,
        "skipped_duplicates": skipped_duplicates,
        "rejected": rejected,
        "total_submitted": len(created),
    }


@router.get("")
def list_my_profiles(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    accounts = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == current_user.id)
        .order_by(StudentPlatformAccount.created_at.desc())
        .all()
    )
    perms = {
        p.profile_account_id: p
        for p in db.query(ShowcasePermission)
        .filter(ShowcasePermission.student_id == current_user.id)
        .all()
    }
    return {
        "profiles": [_serialize_account(a, perms.get(a.id)) for a in accounts],
        "count": len(accounts),
    }


@router.post("/{profile_id}/ownership-challenge")
def generate_ownership_challenge(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    acc = (
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.id == profile_id,
            StudentPlatformAccount.student_id == current_user.id,
        )
        .first()
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")

    if not acc.ownership_challenge_token:
        acc.ownership_challenge_token = f"SB-VERIFY-{secrets.token_hex(4).upper()}"
    if acc.ownership_status == OwnershipStatus.UNVERIFIED.value:
        acc.ownership_status = OwnershipStatus.CHALLENGE_PENDING.value
    acc.ownership_method = "PUBLIC_PROFILE_TOKEN"

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="OWNERSHIP_CHALLENGE_GENERATED",
            entity_type="student_platform_account",
            entity_id=acc.id,
            new_state={"platform": acc.platform, "ownership_status": acc.ownership_status},
            reason="Generated public profile ownership verification token.",
        )
    )
    db.commit()

    instructions = {
        "github": f"Add '{acc.ownership_challenge_token}' to your GitHub bio, repository description, or profile README, then run Re-Verify.",
        "codeforces": f"Temporarily add '{acc.ownership_challenge_token}' to your Codeforces First Name or Organization setting, then run Re-Verify.",
        "generic": f"Add <meta name=\"skillbridge-verify\" content=\"{acc.ownership_challenge_token}\"> to your website HTML head, then run Re-Verify.",
    }.get(
        acc.platform,
        f"Add '{acc.ownership_challenge_token}' to your public {acc.platform.title()} bio or submit authorized evidence / T&P review.",
    )

    return {
        "profile_id": acc.id,
        "platform": acc.platform,
        "challenge_token": acc.ownership_challenge_token,
        "ownership_status": acc.ownership_status,
        "instructions": instructions,
    }


@router.post("/{profile_id}/authorized-evidence")
def upload_authorized_evidence(
    profile_id: str,
    payload: AuthorizedEvidenceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    acc = (
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.id == profile_id,
            StudentPlatformAccount.student_id == current_user.id,
        )
        .first()
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")

    acc.authorized_evidence = payload.evidence
    acc.verification_status = VerificationStatus.PENDING.value
    acc.processing_stage = VerificationStage.WAITING.value

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="AUTHORIZED_EVIDENCE_UPLOADED",
            entity_type="student_platform_account",
            entity_id=acc.id,
            new_state={"keys": sorted(list(payload.evidence.keys()))},
            reason="Student submitted authorized platform export/evidence for verification.",
        )
    )
    db.commit()
    return {"profile_id": acc.id, "status": "saved", "message": "Authorized evidence saved. Run verification to re-score."}


@router.delete("/{profile_id}")
def delete_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    acc = (
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.id == profile_id,
            StudentPlatformAccount.student_id == current_user.id,
        )
        .first()
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="PROFILE_REMOVED",
            entity_type="student_platform_account",
            entity_id=acc.id,
            previous_state={"platform": acc.platform, "url": acc.normalized_url},
            reason="Student removed submitted profile.",
        )
    )
    db.delete(acc)
    db.commit()
    return {"deleted": True, "profile_id": profile_id}
