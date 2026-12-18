from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.entities import Institution, User
from app.schemas.verification import LoginRequest, RegisterRequest
from app.services.scoring import ensure_default_rules_and_thresholds

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _serialize_user(user: User) -> dict:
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
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    if payload.role != "student":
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

    token = create_access_token(user.id, user.role, user.institution_id)
    return {"access_token": token, "token_type": "bearer", "user": _serialize_user(user)}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower(), User.is_active.is_(True)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = create_access_token(user.id, user.role, user.institution_id)
    return {"access_token": token, "token_type": "bearer", "user": _serialize_user(user)}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return _serialize_user(current_user)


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
