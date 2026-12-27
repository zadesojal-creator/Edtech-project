from datetime import datetime, timedelta, timezone
import hashlib
import threading
import time
from typing import Callable, Iterable
import uuid
import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db

settings = get_settings()
bearer_scheme = HTTPBearer(auto_error=False)

# Thread-safe in-memory revoked JWT ID (jti) blocklist with expiry pruning
_REVOKED_JTIS_LOCK = threading.Lock()
_REVOKED_JTIS: dict[str, float] = {}


def revoke_token_jti(jti: str | None, exp_timestamp: int | float | None = None) -> None:
    if not jti:
        return
    now = time.time()
    expiry = float(exp_timestamp) if exp_timestamp else (now + 86400.0)
    with _REVOKED_JTIS_LOCK:
        # Prune expired entries opportunistically
        expired = [k for k, v in _REVOKED_JTIS.items() if v <= now]
        for k in expired:
            _REVOKED_JTIS.pop(k, None)
        _REVOKED_JTIS[jti] = expiry


def is_jti_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    now = time.time()
    with _REVOKED_JTIS_LOCK:
        exp = _REVOKED_JTIS.get(jti)
        if exp is None:
            return False
        if exp <= now:
            _REVOKED_JTIS.pop(jti, None)
            return False
        return True


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_access_token(
    subject: str,
    role: str,
    institution_id: str,
    expires_minutes: int | None = None,
) -> str:
    active_settings = get_settings()
    expire_delta = timedelta(minutes=expires_minutes or active_settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "institution_id": institution_id,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + expire_delta).timestamp()),
    }
    return jwt.encode(payload, active_settings.JWT_SECRET_KEY, algorithm=active_settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    active_settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.JWT_SECRET_KEY,
            algorithms=[active_settings.JWT_ALGORITHM],
        )
        if payload.get("typ") in {"password_reset", "email_verification"}:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This token cannot be used for API authentication.",
            )
        if is_jti_revoked(payload.get("jti")):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been signed out. Please sign in again.",
            )
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


def create_email_verification_token(user_id: str, email: str) -> str:
    active_settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email.lower(),
        "typ": "email_verification",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=48)).timestamp()),
    }
    return jwt.encode(payload, active_settings.JWT_SECRET_KEY, algorithm=active_settings.JWT_ALGORITHM)


def decode_email_verification_token(token: str) -> dict | None:
    active_settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.JWT_SECRET_KEY,
            algorithms=[active_settings.JWT_ALGORITHM],
        )
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "email_verification":
        return None
    return payload


def _password_fingerprint(password_hash: str) -> str:
    return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:24]


def create_password_reset_token(user_id: str, email: str, password_hash: str) -> str:
    """Create a short-lived, single-use signed reset token bound to current password hash."""
    active_settings = get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=max(5, int(active_settings.PASSWORD_RESET_EXPIRE_MINUTES)))
    payload = {
        "sub": user_id,
        "email": email.lower(),
        "typ": "password_reset",
        "pfp": _password_fingerprint(password_hash),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, active_settings.JWT_SECRET_KEY, algorithm=active_settings.JWT_ALGORITHM)


def verify_password_reset_token(token: str, current_password_hash: str) -> dict | None:
    """Verify token signature, expiry, type, and that the password hasn't changed since issuance."""
    active_settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.JWT_SECRET_KEY,
            algorithms=[active_settings.JWT_ALGORITHM],
        )
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "password_reset":
        return None
    if payload.get("pfp") != _password_fingerprint(current_password_hash):
        return None
    return payload


def decode_password_reset_unverified_subject(token: str) -> str | None:
    """Verify signature & expiry first, then return user id for DB lookup."""
    active_settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.JWT_SECRET_KEY,
            algorithms=[active_settings.JWT_ALGORITHM],
        )
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "password_reset":
        return None
    sub = payload.get("sub")
    return str(sub) if sub else None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    from app.models.entities import User

    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token subject.",
        )
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )
    return user


def require_roles(*allowed_roles: str) -> Callable:
    allowed = set(allowed_roles)

    def _dependency(current_user=Depends(get_current_user)):
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access restricted. Required role: {', '.join(sorted(allowed))}.",
            )
        return current_user

    return _dependency


def enforce_tenant_isolation(actor_institution_id: str, target_institution_id: str) -> None:
    if actor_institution_id != target_institution_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant isolation violation: cross-institution access is not permitted.",
        )
