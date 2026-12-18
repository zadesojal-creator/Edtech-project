from __future__ import annotations

import base64
import hashlib
import json
import threading
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.credentials_models import CredentialIssuer
from app.models.entities import Institution

_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_ISSUER_LOCK = threading.Lock()


def _base58_encode(data: bytes) -> str:
    num = int.from_bytes(data, "big")
    chars: list[str] = []
    while num > 0:
        num, rem = divmod(num, 58)
        chars.append(_BASE58_ALPHABET[rem])
    leading_zeros = 0
    for b in data:
        if b == 0:
            leading_zeros += 1
        else:
            break
    return ("1" * leading_zeros) + "".join(reversed(chars))


def _fernet_cipher() -> Fernet:
    settings = get_settings()
    digest = hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize payload deterministically without the mutable proof envelope."""
    clean = {k: v for k, v in payload.items() if k != "proof"}
    return json.dumps(clean, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def canonical_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def ensure_institution_issuer(db: Session, institution_id: str) -> CredentialIssuer:
    """Retrieve or generate a persistent Ed25519 DID issuer for the tenant."""
    with _ISSUER_LOCK:
        existing = (
            db.query(CredentialIssuer)
            .filter(CredentialIssuer.institution_id == institution_id)
            .first()
        )
        if existing is not None:
            return existing

        inst = db.query(Institution).filter(Institution.id == institution_id).first()
        inst_name = inst.name if inst else f"SkillBridge Institution ({institution_id})"
        inst_domain = (inst.domain if inst and inst.domain else "skillbridge.local").strip()

        priv = Ed25519PrivateKey.generate()
        pub = priv.public_key()
        raw_pub = pub.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        # Multicodec Ed25519 public key prefix (0xed 0x01) encoded as W3C did:key
        multibase = "z" + _base58_encode(b"\xed\x01" + raw_pub)
        issuer_did = f"did:key:{multibase}"
        key_id = f"{issuer_did}#{multibase}"

        pub_pem = pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8")
        priv_pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        encrypted_priv = _fernet_cipher().encrypt(priv_pem).decode("utf-8")

        issuer = CredentialIssuer(
            institution_id=institution_id,
            issuer_did=issuer_did,
            key_id=key_id,
            issuer_name=inst_name,
            issuer_url=f"https://{inst_domain}",
            public_key_pem=pub_pem,
            public_key_multibase=multibase,
            encrypted_private_key=encrypted_priv,
            algorithm="Ed25519",
            is_active=True,
        )
        db.add(issuer)
        db.commit()
        db.refresh(issuer)
        return issuer


def sign_credential_payload(issuer: CredentialIssuer, payload_without_proof: dict[str, Any]) -> tuple[str, str]:
    """Sign canonical JSON bytes with the institution's encrypted Ed25519 private key."""
    priv_pem = _fernet_cipher().decrypt(issuer.encrypted_private_key.encode("utf-8"))
    priv = serialization.load_pem_private_key(priv_pem, password=None)
    assert isinstance(priv, Ed25519PrivateKey)
    canon = canonical_json_bytes(payload_without_proof)
    sig_bytes = priv.sign(canon)
    sig_b64 = base64.urlsafe_b64encode(sig_bytes).decode("ascii")
    cred_hash = hashlib.sha256(canon).hexdigest()
    return sig_b64, cred_hash


def verify_credential_signature(public_key_pem: str, full_vc_json: dict[str, Any]) -> bool:
    """Verify Ed25519 signature inside `proof.proofValue` against canonical credential payload."""
    try:
        proof = full_vc_json.get("proof")
        if not isinstance(proof, dict):
            return False
        proof_val = proof.get("proofValue")
        if not isinstance(proof_val, str) or not proof_val:
            return False
        sig_bytes = base64.urlsafe_b64decode(proof_val.encode("ascii"))
        pub = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
        if not isinstance(pub, Ed25519PublicKey):
            return False
        pub.verify(sig_bytes, canonical_json_bytes(full_vc_json))
        return True
    except Exception:
        return False


def serialize_public_issuer(issuer: CredentialIssuer) -> dict[str, Any]:
    return {
        "id": issuer.id,
        "institution_id": issuer.institution_id,
        "issuer_did": issuer.issuer_did,
        "key_id": issuer.key_id,
        "issuer_name": issuer.issuer_name,
        "issuer_url": issuer.issuer_url,
        "algorithm": issuer.algorithm,
        "public_key_pem": issuer.public_key_pem,
        "public_key_multibase": issuer.public_key_multibase,
        "is_active": issuer.is_active,
        "created_at": issuer.created_at.isoformat() if issuer.created_at else None,
    }
