from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, engine, get_db
from app.core.logging_config import get_recent_runtime_logs
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.entities import (
    PlatformIntegration,
    ProfileAnomaly,
    ProfileVerificationHistory,
    ShowcasePermission,
    StudentPlatformAccount,
    User,
    VerificationAuditLog,
    VerificationReview,
    VerificationRule,
    VerificationThreshold,
)
from app.models.enums import OwnershipStatus, VerificationStage, VerificationStatus
from app.schemas.verification import (
    AdminReviewDecisionRequest,
    ThresholdBulkUpdateRequest,
)
from app.services.assessment.code_runner import detect_execution_capability
from app.services.orchestrator import run_verification_orchestrator
from app.services.placement.notifications import is_smtp_configured
from app.services.reports import build_consolidated_student_report, save_consolidated_report
from app.services.scoring import ensure_default_rules_and_thresholds
from app.services.showcase import (
    reevaluate_institution_showcase_permissions,
    sync_showcase_permission,
)
from app.services.skills.storage import is_supabase_storage_configured

router = APIRouter(prefix="/api/admin/verification", tags=["admin"])


@router.get("/records")
def list_institution_verification_records(
    platform: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ensure_default_rules_and_thresholds(db, current_user.institution_id)
    query = (
        db.query(StudentPlatformAccount, User, ShowcasePermission)
        .join(User, User.id == StudentPlatformAccount.student_id)
        .outerjoin(ShowcasePermission, ShowcasePermission.profile_account_id == StudentPlatformAccount.id)
        .filter(StudentPlatformAccount.institution_id == current_user.institution_id)
    )
    if platform:
        query = query.filter(StudentPlatformAccount.platform == platform)
    if status:
        query = query.filter(StudentPlatformAccount.verification_status == status)
    if search:
        like = f"%{search.strip()}%"
        query = query.filter(
            (User.full_name.ilike(like))
            | (User.email.ilike(like))
            | (StudentPlatformAccount.username.ilike(like))
            | (StudentPlatformAccount.normalized_url.ilike(like))
        )

    rows = query.order_by(StudentPlatformAccount.updated_at.desc()).all()
    records = []
    for acc, student, perm in rows:
        records.append(
            {
                "profile_id": acc.id,
                "student_id": student.id,
                "student_name": student.full_name,
                "student_email": student.email,
                "student_roll_no": student.student_roll_no,
                "department": student.department,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "verification_status": acc.verification_status,
                "verification_level": acc.verification_level,
                "verification_score": acc.verification_score,
                "evidence_coverage": acc.evidence_coverage,
                "ownership_status": acc.ownership_status,
                "rule_version": acc.rule_version,
                "status_explanation": acc.status_explanation,
                "last_verified_at": acc.last_verified_at.isoformat() if acc.last_verified_at else None,
                "is_synthetic_demo": acc.is_synthetic_demo,
                "showcase": {
                    "can_showcase": perm.can_showcase_to_recruiter if perm else False,
                    "visibility_label": perm.visibility_label if perm else "RESTRICTED",
                    "is_admin_override": perm.is_admin_override if perm else False,
                },
            }
        )
    return {"records": records, "count": len(records)}


@router.get("/reviews")
def list_reviews(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    query = (
        db.query(VerificationReview, StudentPlatformAccount, User)
        .join(StudentPlatformAccount, StudentPlatformAccount.id == VerificationReview.profile_account_id)
        .join(User, User.id == StudentPlatformAccount.student_id)
        .filter(VerificationReview.institution_id == current_user.institution_id)
    )
    if status_filter:
        query = query.filter(VerificationReview.status == status_filter)

    rows = query.order_by(VerificationReview.created_at.desc()).all()
    reviews = []
    for rev, acc, student in rows:
        anomalies = (
            db.query(ProfileAnomaly)
            .filter(ProfileAnomaly.profile_account_id == acc.id)
            .all()
        )
        reviews.append(
            {
                "review_id": rev.id,
                "profile_id": acc.id,
                "student_id": student.id,
                "student_name": student.full_name,
                "student_email": student.email,
                "platform": acc.platform,
                "username": acc.username,
                "url": acc.normalized_url,
                "current_profile_status": acc.verification_status,
                "current_score": acc.verification_score,
                "evidence_coverage": acc.evidence_coverage,
                "ownership_status": acc.ownership_status,
                "review_type": rev.review_type,
                "review_status": rev.status,
                "student_notes": rev.student_notes,
                "supporting_evidence_url": rev.supporting_evidence_url,
                "decision_reason": rev.decision_reason,
                "anomalies": [
                    {"code": a.anomaly_code, "severity": a.severity, "description": a.description}
                    for a in anomalies
                ],
                "created_at": rev.created_at.isoformat() if rev.created_at else None,
                "reviewed_at": rev.reviewed_at.isoformat() if rev.reviewed_at else None,
            }
        )
    return {"reviews": reviews, "count": len(reviews)}


@router.post("/profiles/{profile_id}/review")
def submit_manual_review_decision(
    profile_id: str,
    payload: AdminReviewDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    acc = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == profile_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")
    enforce_tenant_isolation(current_user.institution_id, acc.institution_id)

    now = datetime.now(timezone.utc)
    previous_status = acc.verification_status

    if payload.verify_ownership:
        acc.ownership_status = OwnershipStatus.MANUAL_VERIFIED.value
        acc.ownership_method = "MANUAL_ADMIN_APPROVAL"
        acc.ownership_verified_at = now

    acc.verification_status = payload.new_status
    if payload.new_status == VerificationStatus.VERIFIED.value:
        acc.verification_level = 3
    elif payload.new_status == VerificationStatus.PARTIALLY_VERIFIED.value:
        acc.verification_level = 2
    else:
        acc.verification_level = 1
    acc.status_explanation = f"T&P Review ({payload.decision}): {payload.reason}"
    acc.last_verified_at = now

    # Resolve pending reviews & anomalies when approved/rejected
    open_reviews = (
        db.query(VerificationReview)
        .filter(
            VerificationReview.profile_account_id == acc.id,
            VerificationReview.status == "PENDING",
        )
        .all()
    )
    if open_reviews:
        for rev in open_reviews:
            rev.status = payload.decision
            rev.reviewer_id = current_user.id
            rev.previous_profile_status = previous_status
            rev.new_profile_status = payload.new_status
            rev.decision_reason = payload.reason
            rev.reviewed_at = now
    else:
        db.add(
            VerificationReview(
                institution_id=acc.institution_id,
                profile_account_id=acc.id,
                requested_by_user_id=acc.student_id,
                review_type="MANUAL_OVERRIDE",
                status=payload.decision,
                reviewer_id=current_user.id,
                previous_profile_status=previous_status,
                new_profile_status=payload.new_status,
                decision_reason=payload.reason,
                reviewed_at=now,
            )
        )

    if payload.decision == "APPROVED":
        db.query(ProfileAnomaly).filter(
            ProfileAnomaly.profile_account_id == acc.id,
            ProfileAnomaly.is_resolved.is_(False),
        ).update({"is_resolved": True, "resolved_by": current_user.id})

    # Update showcase permission (with optional explicit override)
    perm = sync_showcase_permission(db, acc)
    if payload.override_showcase is not None:
        perm.can_showcase_to_recruiter = payload.override_showcase
        perm.showcase_as_verified = payload.override_showcase and (
            payload.new_status == VerificationStatus.VERIFIED.value
        )
        perm.visibility_label = "ALLOWED" if payload.override_showcase else "RESTRICTED"
        perm.policy_reason = f"Manual T&P override by {current_user.full_name}: {payload.reason}"
        perm.is_admin_override = True
        perm.override_by = current_user.id
        perm.updated_at = now

    db.add(
        ProfileVerificationHistory(
            profile_account_id=acc.id,
            verification_status=acc.verification_status,
            verification_level=acc.verification_level,
            verification_score=acc.verification_score,
            evidence_coverage=acc.evidence_coverage,
            ownership_status=acc.ownership_status,
            rule_version=acc.rule_version,
            explanation=acc.status_explanation,
            snapshot={"manual_review": True, "decision": payload.decision, "reviewer_id": current_user.id},
        )
    )

    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="MANUAL_REVIEW_DECISION",
            entity_type="student_platform_account",
            entity_id=acc.id,
            previous_state={"status": previous_status},
            new_state={
                "status": payload.new_status,
                "decision": payload.decision,
                "can_showcase": perm.can_showcase_to_recruiter,
            },
            reason=payload.reason,
        )
    )

    student = db.query(User).filter(User.id == acc.student_id).first()
    if student:
        save_consolidated_report(db, student)

    db.commit()
    return {
        "profile_id": acc.id,
        "previous_status": previous_status,
        "new_status": acc.verification_status,
        "decision": payload.decision,
        "can_showcase_to_recruiter": perm.can_showcase_to_recruiter,
    }


@router.get("/students/{student_id}/report")
def admin_get_student_consolidated_report(
    student_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    student = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")
    enforce_tenant_isolation(current_user.institution_id, student.institution_id)
    return build_consolidated_student_report(db, student)


@router.get("/thresholds")
def get_thresholds_and_rules(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ensure_default_rules_and_thresholds(db, current_user.institution_id)
    db.commit()
    thresholds = (
        db.query(VerificationThreshold)
        .filter(
            VerificationThreshold.institution_id == current_user.institution_id,
            VerificationThreshold.is_active.is_(True),
        )
        .order_by(VerificationThreshold.platform.asc())
        .all()
    )
    rules = {
        r.platform: r
        for r in db.query(VerificationRule)
        .filter(
            VerificationRule.institution_id == current_user.institution_id,
            VerificationRule.is_active.is_(True),
        )
        .all()
    }
    return {
        "thresholds": [
            {
                "platform": t.platform,
                "version": t.version,
                "verified_min_score": t.verified_min_score,
                "partially_verified_min_score": t.partially_verified_min_score,
                "min_evidence_coverage": t.min_evidence_coverage,
                "require_ownership_for_verified": t.require_ownership_for_verified,
                "allow_partial_showcase": t.allow_partial_showcase,
                "weights": rules[t.platform].weights if t.platform in rules else {},
                "rule_version": rules[t.platform].version if t.platform in rules else 1,
            }
            for t in thresholds
        ]
    }


@router.put("/thresholds")
def update_thresholds_and_rules(
    payload: ThresholdBulkUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ensure_default_rules_and_thresholds(db, current_user.institution_id)
    updated_platforms = []

    for item in payload.thresholds:
        cur_t = (
            db.query(VerificationThreshold)
            .filter(
                VerificationThreshold.institution_id == current_user.institution_id,
                VerificationThreshold.platform == item.platform,
                VerificationThreshold.is_active.is_(True),
            )
            .order_by(VerificationThreshold.version.desc())
            .first()
        )
        next_t_ver = (cur_t.version + 1) if cur_t else 1
        prev_snapshot = (
            {
                "verified_min_score": cur_t.verified_min_score,
                "partially_verified_min_score": cur_t.partially_verified_min_score,
                "min_evidence_coverage": cur_t.min_evidence_coverage,
                "require_ownership_for_verified": cur_t.require_ownership_for_verified,
                "allow_partial_showcase": cur_t.allow_partial_showcase,
            }
            if cur_t
            else None
        )
        if cur_t:
            cur_t.is_active = False

        new_t = VerificationThreshold(
            institution_id=current_user.institution_id,
            platform=item.platform,
            version=next_t_ver,
            verified_min_score=item.verified_min_score,
            partially_verified_min_score=item.partially_verified_min_score,
            min_evidence_coverage=item.min_evidence_coverage,
            require_ownership_for_verified=item.require_ownership_for_verified,
            allow_partial_showcase=item.allow_partial_showcase,
            is_active=True,
            updated_by=current_user.id,
        )
        db.add(new_t)

        if item.weights is not None:
            cur_r = (
                db.query(VerificationRule)
                .filter(
                    VerificationRule.institution_id == current_user.institution_id,
                    VerificationRule.platform == item.platform,
                    VerificationRule.is_active.is_(True),
                )
                .order_by(VerificationRule.version.desc())
                .first()
            )
            next_r_ver = (cur_r.version + 1) if cur_r else 1
            if cur_r:
                cur_r.is_active = False
            db.add(
                VerificationRule(
                    institution_id=current_user.institution_id,
                    platform=item.platform,
                    version=next_r_ver,
                    weights=item.weights,
                    is_active=True,
                    created_by=current_user.id,
                )
            )

        db.flush()
        reevaluate_institution_showcase_permissions(db, current_user.institution_id, platform=item.platform)
        db.add(
            VerificationAuditLog(
                institution_id=current_user.institution_id,
                actor_user_id=current_user.id,
                actor_role=current_user.role,
                action="THRESHOLD_CONFIG_UPDATED",
                entity_type="verification_threshold",
                entity_id=f"{current_user.institution_id}:{item.platform}",
                previous_state=prev_snapshot,
                new_state=item.model_dump(),
                reason=f"T&P updated scoring/threshold configuration for {item.platform} (v{next_t_ver}).",
            )
        )
        updated_platforms.append(item.platform)

    db.commit()
    return {"updated_platforms": updated_platforms, "status": "saved"}


@router.post("/profiles/{profile_id}/recheck")
async def admin_recheck_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    acc = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == profile_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Profile not found.")
    enforce_tenant_isolation(current_user.institution_id, acc.institution_id)

    from app.models.entities import ProfileSyncRun

    run = ProfileSyncRun(
        institution_id=acc.institution_id,
        student_id=acc.student_id,
        triggered_by_user_id=current_user.id,
        status="PENDING",
        total_profiles=1,
        profile_progress={acc.id: {"stage": VerificationStage.WAITING.value, "status": "PENDING"}},
    )
    db.add(run)
    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="ADMIN_TRIGGERED_RECHECK",
            entity_type="student_platform_account",
            entity_id=acc.id,
            reason="T&P administrator triggered profile re-verification.",
        )
    )
    db.commit()
    db.refresh(run)

    await run_verification_orchestrator(
        db_session_factory=SessionLocal,
        run_id=run.id,
        student_id=acc.student_id,
        profile_ids=[acc.id],
    )
    db.refresh(acc)
    return {
        "profile_id": acc.id,
        "verification_status": acc.verification_status,
        "verification_score": acc.verification_score,
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    logs = (
        db.query(VerificationAuditLog)
        .filter(VerificationAuditLog.institution_id == current_user.institution_id)
        .order_by(VerificationAuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "logs": [
            {
                "id": l.id,
                "actor_user_id": l.actor_user_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "entity_type": l.entity_type,
                "entity_id": l.entity_id,
                "previous_state": l.previous_state,
                "new_state": l.new_state,
                "reason": l.reason,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]
    }


@router.get("/integrations")
def get_platform_integrations_health(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("tnp_admin")),
):
    items = db.query(PlatformIntegration).order_by(PlatformIntegration.platform.asc()).all()
    return {
        "integrations": [
            {
                "platform": i.platform,
                "display_name": i.display_name,
                "adapter_name": i.adapter_name,
                "is_enabled": i.is_enabled,
                "supports_official_api": i.supports_official_api,
                "supports_ownership_challenge": i.supports_ownership_challenge,
                "last_api_status": i.last_api_status,
                "last_error_message": i.last_error_message,
                "failure_count": i.failure_count,
                "last_checked_at": i.last_checked_at.isoformat() if i.last_checked_at else None,
            }
            for i in items
        ]
    }


@router.get("/integrations/live-status")
def get_live_integrations_status(
    _user: User = Depends(require_roles("tnp_admin")),
):
    """Report live operational status of all real external integrations without exposing secrets."""
    settings = get_settings()
    code_cap = detect_execution_capability()
    smtp_ok = is_smtp_configured()
    supa_ok = is_supabase_storage_configured()
    gh_token = bool(settings.GITHUB_TOKEN.strip())
    kaggle_ok = bool(settings.KAGGLE_USERNAME.strip() and settings.KAGGLE_KEY.strip())
    adzuna_ok = bool(settings.ADZUNA_APP_ID.strip() and settings.ADZUNA_APP_KEY.strip())
    gemini_ok = bool(settings.GEMINI_API_KEY.strip())
    return {
        "environment": settings.ENVIRONMENT,
        "services": [
            {
                "key": "database",
                "name": "Database Backend",
                "connected": True,
                "mode": engine.dialect.name.upper(),
                "detail": f"Connected via SQLAlchemy ({engine.dialect.name}).",
                "required_env": ["DATABASE_URL"],
            },
            {
                "key": "github",
                "name": "GitHub Official REST API",
                "connected": gh_token,
                "mode": "AUTHENTICATED" if gh_token else "ANONYMOUS_RATE_LIMITED",
                "detail": (
                    "GITHUB_TOKEN configured (5,000 req/hr quota)."
                    if gh_token
                    else "Running unauthenticated (60 req/hr quota); set GITHUB_TOKEN for production."
                ),
                "required_env": ["GITHUB_TOKEN"],
            },
            {
                "key": "smtp",
                "name": "Email Delivery (SMTP)",
                "connected": smtp_ok,
                "mode": "SMTP_ACTIVE" if smtp_ok else "IN_APP_ONLY",
                "detail": (
                    f"Real email delivery active via {settings.SMTP_HOST}:{settings.SMTP_PORT}."
                    if smtp_ok
                    else "In-app notifications active; set SMTP_HOST and SMTP_FROM_EMAIL to send real emails."
                ),
                "required_env": ["SMTP_HOST", "SMTP_FROM_EMAIL"],
            },
            {
                "key": "supabase_storage",
                "name": "Resume Object Storage (Supabase)",
                "connected": supa_ok,
                "mode": "SUPABASE_BUCKET" if supa_ok else "DATABASE_FALLBACK",
                "detail": (
                    f"Storing resumes in private bucket '{settings.SUPABASE_RESUME_BUCKET}'."
                    if supa_ok
                    else "Storing resumes securely in database; set SUPABASE_URL and SUPABASE_SERVICE_KEY for object storage."
                ),
                "required_env": ["SUPABASE_URL", "SUPABASE_SERVICE_KEY"],
            },
            {
                "key": "code_execution",
                "name": "Isolated Code Execution Runner",
                "connected": bool(code_cap.get("operational")),
                "mode": code_cap.get("mode", "UNAVAILABLE"),
                "languages": code_cap.get("languages", []),
                "detail": code_cap.get("detail", ""),
                "required_env": ["CODE_EXECUTION_API_URL"],
            },
            {
                "key": "gemini",
                "name": "Gemini AI Interview Rubric Assist",
                "connected": gemini_ok,
                "mode": "GEMINI_ACTIVE" if gemini_ok else "DETERMINISTIC_RUBRIC",
                "detail": (
                    f"Gemini rubric validation active ({settings.GEMINI_MODEL})."
                    if gemini_ok
                    else "Deterministic 6-criterion rubric engine active; set GEMINI_API_KEY to enable AI assist."
                ),
                "required_env": ["GEMINI_API_KEY"],
            },
            {
                "key": "adzuna",
                "name": "Adzuna Job Demand API",
                "connected": adzuna_ok,
                "mode": "LIVE_API" if adzuna_ok else "UNCONFIGURED",
                "detail": (
                    f"Live Adzuna job search active ({settings.ADZUNA_COUNTRY.upper()})."
                    if adzuna_ok
                    else "Placement Drive & O*NET baselines active; set ADZUNA_APP_ID and ADZUNA_APP_KEY for live external jobs."
                ),
                "required_env": ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"],
            },
            {
                "key": "kaggle",
                "name": "Kaggle Official API",
                "connected": kaggle_ok,
                "mode": "LIVE_API" if kaggle_ok else "PUBLIC_CHECK_ONLY",
                "detail": (
                    "Kaggle API credentials configured for kernels & datasets."
                    if kaggle_ok
                    else "Public reachability & authorized exports active; set KAGGLE_USERNAME and KAGGLE_KEY for API verification."
                ),
                "required_env": ["KAGGLE_USERNAME", "KAGGLE_KEY"],
            },
        ],
    }


@router.get("/logs/runtime")
def get_runtime_logs(
    level: str | None = Query(default=None),
    event: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _user: User = Depends(require_roles("tnp_admin")),
):
    """Return recent structured JSON runtime/request/auth/error logs (secrets redacted)."""
    items = get_recent_runtime_logs(level=level, event=event, search=search, limit=limit)
    return {"logs": items, "count": len(items)}
