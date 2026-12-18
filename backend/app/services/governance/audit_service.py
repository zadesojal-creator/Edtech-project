from __future__ import annotations

import hashlib
import json
import re
import threading
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAuditLog
from app.models.drive_management_models import PlacementAuditLog
from app.models.eligibility_models import EligibilityAuditLog
from app.models.entities import VerificationAuditLog
from app.models.governance_models import (
    GovernanceAuditEvent,
    GovernanceAuditIntegrityCheck,
    GovernanceReviewCase,
)
from app.models.tnp_models import TnpAdminActivityLog

_AUDIT_CHAIN_LOCK = threading.RLock()

_REDACT_KEY_PATTERNS = (
    "password",
    "secret",
    "token",
    "api_key",
    "private_key",
    "file_bytes",
    "raw_resume",
    "raw_description",
)


def _sanitize_for_log(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    # Strip control characters and CR/LF to mitigate log injection
    return re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(value)).strip()


def redact_sensitive_payload(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if payload is None:
        return None

    def _clean(obj: Any) -> Any:
        if isinstance(obj, dict):
            cleaned: dict[str, Any] = {}
            for k, v in obj.items():
                kl = str(k).lower()
                if any(pat in kl for pat in _REDACT_KEY_PATTERNS):
                    cleaned[k] = "[REDACTED]"
                else:
                    cleaned[k] = _clean(v)
            return cleaned
        if isinstance(obj, list):
            return [_clean(item) for item in obj]
        if isinstance(obj, str) and len(obj) > 1000:
            return obj[:1000] + "...[TRUNCATED]"
        return obj

    return _clean(payload)


def compute_event_integrity_hash(
    *,
    institution_id: str,
    sequence_num: int,
    actor_user_id: Optional[str],
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    source_module: str,
    before_state: Optional[dict[str, Any]],
    after_state: Optional[dict[str, Any]],
    reason: Optional[str],
    related_decision_id: Optional[str],
    policy_or_model_version: Optional[str],
    previous_event_hash: str,
) -> str:
    canonical_body = {
        "institution_id": institution_id,
        "sequence_num": sequence_num,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "source_module": source_module,
        "before_state": before_state,
        "after_state": after_state,
        "reason": reason,
        "related_decision_id": related_decision_id,
        "policy_or_model_version": policy_or_model_version,
        "previous_event_hash": previous_event_hash,
    }
    encoded = json.dumps(canonical_body, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def record_governance_event(
    db: Session,
    *,
    institution_id: str,
    actor_user_id: Optional[str],
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    source_module: str,
    reason: Optional[str] = None,
    before_state: Optional[dict[str, Any]] = None,
    after_state: Optional[dict[str, Any]] = None,
    related_decision_id: Optional[str] = None,
    policy_or_model_version: Optional[str] = None,
    request_correlation_id: Optional[str] = None,
    source_record_key: Optional[str] = None,
    auto_commit: bool = True,
) -> GovernanceAuditEvent:
    """Append a tamper-evident hash-chained audit event scoped to the tenant partition."""
    clean_action = _sanitize_for_log(action) or "UNKNOWN_ACTION"
    clean_reason = _sanitize_for_log(reason)
    safe_before = redact_sensitive_payload(before_state)
    safe_after = redact_sensitive_payload(after_state)

    with _AUDIT_CHAIN_LOCK:
        last_evt = (
            db.query(GovernanceAuditEvent)
            .filter(GovernanceAuditEvent.institution_id == institution_id)
            .order_by(GovernanceAuditEvent.sequence_num.desc())
            .first()
        )
        next_seq = (last_evt.sequence_num + 1) if last_evt else 1
        prev_hash = last_evt.integrity_hash if last_evt else ("0" * 64)

        integrity_hash = compute_event_integrity_hash(
            institution_id=institution_id,
            sequence_num=next_seq,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=clean_action,
            entity_type=entity_type,
            entity_id=entity_id,
            source_module=source_module,
            before_state=safe_before,
            after_state=safe_after,
            reason=clean_reason,
            related_decision_id=related_decision_id,
            policy_or_model_version=policy_or_model_version,
            previous_event_hash=prev_hash,
        )

        evt = GovernanceAuditEvent(
            institution_id=institution_id,
            sequence_num=next_seq,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=clean_action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            source_module=source_module,
            request_correlation_id=request_correlation_id,
            source_record_key=source_record_key,
            before_state=safe_before,
            after_state=safe_after,
            reason=clean_reason,
            related_decision_id=related_decision_id,
            policy_or_model_version=policy_or_model_version,
            previous_event_hash=prev_hash,
            integrity_hash=integrity_hash,
        )
        db.add(evt)
        if auto_commit:
            db.commit()
            db.refresh(evt)
        else:
            db.flush()
    return evt


def sync_existing_audit_streams(db: Session, *, institution_id: str) -> int:
    """Mirror un-synced audit events from legacy agent audit tables into the hash chain."""
    with _AUDIT_CHAIN_LOCK:
        return _sync_existing_audit_streams_locked(db, institution_id=institution_id)


def _sync_existing_audit_streams_locked(db: Session, *, institution_id: str) -> int:
    existing_keys = {
        row[0]
        for row in db.query(GovernanceAuditEvent.source_record_key)
        .filter(
            GovernanceAuditEvent.institution_id == institution_id,
            GovernanceAuditEvent.source_record_key.isnot(None),
        )
        .all()
    }

    mirrored = 0
    pending: list[tuple[Any, dict[str, Any]]] = []

    for r in (
        db.query(VerificationAuditLog)
        .filter(VerificationAuditLog.institution_id == institution_id)
        .all()
    ):
        key = f"verification:{r.id}"
        if key not in existing_keys:
            pending.append(
                (
                    r.created_at,
                    dict(
                        actor_user_id=r.actor_user_id,
                        actor_role=r.actor_role,
                        action=r.action,
                        entity_type=r.entity_type,
                        entity_id=r.entity_id,
                        source_module="PROFILE_VERIFICATION",
                        before_state=r.previous_state,
                        after_state=r.new_state,
                        reason=r.reason,
                        source_record_key=key,
                    ),
                )
            )

    for r in (
        db.query(PlacementAuditLog)
        .filter(PlacementAuditLog.institution_id == institution_id)
        .all()
    ):
        key = f"placement:{r.id}"
        if key not in existing_keys:
            pending.append(
                (
                    r.created_at,
                    dict(
                        actor_user_id=r.actor_user_id,
                        actor_role=r.actor_role,
                        action=r.action,
                        entity_type=r.entity_type,
                        entity_id=r.entity_id,
                        source_module="PLACEMENT_DRIVE_AND_RECRUITER",
                        after_state=r.details,
                        source_record_key=key,
                    ),
                )
            )

    for r in (
        db.query(TnpAdminActivityLog)
        .filter(TnpAdminActivityLog.institution_id == institution_id)
        .all()
    ):
        key = f"tnp:{r.id}"
        if key not in existing_keys:
            pending.append(
                (
                    r.created_at,
                    dict(
                        actor_user_id=r.actor_user_id,
                        actor_role=r.actor_role,
                        action=r.action,
                        entity_type=r.entity_type,
                        entity_id=r.entity_id,
                        source_module="TNP_AND_ANALYTICS_GOVERNANCE",
                        before_state=r.previous_value,
                        after_state=r.new_value,
                        reason=r.reason,
                        source_record_key=key,
                    ),
                )
            )

    for r in (
        db.query(AssessmentAuditLog)
        .filter(AssessmentAuditLog.institution_id == institution_id)
        .all()
    ):
        key = f"assessment:{r.id}"
        if key not in existing_keys:
            pending.append(
                (
                    r.created_at,
                    dict(
                        actor_user_id=r.actor_user_id,
                        actor_role=r.actor_role,
                        action=r.action,
                        entity_type="assessment_attempt",
                        entity_id=r.attempt_id or r.id,
                        source_module="ASSESSMENT_AND_INTERVIEW",
                        after_state=r.details,
                        source_record_key=key,
                    ),
                )
            )

    for r in (
        db.query(EligibilityAuditLog)
        .filter(EligibilityAuditLog.institution_id == institution_id)
        .all()
    ):
        key = f"eligibility:{r.id}"
        if key not in existing_keys:
            pending.append(
                (
                    r.created_at,
                    dict(
                        actor_user_id=r.actor_user_id,
                        actor_role=r.actor_role,
                        action=r.action,
                        entity_type="eligibility_evaluation",
                        entity_id=r.evaluation_id or r.drive_id or r.id,
                        source_module="PLACEMENT_ELIGIBILITY",
                        after_state=r.details,
                        source_record_key=key,
                    ),
                )
            )

    # Append strictly in chronological order
    pending.sort(key=lambda item: str(item[0] or ""))
    for _, kwargs in pending:
        record_governance_event(
            db,
            institution_id=institution_id,
            auto_commit=False,
            **kwargs,
        )
        mirrored += 1
    if mirrored:
        db.commit()
    return mirrored


def verify_audit_chain(
    db: Session,
    *,
    institution_id: str,
    checked_by_user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Verify hash-chain continuity, sequence ordering, and integrity hashes for this tenant."""
    events = (
        db.query(GovernanceAuditEvent)
        .filter(GovernanceAuditEvent.institution_id == institution_id)
        .order_by(GovernanceAuditEvent.sequence_num.asc())
        .all()
    )

    if not events:
        chk = GovernanceAuditIntegrityCheck(
            institution_id=institution_id,
            status="EMPTY",
            events_checked=0,
            broken_sequences_json=[],
            summary="No audit events exist in this institution chain yet.",
            checked_by_user_id=checked_by_user_id,
        )
        db.add(chk)
        db.commit()
        db.refresh(chk)
        return serialize_integrity_check(chk)

    broken: list[dict[str, Any]] = []
    expected_seq = 1
    expected_prev_hash = "0" * 64

    for evt in events:
        reasons: list[str] = []
        if evt.sequence_num != expected_seq:
            reasons.append(f"Expected sequence_num={expected_seq}, found {evt.sequence_num} (gap or reorder).")
        if evt.previous_event_hash != expected_prev_hash:
            reasons.append("previous_event_hash mismatch (broken link).")

        recomputed = compute_event_integrity_hash(
            institution_id=evt.institution_id,
            sequence_num=evt.sequence_num,
            actor_user_id=evt.actor_user_id,
            actor_role=evt.actor_role,
            action=evt.action,
            entity_type=evt.entity_type,
            entity_id=evt.entity_id,
            source_module=evt.source_module,
            before_state=evt.before_state,
            after_state=evt.after_state,
            reason=evt.reason,
            related_decision_id=evt.related_decision_id,
            policy_or_model_version=evt.policy_or_model_version,
            previous_event_hash=evt.previous_event_hash,
        )
        if evt.integrity_hash != recomputed:
            reasons.append("integrity_hash mismatch (event content altered).")

        if reasons:
            broken.append(
                {
                    "event_id": evt.id,
                    "sequence_num": evt.sequence_num,
                    "action": evt.action,
                    "reasons": reasons,
                }
            )

        expected_seq = evt.sequence_num + 1
        expected_prev_hash = evt.integrity_hash

    status = "PASSED" if not broken else "TAMPER_DETECTED"
    summary = (
        f"Verified {len(events)} hash-chained audit events with 0 broken links."
        if status == "PASSED"
        else f"TAMPER DETECTED: {len(broken)} of {len(events)} audit events failed integrity verification."
    )

    chk = GovernanceAuditIntegrityCheck(
        institution_id=institution_id,
        status=status,
        events_checked=len(events),
        broken_sequences_json=broken,
        summary=summary,
        checked_by_user_id=checked_by_user_id,
    )
    db.add(chk)
    db.flush()

    if status == "TAMPER_DETECTED":
        db.add(
            GovernanceReviewCase(
                institution_id=institution_id,
                trigger_type="AUDIT_INTEGRITY_FAILURE",
                priority="CRITICAL",
                status="OPEN",
                entity_type="audit_integrity_check",
                entity_id=chk.id,
                submitted_by_user_id=checked_by_user_id or "system",
                title="Critical: Audit Hash-Chain Tampering Detected",
                description=summary,
                evidence_references=broken[:10],
            )
        )

    db.commit()
    db.refresh(chk)
    return serialize_integrity_check(chk)


def serialize_audit_event(evt: GovernanceAuditEvent) -> dict[str, Any]:
    return {
        "id": evt.id,
        "sequence_num": evt.sequence_num,
        "actor_user_id": evt.actor_user_id,
        "actor_role": evt.actor_role,
        "action": evt.action,
        "entity_type": evt.entity_type,
        "entity_id": evt.entity_id,
        "source_module": evt.source_module,
        "request_correlation_id": evt.request_correlation_id,
        "before_state": evt.before_state,
        "after_state": evt.after_state,
        "reason": evt.reason,
        "related_decision_id": evt.related_decision_id,
        "policy_or_model_version": evt.policy_or_model_version,
        "previous_event_hash": evt.previous_event_hash,
        "integrity_hash": evt.integrity_hash,
        "created_at": evt.created_at.isoformat() if evt.created_at else None,
    }


def serialize_integrity_check(chk: GovernanceAuditIntegrityCheck) -> dict[str, Any]:
    return {
        "id": chk.id,
        "status": chk.status,
        "events_checked": chk.events_checked,
        "broken_sequences": chk.broken_sequences_json,
        "summary": chk.summary,
        "checked_by_user_id": chk.checked_by_user_id,
        "checked_at": chk.checked_at.isoformat() if chk.checked_at else None,
        "limitation_note": (
            "SHA-256 hash chaining detects row tampering, deletions, and reordering via verification checks, "
            "not blockchain consensus. Protect against DB-superuser alteration using read-only replicas or external checkpoints."
        ),
    }
