from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Optional
import uuid

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt
from app.models.credentials_models import (
    CredentialIssuer,
    CredentialVerificationLog,
    VerifiableCredentialRecord,
)
from app.models.drive_management_models import PlacementOffer
from app.models.eligibility_models import EligibilityEvaluation
from app.models.entities import StudentPlatformAccount, User
from app.models.learning_models import LearningPath
from app.models.skill_models import Skill, SkillEvidence, StudentSkill
from app.services.credentials.crypto_service import (
    ensure_institution_issuer,
    sign_credential_payload,
    verify_credential_signature,
)
from app.services.governance.audit_service import record_governance_event


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _validate_evidence_and_build_achievement(
    db: Session,
    *,
    institution_id: str,
    student: User,
    achievement_type: str,
    source_entity_id: str,
) -> tuple[str, str, str, dict[str, Any], list[dict[str, Any]]]:
    """Verify source-of-truth evidence exists and meets attestation criteria."""
    if achievement_type == "VERIFIED_SKILL":
        st_sk = (
            db.query(StudentSkill)
            .filter(
                StudentSkill.id == source_entity_id,
                StudentSkill.student_id == student.id,
                StudentSkill.institution_id == institution_id,
                StudentSkill.is_active.is_(True),
            )
            .first()
        )
        if st_sk is None:
            raise HTTPException(status_code=404, detail="StudentSkill record not found for student.")
        if st_sk.evidence_status != "VERIFIED" or st_sk.proficiency_level == "INSUFFICIENT_EVIDENCE":
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Cannot issue VERIFIED_SKILL badge: evidence_status='{st_sk.evidence_status}', "
                    f"proficiency='{st_sk.proficiency_level}'. Only independently verified skills qualify."
                ),
            )
        sk = db.query(Skill).filter(Skill.id == st_sk.skill_id).first()
        sk_name = sk.canonical_name if sk else st_sk.skill_id
        ev_rows = (
            db.query(SkillEvidence)
            .filter(SkillEvidence.student_skill_id == st_sk.id, SkillEvidence.is_revoked.is_(False))
            .all()
        )
        evidence = [
            {
                "id": e.id,
                "type": ["Evidence"],
                "name": e.evidence_source,
                "description": e.evidence_description,
                "genre": e.verification_status,
            }
            for e in ev_rows
        ]
        title = f"Verified Skill: {sk_name} ({st_sk.proficiency_level})"
        desc = f"Attests independently verified {st_sk.proficiency_level} proficiency in {sk_name} (confidence {round(float(st_sk.evidence_confidence or 0.0), 2)})."
        criteria = {
            "narrative": f"Requires verified technical evidence and proficiency evaluation above INSUFFICIENT_EVIDENCE. {st_sk.proficiency_explanation or ''}".strip()
        }
        return title, desc, "student_skill", {"achievementType": "Skill", "criteria": criteria, "result": [{"achievedLevel": st_sk.proficiency_level}]}, evidence

    if achievement_type == "PLATFORM_VERIFICATION":
        acc = (
            db.query(StudentPlatformAccount)
            .filter(
                StudentPlatformAccount.id == source_entity_id,
                StudentPlatformAccount.student_id == student.id,
                StudentPlatformAccount.institution_id == institution_id,
            )
            .first()
        )
        if acc is None:
            raise HTTPException(status_code=404, detail="Platform account not found for student.")
        if acc.verification_status != "VERIFIED":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot issue PLATFORM_VERIFICATION badge: account status is '{acc.verification_status}'.",
            )
        title = f"Verified Developer Profile: {acc.platform.title()}"
        desc = f"Attests verified ownership and technical activity on {acc.platform} (score {acc.verification_score}/100)."
        criteria = {"narrative": f"Verified under rule v{acc.rule_version} with ownership method {acc.ownership_method or 'verified'}."}
        ev = [{"id": acc.normalized_url, "type": ["Evidence"], "name": acc.platform, "narrative": acc.status_explanation or "Verified external profile"}]
        return title, desc, "student_platform_account", {"achievementType": "Competency", "criteria": criteria, "result": [{"value": str(acc.verification_score)}]}, ev

    if achievement_type == "ASSESSMENT_MASTERY":
        att = (
            db.query(AssessmentAttempt)
            .filter(
                AssessmentAttempt.id == source_entity_id,
                AssessmentAttempt.student_id == student.id,
                AssessmentAttempt.institution_id == institution_id,
            )
            .first()
        )
        if att is None:
            raise HTTPException(status_code=404, detail="Assessment attempt not found for student.")
        if att.status != "SUBMITTED" or att.percentage is None or float(att.percentage) < 60.0:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot issue ASSESSMENT_MASTERY badge: requires SUBMITTED status and score >= 60% (actual status='{att.status}', score={att.percentage}).",
            )
        title = f"Assessment Mastery: {att.title}"
        desc = f"Demonstrated {att.percentage:.1f}% score on {att.assessment_type} assessment ({att.difficulty_selected} difficulty)."
        criteria = {"narrative": f"Evaluated via SkillBridge Assessment Agent ({att.scoring_formula or 'rubric scoring'})."}
        ev = [{"id": att.id, "type": ["Evidence"], "name": att.assessment_type, "value": f"{att.total_score}/{att.max_score}"}]
        return title, desc, "assessment_attempt", {"achievementType": "Assessment", "criteria": criteria, "result": [{"value": f"{att.percentage:.1f}%"}]}, ev

    if achievement_type == "LEARNING_COMPLETION":
        lp = (
            db.query(LearningPath)
            .filter(
                LearningPath.id == source_entity_id,
                LearningPath.student_id == student.id,
                LearningPath.institution_id == institution_id,
            )
            .first()
        )
        if lp is None:
            raise HTTPException(status_code=404, detail="Learning path not found for student.")
        if float(lp.overall_progress_pct or 0.0) < 80.0:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot issue LEARNING_COMPLETION badge: roadmap progress is {lp.overall_progress_pct:.1f}% (< 80%).",
            )
        title = f"Learning Roadmap Completion: {lp.target_role}"
        desc = f"Completed {lp.overall_progress_pct:.1f}% of structured learning objectives for {lp.target_role} (roadmap v{lp.current_version})."
        criteria = {"narrative": "Verified completion of prioritized skill objectives and practical exercises."}
        ev = [{"id": lp.id, "type": ["Evidence"], "name": "LearningPath", "value": f"{lp.overall_progress_pct:.1f}%"}]
        return title, desc, "learning_path", {"achievementType": "LearningProgram", "criteria": criteria, "result": [{"value": f"{lp.overall_progress_pct:.1f}%"}]}, ev

    if achievement_type == "PLACEMENT_READINESS":
        offer = (
            db.query(PlacementOffer)
            .filter(
                PlacementOffer.id == source_entity_id,
                PlacementOffer.student_id == student.id,
                PlacementOffer.institution_id == institution_id,
                PlacementOffer.offer_status.in_(["RELEASED", "ACCEPTED"]),
            )
            .first()
        )
        elig = (
            db.query(EligibilityEvaluation)
            .filter(
                EligibilityEvaluation.id == source_entity_id,
                EligibilityEvaluation.student_id == student.id,
                EligibilityEvaluation.institution_id == institution_id,
                EligibilityEvaluation.status == "ELIGIBLE",
            )
            .first()
        )
        if offer is not None:
            title = f"Placement Achievement: {offer.role_title}"
            desc = f"Earned verified placement offer ({offer.offer_status}) for {offer.role_title} via {offer.company_name}."
            ev = [{"id": offer.id, "type": ["Evidence"], "name": "PlacementOffer", "value": offer.offer_status}]
            return title, desc, "placement_offer", {"achievementType": "Achievement", "criteria": {"narrative": "Verified placement drive offer record."}, "result": [{"value": offer.offer_status}]}, ev
        if elig is not None:
            title = "Verified Placement Drive Eligibility"
            desc = f"Confirmed ELIGIBLE under rule-set v{elig.rule_set_version} ({elig.passed_count} passed criteria)."
            ev = [{"id": elig.id, "type": ["Evidence"], "name": "EligibilityEvaluation", "value": elig.status}]
            return title, desc, "eligibility_evaluation", {"achievementType": "Certificate", "criteria": {"narrative": elig.summary_explanation}, "result": [{"value": elig.status}]}, ev
        raise HTTPException(
            status_code=400,
            detail="Cannot issue PLACEMENT_READINESS credential: requires a released/accepted offer or ELIGIBLE evaluation.",
        )

    raise HTTPException(status_code=400, detail=f"Unsupported achievement_type '{achievement_type}'.")


def issue_verifiable_credential(
    db: Session,
    *,
    institution_id: str,
    actor_admin: User,
    student_id: str,
    achievement_type: str,
    source_entity_id: str,
    expires_at: Optional[datetime] = None,
    is_public_shareable: bool = True,
) -> dict[str, Any]:
    student = (
        db.query(User)
        .filter(
            User.id == student_id,
            User.institution_id == institution_id,
            User.role == "student",
        )
        .first()
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Student not found in this institution.")

    existing = (
        db.query(VerifiableCredentialRecord)
        .filter(
            VerifiableCredentialRecord.institution_id == institution_id,
            VerifiableCredentialRecord.student_id == student.id,
            VerifiableCredentialRecord.achievement_type == achievement_type,
            VerifiableCredentialRecord.source_entity_id == source_entity_id,
            VerifiableCredentialRecord.status == "ISSUED",
        )
        .first()
    )
    if existing is not None:
        return serialize_credential(existing, student=student)

    title, desc, src_type, ach_meta, evidence = _validate_evidence_and_build_achievement(
        db,
        institution_id=institution_id,
        student=student,
        achievement_type=achievement_type,
        source_entity_id=source_entity_id,
    )

    issuer = ensure_institution_issuer(db, institution_id)
    cred_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    valid_from = now.replace(microsecond=0).isoformat()
    valid_until = expires_at.replace(microsecond=0).isoformat() if expires_at else None

    vc_urn = f"urn:uuid:{cred_id}"
    ach_urn = f"urn:skillbridge:achievement:{achievement_type.lower()}:{source_entity_id}"

    payload_no_proof: dict[str, Any] = {
        "@context": [
            "https://www.w3.org/ns/credentials/v2",
            "https://purl.imsglobal.org/spec/ob/v3p0/context-3.0.3.json",
        ],
        "id": vc_urn,
        "type": ["VerifiableCredential", "OpenBadgeCredential"],
        "issuer": {
            "id": issuer.issuer_did,
            "type": ["Profile"],
            "name": issuer.issuer_name,
            "url": issuer.issuer_url,
        },
        "validFrom": valid_from,
        "name": title,
        "credentialSubject": {
            "id": f"urn:skillbridge:student:{student.id}",
            "type": ["AchievementSubject"],
            "name": student.full_name,
            "achievement": {
                "id": ach_urn,
                "type": ["Achievement"],
                "achievementType": ach_meta["achievementType"],
                "name": title,
                "description": desc,
                "criteria": ach_meta["criteria"],
            },
            "result": ach_meta["result"],
        },
        "evidence": evidence,
    }
    if valid_until:
        payload_no_proof["validUntil"] = valid_until

    sig_b64, cred_hash = sign_credential_payload(issuer, payload_no_proof)
    full_vc = {
        **payload_no_proof,
        "proof": {
            "type": "DataIntegrityProof",
            "cryptosuite": "eddsa-jcs-2022",
            "created": valid_from,
            "verificationMethod": issuer.key_id,
            "proofPurpose": "assertionMethod",
            "proofValue": sig_b64,
        },
    }

    rec = VerifiableCredentialRecord(
        id=cred_id,
        institution_id=institution_id,
        issuer_id=issuer.id,
        student_id=student.id,
        achievement_type=achievement_type,
        title=title,
        description=desc,
        source_entity_type=src_type,
        source_entity_id=source_entity_id,
        credential_json=full_vc,
        signature_b64=sig_b64,
        credential_hash=cred_hash,
        status="ISSUED",
        is_public_shareable=is_public_shareable,
        issued_by_user_id=actor_admin.id,
        issued_at=now,
        expires_at=expires_at,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="ISSUED_VERIFIABLE_CREDENTIAL",
        entity_type="verifiable_credential",
        entity_id=rec.id,
        source_module="REPORTS_AND_CREDENTIALS",
        after_state={
            "achievement_type": achievement_type,
            "student_id": student.id,
            "credential_hash": cred_hash,
            "issuer_did": issuer.issuer_did,
        },
        policy_or_model_version="ob3-w3c-vc-v2",
    )
    return serialize_credential(rec, student=student)


def revoke_credential(
    db: Session,
    *,
    institution_id: str,
    credential_id: str,
    actor_admin: User,
    reason: str,
) -> dict[str, Any]:
    rec = (
        db.query(VerifiableCredentialRecord)
        .filter(
            VerifiableCredentialRecord.id == credential_id,
            VerifiableCredentialRecord.institution_id == institution_id,
        )
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Verifiable credential not found.")
    if rec.status == "REVOKED":
        stu = db.query(User).filter(User.id == rec.student_id).first()
        return serialize_credential(rec, student=stu)

    prev = rec.status
    rec.status = "REVOKED"
    rec.revoked_at = datetime.now(timezone.utc)
    rec.revoked_by_user_id = actor_admin.id
    rec.revocation_reason = reason.strip()
    db.commit()
    db.refresh(rec)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="REVOKED_VERIFIABLE_CREDENTIAL",
        entity_type="verifiable_credential",
        entity_id=rec.id,
        source_module="REPORTS_AND_CREDENTIALS",
        before_state={"status": prev},
        after_state={"status": "REVOKED"},
        reason=reason,
    )
    stu = db.query(User).filter(User.id == rec.student_id).first()
    return serialize_credential(rec, student=stu)


def verify_credential_by_id(
    db: Session,
    *,
    credential_id: str,
    verifier_role: str = "anonymous",
    verifier_user_id: Optional[str] = None,
) -> dict[str, Any]:
    rec = (
        db.query(VerifiableCredentialRecord)
        .filter(VerifiableCredentialRecord.id == credential_id)
        .first()
    )
    if rec is None:
        db.add(
            CredentialVerificationLog(
                credential_id=None,
                verifier_role=verifier_role,
                verifier_user_id=verifier_user_id,
                verification_result="NOT_FOUND",
                details=f"Credential {credential_id} not found.",
            )
        )
        db.commit()
        raise HTTPException(status_code=404, detail="Verifiable credential not found.")

    issuer = db.query(CredentialIssuer).filter(CredentialIssuer.id == rec.issuer_id).first()
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    exp_naive = _naive_utc(rec.expires_at)

    sig_valid = bool(issuer and verify_credential_signature(issuer.public_key_pem, rec.credential_json))

    if not sig_valid:
        result = "TAMPERED"
        detail = "Ed25519 cryptographic signature mismatch against issuer public key."
    elif rec.status == "REVOKED":
        result = "REVOKED"
        detail = f"Credential was revoked on {rec.revoked_at.isoformat() if rec.revoked_at else 'unknown date'}: {rec.revocation_reason or 'Revoked by issuer'}."
    elif exp_naive and exp_naive < now_naive:
        result = "EXPIRED"
        detail = f"Credential expired on {rec.expires_at.isoformat() if rec.expires_at else ''}."
    else:
        result = "VALID"
        detail = f"Ed25519 DataIntegrityProof verified cleanly against {issuer.issuer_did if issuer else 'issuer'}."

    db.add(
        CredentialVerificationLog(
            credential_id=rec.id,
            institution_id=rec.institution_id,
            verifier_role=verifier_role,
            verifier_user_id=verifier_user_id,
            verification_result=result,
            details=detail,
        )
    )
    db.commit()

    # Privacy-preserving public verification output (never leaks internal/sensitive PII)
    return {
        "credential_id": rec.id,
        "verification_status": result,
        "signature_valid": sig_valid,
        "details": detail,
        "title": rec.title,
        "achievement_type": rec.achievement_type,
        "issuer_name": issuer.issuer_name if issuer else None,
        "issuer_did": issuer.issuer_did if issuer else None,
        "issued_at": rec.issued_at.isoformat() if rec.issued_at else None,
        "expires_at": rec.expires_at.isoformat() if rec.expires_at else None,
        "revoked_at": rec.revoked_at.isoformat() if rec.revoked_at else None,
        "credential_hash": rec.credential_hash,
    }


def verify_submitted_vc_payload(
    db: Session,
    *,
    credential_json: dict[str, Any],
    verifier_role: str = "anonymous",
    verifier_user_id: Optional[str] = None,
) -> dict[str, Any]:
    issuer_block = credential_json.get("issuer")
    issuer_did = issuer_block.get("id") if isinstance(issuer_block, dict) else str(issuer_block or "")
    issuer = (
        db.query(CredentialIssuer)
        .filter(CredentialIssuer.issuer_did == issuer_did)
        .first()
    )
    if issuer is None:
        return {
            "verification_status": "UNTRUSTED_OR_UNKNOWN_ISSUER",
            "signature_valid": False,
            "details": f"Issuer DID '{issuer_did}' is not registered on this SkillBridge AI instance.",
        }

    sig_valid = verify_credential_signature(issuer.public_key_pem, credential_json)
    vc_id_raw = str(credential_json.get("id") or "")
    uuid_part = vc_id_raw.replace("urn:uuid:", "")
    rec = (
        db.query(VerifiableCredentialRecord)
        .filter(VerifiableCredentialRecord.id == uuid_part)
        .first()
    )

    if not sig_valid:
        status_str = "TAMPERED"
        detail = "Cryptographic Ed25519 signature verification failed — payload was altered or forged."
    elif rec and rec.status == "REVOKED":
        status_str = "REVOKED"
        detail = f"Signature is authentic, but credential status is REVOKED ({rec.revocation_reason})."
    elif rec and rec.expires_at and _naive_utc(rec.expires_at) < datetime.now(timezone.utc).replace(tzinfo=None):
        status_str = "EXPIRED"
        detail = "Credential signature is authentic, but validity window has expired."
    else:
        status_str = "VALID"
        detail = f"Valid Open Badges 3.0 / W3C Verifiable Credential signed by {issuer.issuer_name} ({issuer.issuer_did})."

    db.add(
        CredentialVerificationLog(
            credential_id=rec.id if rec else None,
            institution_id=issuer.institution_id,
            verifier_role=verifier_role,
            verifier_user_id=verifier_user_id,
            verification_result=status_str,
            details=detail,
        )
    )
    db.commit()
    return {
        "credential_id": rec.id if rec else uuid_part,
        "verification_status": status_str,
        "signature_valid": sig_valid,
        "issuer_did": issuer.issuer_did,
        "issuer_name": issuer.issuer_name,
        "details": detail,
    }


def serialize_credential(
    rec: VerifiableCredentialRecord,
    student: Optional[User] = None,
) -> dict[str, Any]:
    return {
        "id": rec.id,
        "student_id": rec.student_id,
        "student_name": student.full_name if student else None,
        "student_department": student.department if student else None,
        "achievement_type": rec.achievement_type,
        "title": rec.title,
        "description": rec.description,
        "source_entity_type": rec.source_entity_type,
        "source_entity_id": rec.source_entity_id,
        "status": rec.status,
        "is_public_shareable": rec.is_public_shareable,
        "credential_hash": rec.credential_hash,
        "verification_url": f"/api/credentials/verify/{rec.id}",
        "issued_at": rec.issued_at.isoformat() if rec.issued_at else None,
        "expires_at": rec.expires_at.isoformat() if rec.expires_at else None,
        "revoked_at": rec.revoked_at.isoformat() if rec.revoked_at else None,
        "revocation_reason": rec.revocation_reason,
        "credential_json": rec.credential_json,
    }


def render_credential_certificate_pdf(
    rec: VerifiableCredentialRecord,
    student: Optional[User],
    issuer: Optional[CredentialIssuer],
) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("CertTitle", parent=styles["Heading1"], fontSize=22, textColor=colors.HexColor("#0f172a"), spaceAfter=10)
    sub_st = ParagraphStyle("CertSub", parent=styles["Heading2"], fontSize=14, textColor=colors.HexColor("#0369a1"), spaceAfter=8)
    body = ParagraphStyle("CertBody", parent=styles["BodyText"], fontSize=10.5, leading=15, textColor=colors.HexColor("#1e293b"))

    story = [
        Paragraph("SkillBridge AI — Verified Open Badges 3.0 Credential Certificate", title_st),
        Paragraph(rec.title, sub_st),
        Paragraph(
            f"<b>Awarded To:</b> {student.full_name if student else rec.student_id} "
            f"({student.department or 'N/A'} | Batch {student.graduation_year or 'N/A'})",
            body,
        ),
        Spacer(1, 6),
        Paragraph(rec.description, body),
        Spacer(1, 10),
    ]
    tbl = Table(
        [
            ["Issuer Name", issuer.issuer_name if issuer else "SkillBridge Institution"],
            ["Issuer DID", issuer.issuer_did if issuer else "N/A"],
            ["Cryptographic Suite", "Ed25519 (eddsa-jcs-2022) W3C VC v2"],
            ["Credential ID", rec.id],
            ["Credential Hash (SHA-256)", rec.credential_hash],
            ["Status", f"{rec.status} (Issued {rec.issued_at.strftime('%Y-%m-%d') if rec.issued_at else ''})"],
            ["Verification Endpoint", f"/api/credentials/verify/{rec.id}"],
        ],
        colWidths=[55 * mm, 190 * mm],
    )
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()
