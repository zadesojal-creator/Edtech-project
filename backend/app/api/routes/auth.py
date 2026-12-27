from collections import defaultdict, deque
import threading
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging_config import get_app_logger, request_id_ctx
from app.core.security import (
    bearer_scheme,
    create_access_token,
    create_email_verification_token,
    create_password_reset_token,
    decode_access_token,
    decode_email_verification_token,
    decode_password_reset_unverified_subject,
    get_current_user,
    hash_password,
    revoke_token_jti,
    verify_password,
    verify_password_reset_token,
)
from app.models.entities import Institution, User
from app.models.governance_models import GovernanceAuditEvent
from app.schemas.verification import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from app.services.governance.audit_service import record_governance_event
from app.services.placement.notifications import is_smtp_configured, send_smtp_email
from app.services.scoring import ensure_default_rules_and_thresholds

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = get_app_logger("auth")

# Simple in-memory sliding window rate limiter for password reset requests (5 per 15 min per email)
_RESET_LOCK = threading.Lock()
_RESET_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_RESET_WINDOW_SECONDS = 900
_RESET_MAX_PER_WINDOW = 5


def _allow_reset_request(email_key: str) -> bool:
    now = time.monotonic()
    with _RESET_LOCK:
        dq = _RESET_ATTEMPTS[email_key]
        while dq and (now - dq[0]) > _RESET_WINDOW_SECONDS:
            dq.popleft()
        if len(dq) >= _RESET_MAX_PER_WINDOW:
            return False
        dq.append(now)
        return True


def _audit_auth_event(
    db: Session,
    *,
    institution_id: str | None,
    actor_user_id: str | None,
    actor_role: str,
    action: str,
    entity_id: str,
    reason: str,
    details: dict | None = None,
) -> None:
    if not institution_id:
        return
    try:
        record_governance_event(
            db,
            institution_id=institution_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            entity_type="auth_account",
            entity_id=entity_id,
            source_module="AUTH",
            request_correlation_id=request_id_ctx.get(),
            after_state=details or {},
            reason=reason,
        )
    except Exception:
        logger.warning(
            "Failed to append governance auth audit event",
            extra={"fields": {"event": "auth_audit_write_failed", "action": action}},
        )


def _is_email_verified(db: Session | None, user: User) -> bool:
    if user.is_synthetic_demo or db is None:
        return True
    evt = (
        db.query(GovernanceAuditEvent.id)
        .filter(
            GovernanceAuditEvent.institution_id == user.institution_id,
            GovernanceAuditEvent.entity_id == user.id,
            GovernanceAuditEvent.action == "AUTH_EMAIL_VERIFIED",
        )
        .first()
    )
    return evt is not None


def _send_verification_email(user: User) -> str:
    if not is_smtp_configured():
        return "SKIPPED_NO_PROVIDER"
    settings = get_settings()
    verify_token = create_email_verification_token(user.id, user.email)
    frontend_base = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    verify_link = f"{frontend_base}/?{urlencode({'verify_email_token': verify_token})}"
    ok, _ = send_smtp_email(
        to_email=user.email,
        subject="SkillBridge AI – Verify Your Email Address",
        body_text=(
            f"Hello {user.full_name},\n\n"
            "Welcome to SkillBridge AI! Please verify your email address by clicking this link (valid for 48 hours):\n"
            f"{verify_link}\n\n"
            f"Or use this verification code:\n{verify_token}\n"
        ),
    )
    return "DELIVERED" if ok else "FAILED"


def _serialize_user(user: User, db: Session | None = None) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "institution_id": user.institution_id,
        "institution_name": user.institution.name if user.institution else None,
        "institution_code": user.institution.code if user.institution else None,
        "student_roll_no": user.student_roll_no,
        "department": user.department,
        "graduation_year": user.graduation_year,
        "is_synthetic_demo": user.is_synthetic_demo,
        "email_verified": _is_email_verified(db, user),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    if payload.role != "student":
        logger.warning(
            "Blocked non-student self-registration attempt",
            extra={
                "fields": {
                    "event": "auth_register_blocked",
                    "attempted_role": payload.role,
                    "client_ip": request.client.host if request.client else None,
                }
            },
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Self-registration is restricted to students. Recruiter and T&P Administrator "
                "accounts must be provisioned or invited by an authorized institutional administrator."
            ),
        )
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email is already registered.")

    inst = db.query(Institution).filter(Institution.code == payload.institution_code).first()
    if not inst:
        inst = Institution(
            name=f"{payload.institution_code} Campus",
            code=payload.institution_code,
        )
        db.add(inst)
        db.flush()
        ensure_default_rules_and_thresholds(db, inst.id)

    user = User(
        institution_id=inst.id,
        email=payload.email.lower(),
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        student_roll_no=payload.student_roll_no,
        department=payload.department,
        graduation_year=payload.graduation_year,
        is_synthetic_demo=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    _audit_auth_event(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.id,
        actor_role=user.role,
        action="AUTH_REGISTER_SUCCESS",
        entity_id=user.id,
        reason="Student registered account via self-service.",
        details={"email": user.email, "institution_code": inst.code},
    )
    logger.info(
        "Student registration succeeded",
        extra={
            "fields": {
                "event": "auth_register_success",
                "user_id": user.id,
                "role": user.role,
                "institution_code": inst.code,
                "client_ip": request.client.host if request.client else None,
            }
        },
    )

    verify_delivery = _send_verification_email(user)
    token = create_access_token(user.id, user.role, user.institution_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "email_verification_sent": verify_delivery,
        "user": _serialize_user(user, db),
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    email_norm = payload.email.lower()
    client_ip = request.client.host if request.client else None
    user = db.query(User).filter(User.email == email_norm, User.is_active.is_(True)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        logger.warning(
            "Failed login attempt",
            extra={
                "fields": {
                    "event": "auth_login_failed",
                    "email": email_norm,
                    "client_ip": client_ip,
                    "reason": "INVALID_CREDENTIALS",
                }
            },
        )
        if user:
            _audit_auth_event(
                db,
                institution_id=user.institution_id,
                actor_user_id=user.id,
                actor_role=user.role,
                action="AUTH_LOGIN_FAILED",
                entity_id=user.id,
                reason="Invalid password submitted.",
                details={"email": email_norm, "client_ip": client_ip},
            )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    logger.info(
        "User signed in",
        extra={
            "fields": {
                "event": "auth_login_success",
                "user_id": user.id,
                "role": user.role,
                "institution_id": user.institution_id,
                "client_ip": client_ip,
            }
        },
    )
    _audit_auth_event(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.id,
        actor_role=user.role,
        action="AUTH_LOGIN_SUCCESS",
        entity_id=user.id,
        reason="User authenticated via password.",
        details={"email": email_norm, "client_ip": client_ip},
    )

    token = create_access_token(user.id, user.role, user.institution_id)
    return {"access_token": token, "token_type": "bearer", "user": _serialize_user(user, db)}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    """Send a short-lived, single-use password reset link/token without revealing account existence."""
    email_norm = payload.email.lower().strip()
    client_ip = request.client.host if request.client else None
    generic_msg = (
        "If an active account exists for that email address, a password reset link and code have been sent."
    )

    if not _allow_reset_request(email_norm):
        logger.warning(
            "Password reset rate limit hit",
            extra={"fields": {"event": "auth_password_reset_rate_limited", "email": email_norm, "client_ip": client_ip}},
        )
        return {"status": "ok", "message": generic_msg, "email_delivery": "RATE_LIMITED"}

    user = db.query(User).filter(User.email == email_norm, User.is_active.is_(True)).first()
    if not user:
        logger.info(
            "Password reset requested for unknown email (suppressed)",
            extra={"fields": {"event": "auth_password_reset_unknown_email", "client_ip": client_ip}},
        )
        return {"status": "ok", "message": generic_msg, "email_delivery": "SUPPRESSED"}

    settings = get_settings()
    reset_token = create_password_reset_token(user.id, user.email, user.password_hash)
    frontend_base = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    reset_link = f"{frontend_base}/?{urlencode({'reset_token': reset_token})}"
    expire_mins = max(5, int(settings.PASSWORD_RESET_EXPIRE_MINUTES))

    email_body = (
        f"Hello {user.full_name},\n\n"
        f"We received a request to reset your SkillBridge AI password.\n\n"
        f"Click this link to choose a new password (expires in {expire_mins} minutes):\n"
        f"{reset_link}\n\n"
        f"Or copy and paste this reset code into the Reset Password screen:\n"
        f"{reset_token}\n\n"
        f"If you did not request this, you can safely ignore this email—your password has not changed.\n"
    )

    delivery_status = "SKIPPED_NO_PROVIDER"
    if is_smtp_configured():
        ok, detail = send_smtp_email(
            to_email=user.email,
            subject="SkillBridge AI – Password Reset Request",
            body_text=email_body,
        )
        delivery_status = "DELIVERED" if ok else "FAILED"
        if not ok:
            logger.error(
                "Password reset email delivery failed",
                extra={"fields": {"event": "auth_password_reset_email_failed", "user_id": user.id, "detail": detail}},
            )
    else:
        logger.warning(
            "SMTP not configured; password reset email could not be sent",
            extra={"fields": {"event": "auth_password_reset_no_smtp", "user_id": user.id}},
        )

    logger.info(
        "Password reset requested",
        extra={
            "fields": {
                "event": "auth_password_reset_requested",
                "user_id": user.id,
                "email_delivery": delivery_status,
                "client_ip": client_ip,
            }
        },
    )
    _audit_auth_event(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.id,
        actor_role=user.role,
        action="AUTH_PASSWORD_RESET_REQUESTED",
        entity_id=user.id,
        reason="Password reset link requested via /api/auth/forgot-password.",
        details={"email_delivery": delivery_status, "client_ip": client_ip},
    )

    return {"status": "ok", "message": generic_msg, "email_delivery": delivery_status}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    """Validate single-use password reset token and update user's password hash."""
    client_ip = request.client.host if request.client else None
    user_id = decode_password_reset_unverified_subject(payload.token)
    if not user_id:
        logger.warning(
            "Invalid or expired password reset token",
            extra={"fields": {"event": "auth_password_reset_failed", "reason": "INVALID_OR_EXPIRED", "client_ip": client_ip}},
        )
        raise HTTPException(status_code=400, detail="Reset link or code is invalid or has expired.")

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=400, detail="Reset link or code is invalid or has expired.")

    verified = verify_password_reset_token(payload.token, user.password_hash)
    if not verified:
        logger.warning(
            "Password reset token already used or invalidated",
            extra={
                "fields": {
                    "event": "auth_password_reset_failed",
                    "user_id": user.id,
                    "reason": "TOKEN_INVALIDATED",
                    "client_ip": client_ip,
                }
            },
        )
        _audit_auth_event(
            db,
            institution_id=user.institution_id,
            actor_user_id=user.id,
            actor_role=user.role,
            action="AUTH_PASSWORD_RESET_FAILED",
            entity_id=user.id,
            reason="Reset token was already used or password had changed.",
            details={"client_ip": client_ip},
        )
        raise HTTPException(
            status_code=400,
            detail="This reset link or code has already been used or is no longer valid. Please request a new one.",
        )

    user.password_hash = hash_password(payload.new_password)
    db.commit()

    if is_smtp_configured():
        send_smtp_email(
            to_email=user.email,
            subject="SkillBridge AI – Your Password Was Changed",
            body_text=(
                f"Hello {user.full_name},\n\n"
                "Your SkillBridge AI password was successfully changed.\n"
                "If you did not make this change, contact your T&P administrator immediately.\n"
            ),
        )

    logger.info(
        "Password reset completed",
        extra={
            "fields": {
                "event": "auth_password_reset_completed",
                "user_id": user.id,
                "role": user.role,
                "client_ip": client_ip,
            }
        },
    )
    _audit_auth_event(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.id,
        actor_role=user.role,
        action="AUTH_PASSWORD_RESET_COMPLETED",
        entity_id=user.id,
        reason="User completed password reset using verified single-use token.",
        details={"client_ip": client_ip},
    )

    return {"status": "ok", "message": "Password updated successfully. You can now sign in with your new password."}


@router.post("/logout")
def logout(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    """Revoke the current JWT session server-side."""
    if not credentials or not credentials.credentials:
        return {"status": "ok", "revoked": False}
    try:
        payload = decode_access_token(credentials.credentials)
    except HTTPException:
        return {"status": "ok", "revoked": False}
    revoke_token_jti(payload.get("jti"), payload.get("exp"))
    user_id = payload.get("sub")
    if user_id:
        user = db.query(User).filter(User.id == user_id).first()
        if user:
            _audit_auth_event(
                db,
                institution_id=user.institution_id,
                actor_user_id=user.id,
                actor_role=user.role,
                action="AUTH_LOGOUT",
                entity_id=user.id,
                reason="User signed out; JWT jti revoked server-side.",
                details={"client_ip": request.client.host if request.client else None},
            )
    logger.info(
        "User signed out",
        extra={"fields": {"event": "auth_logout", "user_id": user_id}},
    )
    return {"status": "ok", "revoked": True}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change password for an authenticated user, revoking the old JWT and returning a fresh one."""
    if not verify_password(payload.current_password, current_user.password_hash):
        logger.warning(
            "Failed password change (wrong current password)",
            extra={"fields": {"event": "auth_change_password_failed", "user_id": current_user.id}},
        )
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="New password must differ from current password.")

    current_user.password_hash = hash_password(payload.new_password)
    db.commit()

    if credentials and credentials.credentials:
        try:
            old_p = decode_access_token(credentials.credentials)
            revoke_token_jti(old_p.get("jti"), old_p.get("exp"))
        except HTTPException:
            pass

    if is_smtp_configured():
        send_smtp_email(
            to_email=current_user.email,
            subject="SkillBridge AI – Password Changed",
            body_text=(
                f"Hello {current_user.full_name},\n\n"
                "Your SkillBridge AI password was changed from your account settings.\n"
                "If you did not perform this action, reset your password immediately.\n"
            ),
        )

    _audit_auth_event(
        db,
        institution_id=current_user.institution_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        action="AUTH_PASSWORD_CHANGED",
        entity_id=current_user.id,
        reason="Authenticated user changed password.",
        details={"client_ip": request.client.host if request.client else None},
    )
    new_token = create_access_token(current_user.id, current_user.role, current_user.institution_id)
    return {
        "status": "ok",
        "message": "Password changed successfully.",
        "access_token": new_token,
        "token_type": "bearer",
    }


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, request: Request, db: Session = Depends(get_db)):
    data = decode_email_verification_token(payload.token)
    if not data or not data.get("sub"):
        raise HTTPException(status_code=400, detail="Verification link or code is invalid or expired.")
    user = db.query(User).filter(User.id == data["sub"], User.is_active.is_(True)).first()
    if not user or user.email.lower() != str(data.get("email", "")).lower():
        raise HTTPException(status_code=400, detail="Verification link or code is invalid.")
    if not _is_email_verified(db, user):
        _audit_auth_event(
            db,
            institution_id=user.institution_id,
            actor_user_id=user.id,
            actor_role=user.role,
            action="AUTH_EMAIL_VERIFIED",
            entity_id=user.id,
            reason="User confirmed email ownership via signed verification link.",
            details={"email": user.email, "client_ip": request.client.host if request.client else None},
        )
    logger.info(
        "Email address verified",
        extra={"fields": {"event": "auth_email_verified", "user_id": user.id}},
    )
    return {"status": "ok", "message": "Email verified successfully! You can sign in now."}


@router.post("/resend-verification")
def resend_verification(payload: ResendVerificationRequest, db: Session = Depends(get_db)):
    email_norm = payload.email.lower().strip()
    generic = "If an unverified account exists for that email, a verification link has been sent."
    if not _allow_reset_request(f"verify:{email_norm}"):
        return {"status": "ok", "message": generic, "email_delivery": "RATE_LIMITED"}
    user = db.query(User).filter(User.email == email_norm, User.is_active.is_(True)).first()
    if not user or _is_email_verified(db, user):
        return {"status": "ok", "message": generic, "email_delivery": "SUPPRESSED"}
    status_str = _send_verification_email(user)
    return {"status": "ok", "message": generic, "email_delivery": status_str}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _serialize_user(current_user, db)


@router.get("/demo-accounts")
def list_demo_accounts(db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.ENABLE_DEMO_SEED:
        return {"enabled": False, "accounts": []}
    demos = (
        db.query(User)
        .filter(User.is_synthetic_demo.is_(True), User.is_active.is_(True))
        .order_by(User.role.asc(), User.email.asc())
        .all()
    )
    return {
        "enabled": True,
        "note": "Synthetic demonstration accounts only (password: DemoPass123!). Never represents real students.",
        "accounts": [_serialize_user(u) for u in demos],
    }


@router.get("/institutions")
def list_institutions(db: Session = Depends(get_db)):
    settings = get_settings()
    rows = db.query(Institution).order_by(Institution.name.asc()).all()
    out = []
    for inst in rows:
        if not settings.ENABLE_DEMO_SEED and inst.code.endswith("-DEMO"):
            continue
        out.append({"id": inst.id, "code": inst.code, "name": inst.name})
    return {"institutions": out}
