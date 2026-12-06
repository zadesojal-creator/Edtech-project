import asyncio
from datetime import datetime, timezone
from typing import Any
import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import (
    PlatformIntegration,
    ProfileAnomaly,
    ProfileEvidence,
    ProfileMetric,
    ProfileSyncRun,
    ProfileVerificationHistory,
    StudentPlatformAccount,
    User,
    VerificationAuditLog,
    VerificationReview,
)
from app.models.enums import VerificationStage, VerificationStatus
from app.services.adapters.registry import AdapterRegistry, get_default_registry
from app.services.platform_detector import detect_platform
from app.services.reports import save_consolidated_report, save_individual_report
from app.services.scoring import evaluate_profile_score, get_active_rule_and_threshold
from app.services.showcase import sync_showcase_permission


def _update_run_progress(
    db: Session,
    run_id: str | None,
    profile_id: str,
    stage: str,
    status: str | None = None,
    error: str | None = None,
) -> None:
    if not run_id:
        return
    run = db.query(ProfileSyncRun).filter(ProfileSyncRun.id == run_id).first()
    if not run:
        return
    prog = dict(run.profile_progress or {})
    prog[profile_id] = {
        "stage": stage,
        "status": status or prog.get(profile_id, {}).get("status", "PROCESSING"),
        "error": error,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    run.profile_progress = prog
    db.flush()


def _record_platform_health(
    db: Session,
    platform: str,
    adapter_name: str,
    supports_official_api: bool,
    supports_ownership: bool,
    display_name: str,
    api_failed: bool,
    error_message: str | None,
) -> None:
    integ = db.query(PlatformIntegration).filter(PlatformIntegration.platform == platform).first()
    now = datetime.now(timezone.utc)
    if not integ:
        integ = PlatformIntegration(
            platform=platform,
            display_name=display_name,
            adapter_name=adapter_name,
            supports_official_api=supports_official_api,
            supports_ownership_challenge=supports_ownership,
            last_api_status="DEGRADED" if api_failed else "HEALTHY",
            last_error_message=error_message,
            last_checked_at=now,
            failure_count=1 if api_failed else 0,
        )
        db.add(integ)
    else:
        integ.last_checked_at = now
        if api_failed:
            integ.last_api_status = "DEGRADED"
            integ.last_error_message = error_message
            integ.failure_count = (integ.failure_count or 0) + 1
        else:
            integ.last_api_status = "HEALTHY"
            integ.last_error_message = None


async def verify_single_profile_account(
    db: Session,
    account: StudentPlatformAccount,
    registry: AdapterRegistry,
    client: httpx.AsyncClient,
    run_id: str | None = None,
) -> StudentPlatformAccount:
    """
    Independently verify one student platform account.
    Failure on one profile never invalidates other profiles belonging to the student.
    """
    now = datetime.now(timezone.utc)
    try:
        # Stage 1: Detecting platform
        account.processing_stage = VerificationStage.DETECTING_PLATFORM.value
        account.verification_status = VerificationStatus.PROCESSING.value
        _update_run_progress(db, run_id, account.id, VerificationStage.DETECTING_PLATFORM.value, "PROCESSING")
        db.commit()

        detection = detect_platform(account.submitted_url, resolve_dns=False)
        account.platform = detection.platform
        account.username = detection.username
        account.normalized_url = detection.normalized_url
        account.is_supported = detection.supported

        adapter = registry.get(detection.platform)

        # Stage 2: Collecting evidence
        account.processing_stage = VerificationStage.COLLECTING_EVIDENCE.value
        _update_run_progress(db, run_id, account.id, VerificationStage.COLLECTING_EVIDENCE.value, "PROCESSING")
        db.commit()

        # Stage 3: Analyzing (runs inside adapter pipeline)
        output = await adapter.generate_verification_result(detection, account, client)

        account.processing_stage = VerificationStage.ANALYZING.value
        _update_run_progress(db, run_id, account.id, VerificationStage.ANALYZING.value, "PROCESSING")
        db.commit()

        # Persist collected evidence items
        for ev in output.evidence_items:
            db.add(
                ProfileEvidence(
                    profile_account_id=account.id,
                    run_id=run_id,
                    platform=ev.platform,
                    evidence_type=ev.evidence_type,
                    source_url=ev.source_url,
                    reliability=ev.reliability,
                    collected_successfully=ev.collected_successfully,
                    raw_payload=ev.raw_payload,
                    error_detail=ev.error_detail,
                    collected_at=ev.collected_at,
                )
            )

        # Persist metrics (null when unavailable, never 0)
        for m in output.metrics:
            db.add(
                ProfileMetric(
                    profile_account_id=account.id,
                    run_id=run_id,
                    metric_name=m.metric_name,
                    metric_value=m.metric_value,
                    metric_unit=m.metric_unit,
                    normalized_score=m.normalized_score,
                    source_platform=m.source_platform,
                    evidence_source=m.evidence_source,
                    evidence_url=m.evidence_url,
                    confidence=m.confidence,
                    collected_successfully=m.collected_successfully,
                    collected_at=m.collected_at,
                )
            )

        # Persist anomalies & auto-create T&P review item if needed
        # Clear prior unresolved auto-detected anomalies for fresh evaluation
        db.query(ProfileAnomaly).filter(
            ProfileAnomaly.profile_account_id == account.id,
            ProfileAnomaly.is_resolved.is_(False),
        ).delete()
        for anom in output.anomalies:
            db.add(
                ProfileAnomaly(
                    profile_account_id=account.id,
                    run_id=run_id,
                    anomaly_code=anom.anomaly_code,
                    severity=anom.severity,
                    description=anom.description,
                    evidence_detail=anom.evidence_detail,
                )
            )

        # Update ownership fields
        account.ownership_status = output.ownership.ownership_status
        account.ownership_method = output.ownership.method
        account.ownership_evidence_ref = output.ownership.evidence_ref
        if output.ownership.verified:
            account.ownership_verified_at = now

        # Stage 4: Scoring & thresholds
        account.processing_stage = VerificationStage.SCORING.value
        _update_run_progress(db, run_id, account.id, VerificationStage.SCORING.value, "PROCESSING")

        rule, threshold = get_active_rule_and_threshold(db, account.institution_id, account.platform)
        scoring = evaluate_profile_score(output, rule, threshold, is_supported=account.is_supported)

        account.verification_score = scoring.score
        account.evidence_coverage = scoring.evidence_coverage
        account.verification_level = scoring.verification_level
        account.verification_status = scoring.verification_status
        account.rule_version = scoring.rule_version
        account.status_explanation = scoring.explanation
        account.last_verified_at = now
        account.processing_stage = VerificationStage.COMPLETED.value

        # If NEEDS_REVIEW, ensure an open VerificationReview exists for T&P admin
        if scoring.verification_status == VerificationStatus.NEEDS_REVIEW.value:
            open_rev = (
                db.query(VerificationReview)
                .filter(
                    VerificationReview.profile_account_id == account.id,
                    VerificationReview.status == "PENDING",
                )
                .first()
            )
            if not open_rev:
                db.add(
                    VerificationReview(
                        institution_id=account.institution_id,
                        profile_account_id=account.id,
                        requested_by_user_id=account.student_id,
                        review_type="ANOMALY_REVIEW",
                        status="PENDING",
                        student_notes=scoring.explanation,
                    )
                )

        # Evaluate and persist backend showcase permissions
        sync_showcase_permission(db, account, threshold=threshold, preserve_admin_override=False)

        # Record immutable historical snapshot
        db.add(
            ProfileVerificationHistory(
                profile_account_id=account.id,
                run_id=run_id,
                verification_status=account.verification_status,
                verification_level=account.verification_level,
                verification_score=account.verification_score,
                evidence_coverage=account.evidence_coverage,
                ownership_status=account.ownership_status,
                rule_version=account.rule_version,
                explanation=scoring.explanation,
                snapshot={
                    "breakdown": scoring.breakdown,
                    "mandatory_checks": scoring.mandatory_checks,
                    "missing_metrics": scoring.missing_metrics,
                    "activity_summary": output.activity_summary,
                },
            )
        )

        # Record integration health
        _record_platform_health(
            db,
            platform=adapter.platform_name,
            adapter_name=adapter.__class__.__name__,
            supports_official_api=adapter.supports_official_api,
            supports_ownership=adapter.supports_ownership_challenge,
            display_name=adapter.display_name,
            api_failed=output.api_failed,
            error_message=output.api_error,
        )

        # Save individual report
        save_individual_report(
            db,
            account,
            scoring_breakdown=scoring.breakdown,
            mandatory_checks=scoring.mandatory_checks,
            activity_summary=output.activity_summary,
            recommendations=output.recommendations,
        )

        _update_run_progress(
            db,
            run_id,
            account.id,
            VerificationStage.COMPLETED.value,
            account.verification_status,
        )
        db.commit()
        return account

    except Exception as exc:
        db.rollback()
        # Isolate failure strictly to this single profile
        acc = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == account.id).first()
        if acc:
            acc.verification_status = VerificationStatus.VERIFICATION_FAILED.value
            acc.processing_stage = VerificationStage.FAILED.value
            acc.verification_level = 1
            acc.status_explanation = f"Verification failed independently due to unexpected error: {exc}"
            acc.last_verified_at = datetime.now(timezone.utc)
            sync_showcase_permission(db, acc)
            _update_run_progress(db, run_id, acc.id, VerificationStage.FAILED.value, "VERIFICATION_FAILED", str(exc))
            db.commit()
        return acc or account


async def run_verification_orchestrator(
    db_session_factory,
    run_id: str,
    student_id: str,
    profile_ids: list[str],
    registry: AdapterRegistry | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> ProfileSyncRun:
    """
    Central verification orchestrator:
    - Processes an arbitrary number of profiles for a student
    - Uses bounded concurrency (asyncio.Semaphore)
    - Guarantees one failed profile never invalidates others
    - Generates individual and consolidated reports
    """
    settings = get_settings()
    reg = registry or get_default_registry()
    sem = asyncio.Semaphore(settings.MAX_CONCURRENT_VERIFICATIONS)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS)

    async def _worker(pid: str) -> tuple[str, str]:
        async with sem:
            local_db = db_session_factory()
            try:
                acc = (
                    local_db.query(StudentPlatformAccount)
                    .filter(
                        StudentPlatformAccount.id == pid,
                        StudentPlatformAccount.student_id == student_id,
                    )
                    .first()
                )
                if not acc:
                    return pid, "MISSING"
                updated = await verify_single_profile_account(
                    local_db, acc, reg, client, run_id=run_id
                )
                return pid, updated.verification_status
            finally:
                local_db.close()

    try:
        db = db_session_factory()
        try:
            run = db.query(ProfileSyncRun).filter(ProfileSyncRun.id == run_id).first()
            if run:
                run.status = "PROCESSING"
                db.commit()
        finally:
            db.close()

        # Run bounded concurrent tasks independently
        results = await asyncio.gather(*(_worker(pid) for pid in profile_ids), return_exceptions=True)

        completed = 0
        failed = 0
        for res in results:
            if isinstance(res, Exception):
                failed += 1
            else:
                _, st = res
                if st == VerificationStatus.VERIFICATION_FAILED.value:
                    failed += 1
                completed += 1

        db = db_session_factory()
        try:
            run = db.query(ProfileSyncRun).filter(ProfileSyncRun.id == run_id).first()
            if run:
                run.completed_profiles = completed
                run.failed_profiles = failed
                run.status = "COMPLETED"
                run.finished_at = datetime.now(timezone.utc)

            student = db.query(User).filter(User.id == student_id).first()
            if student:
                save_consolidated_report(db, student)
                db.add(
                    VerificationAuditLog(
                        institution_id=student.institution_id,
                        actor_user_id=student.id,
                        actor_role=student.role,
                        action="VERIFICATION_RUN_COMPLETED",
                        entity_type="profile_sync_run",
                        entity_id=run_id,
                        new_state={
                            "total_profiles": len(profile_ids),
                            "completed_profiles": completed,
                            "failed_profiles": failed,
                        },
                        reason="Automated multi-platform verification run completed.",
                    )
                )
            db.commit()
            db.refresh(run)
            return run
        finally:
            db.close()
    finally:
        if owns_client:
            await client.aclose()
