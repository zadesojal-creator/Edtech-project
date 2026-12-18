from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# 1. credential_issuers
class CredentialIssuer(Base):
    __tablename__ = "credential_issuers"
    __table_args__ = (
        UniqueConstraint("institution_id", name="uq_credential_issuer_inst"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    issuer_did: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    key_id: Mapped[str] = mapped_column(String(300), nullable=False)
    issuer_name: Mapped[str] = mapped_column(String(240), nullable=False)
    issuer_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    public_key_pem: Mapped[str] = mapped_column(Text, nullable=False)
    public_key_multibase: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_private_key: Mapped[str] = mapped_column(Text, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(32), default="Ed25519", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 2. verifiable_credentials
class VerifiableCredentialRecord(Base):
    __tablename__ = "verifiable_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    issuer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credential_issuers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    achievement_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # VERIFIED_SKILL | PLATFORM_VERIFICATION | ASSESSMENT_MASTERY | LEARNING_COMPLETION | PLACEMENT_READINESS
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    source_entity_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    credential_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    signature_b64: Mapped[str] = mapped_column(String(256), nullable=False)
    credential_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="ISSUED", nullable=False, index=True)
    # ISSUED | REVOKED | EXPIRED
    is_public_shareable: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("1"), nullable=False
    )
    issued_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


# 3. credential_verification_logs
class CredentialVerificationLog(Base):
    __tablename__ = "credential_verification_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    credential_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("verifiable_credentials.id", ondelete="SET NULL"), nullable=True, index=True
    )
    institution_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    verifier_role: Mapped[str] = mapped_column(String(32), default="anonymous", nullable=False)
    verifier_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verification_result: Mapped[str] = mapped_column(String(32), nullable=False)
    # VALID | REVOKED | EXPIRED | TAMPERED | NOT_FOUND
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# 4. report_export_records
class ReportExportRecord(Base):
    __tablename__ = "report_export_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    report_category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # STUDENT_READINESS | INSTITUTIONAL_PLACEMENT | DEPARTMENT_ANALYSIS | ACCREDITATION_PACK
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    student_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    filters_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    report_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    evidence_manifest_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="GENERATED", nullable=False)
    generated_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# 5. accreditation_packs
class AccreditationPack(Base):
    __tablename__ = "accreditation_packs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    institution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    framework: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # NAAC | NBA | NIRF | AICTE
    academic_year: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    include_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    criteria_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_index_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    data_gaps_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    summary_metrics_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False, index=True)
    # DRAFT | APPROVED_FOR_FILING | ARCHIVED
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approval_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
