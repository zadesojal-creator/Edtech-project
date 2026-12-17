"""Company & Recruiter Management with Strict Company-Level Access Control."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.drive_management_models import (
    CompanyContact,
    CompanyRecruiterMembership,
    PlacementAuditLog,
    RecruiterAccount,
)
from app.models.eligibility_models import PlacementDrive
from app.models.entities import User
from app.models.gap_models import Company
from app.services.skills.project_analyzer import sanitize_optional_url


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def assert_recruiter_company_access(
    db: Session,
    user: User,
    company_id: str | None,
    required_perm: str | None = None,
) -> None:
    """
    Enforce company-level recruiter isolation:
    - tnp_admin has institution-wide authority (checked separately via enforce_tenant_isolation).
    - recruiter MUST hold an active CompanyRecruiterMembership for `company_id`
      and an active RecruiterAccount, plus any requested fine-grained permission.
    """
    if user.role == "tnp_admin":
        return
    if user.role != "recruiter":
        raise PermissionError("Role is not authorized for placement company management.")
    if not company_id:
        raise PermissionError("Drive is not linked to a verified company assigned to your recruiter account.")

    acc = db.query(RecruiterAccount).filter(RecruiterAccount.user_id == user.id).first()
    if acc and not acc.is_active:
        raise PermissionError("Your recruiter account is deactivated.")

    membership = (
        db.query(CompanyRecruiterMembership)
        .filter(
            CompanyRecruiterMembership.company_id == company_id,
            CompanyRecruiterMembership.user_id == user.id,
            CompanyRecruiterMembership.institution_id == user.institution_id,
            CompanyRecruiterMembership.is_active.is_(True),
        )
        .first()
    )
    if not membership:
        raise PermissionError("Access denied: recruiter is not authorized for this company.")
    if required_perm and not getattr(membership, required_perm, False):
        raise PermissionError(f"Access denied: missing permission '{required_perm}' for this company.")


def create_company(
    db: Session,
    admin: User,
    *,
    name: str,
    industry: str | None = None,
    website_url: str | None = None,
    careers_url: str | None = None,
    description: str | None = None,
    location: str | None = None,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    contacts: list[dict[str, Any]] | None = None,
) -> Company:
    clean_name = name.strip()
    existing = (
        db.query(Company)
        .filter(
            Company.institution_id == admin.institution_id,
            Company.name.ilike(clean_name),
        )
        .first()
    )
    if existing:
        raise ValueError(f"Company '{clean_name}' already exists for your institution.")

    clean_web = sanitize_optional_url(website_url) if website_url else None
    clean_careers = sanitize_optional_url(careers_url) if careers_url else None

    comp = Company(
        institution_id=admin.institution_id,
        name=clean_name,
        industry=industry.strip() if industry else None,
        website_url=clean_web,
        careers_url=clean_careers,
        description=description.strip() if description else None,
        location=location.strip() if location else None,
        contact_email=contact_email.strip() if contact_email else None,
        contact_phone=contact_phone.strip() if contact_phone else None,
        verification_status="PENDING",
        is_active=True,
    )
    db.add(comp)
    db.flush()

    for c in (contacts or []):
        db.add(
            CompanyContact(
                company_id=comp.id,
                name=str(c["name"]).strip(),
                email=str(c["email"]).strip(),
                phone=str(c.get("phone") or "").strip() or None,
                designation=str(c.get("designation") or "").strip() or None,
                is_primary=bool(c.get("is_primary", False)),
            )
        )

    db.add(
        PlacementAuditLog(
            institution_id=admin.institution_id,
            entity_type="Company",
            entity_id=comp.id,
            actor_user_id=admin.id,
            actor_role=admin.role,
            action="COMPANY_CREATED",
            details={"name": comp.name, "industry": comp.industry},
        )
    )
    db.commit()
    db.refresh(comp)
    return comp


def verify_or_toggle_company(
    db: Session,
    admin: User,
    comp: Company,
    *,
    verification_status: str | None = None,
    is_active: bool | None = None,
) -> Company:
    if verification_status is not None:
        st = verification_status.strip().upper()
        if st not in {"PENDING", "VERIFIED", "REJECTED"}:
            raise ValueError("verification_status must be PENDING, VERIFIED, or REJECTED.")
        comp.verification_status = st
        if st == "VERIFIED":
            comp.verified_by_user_id = admin.id
            comp.verified_at = _utcnow()
    if is_active is not None:
        comp.is_active = bool(is_active)

    db.add(
        PlacementAuditLog(
            institution_id=comp.institution_id,
            entity_type="Company",
            entity_id=comp.id,
            actor_user_id=admin.id,
            actor_role=admin.role,
            action="COMPANY_UPDATED",
            details={"verification_status": comp.verification_status, "is_active": comp.is_active},
        )
    )
    db.commit()
    db.refresh(comp)
    return comp


def invite_recruiter_for_company(
    db: Session,
    admin: User,
    *,
    email: str,
    full_name: str,
    password: str,
    company_id: str,
    title: str | None = None,
    phone: str | None = None,
    role_in_company: str = "RECRUITER",
    can_manage_drives: bool = True,
    can_shortlist: bool = True,
    can_schedule_interviews: bool = True,
    can_release_offers: bool = True,
) -> dict[str, Any]:
    comp = db.query(Company).filter(Company.id == company_id).first()
    if not comp or comp.institution_id != admin.institution_id:
        raise LookupError("Company not found in your institution.")

    norm_email = email.strip().lower()
    user = db.query(User).filter(User.email == norm_email).first()
    if user:
        if user.institution_id != admin.institution_id or user.role != "recruiter":
            raise ValueError("Email already belongs to a non-recruiter or different-institution user.")
    else:
        user = User(
            institution_id=admin.institution_id,
            email=norm_email,
            full_name=full_name.strip(),
            password_hash=hash_password(password),
            role="recruiter",
            is_synthetic_demo=False,
            is_active=True,
        )
        db.add(user)
        db.flush()

    acc = db.query(RecruiterAccount).filter(RecruiterAccount.user_id == user.id).first()
    if not acc:
        acc = RecruiterAccount(
            institution_id=admin.institution_id,
            user_id=user.id,
            invited_by_user_id=admin.id,
            invitation_status="ACTIVE",
            title=title,
            phone=phone,
            is_active=True,
        )
        db.add(acc)
        db.flush()

    membership = (
        db.query(CompanyRecruiterMembership)
        .filter(
            CompanyRecruiterMembership.company_id == comp.id,
            CompanyRecruiterMembership.user_id == user.id,
        )
        .first()
    )
    if not membership:
        membership = CompanyRecruiterMembership(
            institution_id=admin.institution_id,
            company_id=comp.id,
            user_id=user.id,
            role_in_company=role_in_company.upper(),
            can_manage_drives=can_manage_drives,
            can_shortlist=can_shortlist,
            can_schedule_interviews=can_schedule_interviews,
            can_release_offers=can_release_offers,
            is_active=True,
        )
        db.add(membership)
    else:
        membership.role_in_company = role_in_company.upper()
        membership.can_manage_drives = can_manage_drives
        membership.can_shortlist = can_shortlist
        membership.can_schedule_interviews = can_schedule_interviews
        membership.can_release_offers = can_release_offers
        membership.is_active = True

    db.add(
        PlacementAuditLog(
            institution_id=admin.institution_id,
            entity_type="RecruiterAccount",
            entity_id=user.id,
            actor_user_id=admin.id,
            actor_role=admin.role,
            action="RECRUITER_ASSIGNED",
            details={"company_id": comp.id, "company_name": comp.name, "email": user.email},
        )
    )
    db.commit()
    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "company_id": comp.id,
        "company_name": comp.name,
        "membership_id": membership.id,
        "permissions": {
            "can_manage_drives": membership.can_manage_drives,
            "can_shortlist": membership.can_shortlist,
            "can_schedule_interviews": membership.can_schedule_interviews,
            "can_release_offers": membership.can_release_offers,
        },
        "is_active": acc.is_active and membership.is_active,
    }


def serialize_company_detail(db: Session, comp: Company) -> dict[str, Any]:
    contacts = db.query(CompanyContact).filter(CompanyContact.company_id == comp.id).all()
    memberships = (
        db.query(CompanyRecruiterMembership, User)
        .join(User, User.id == CompanyRecruiterMembership.user_id)
        .filter(CompanyRecruiterMembership.company_id == comp.id)
        .all()
    )
    drives = (
        db.query(PlacementDrive)
        .filter(
            (PlacementDrive.company_id == comp.id)
            | ((PlacementDrive.institution_id == comp.institution_id) & (PlacementDrive.company_name == comp.name))
        )
        .order_by(PlacementDrive.created_at.desc())
        .all()
    )
    return {
        "id": comp.id,
        "name": comp.name,
        "industry": comp.industry,
        "website_url": comp.website_url,
        "careers_url": comp.careers_url,
        "description": comp.description,
        "location": comp.location,
        "contact_email": comp.contact_email,
        "contact_phone": comp.contact_phone,
        "verification_status": comp.verification_status,
        "is_active": comp.is_active,
        "created_at": comp.created_at.isoformat() if comp.created_at else None,
        "contacts": [
            {
                "id": c.id,
                "name": c.name,
                "email": c.email,
                "phone": c.phone,
                "designation": c.designation,
                "is_primary": c.is_primary,
            }
            for c in contacts
        ],
        "recruiters": [
            {
                "membership_id": m.id,
                "user_id": u.id,
                "full_name": u.full_name,
                "email": u.email,
                "role_in_company": m.role_in_company,
                "is_active": m.is_active and u.is_active,
                "can_manage_drives": m.can_manage_drives,
                "can_shortlist": m.can_shortlist,
                "can_schedule_interviews": m.can_schedule_interviews,
                "can_release_offers": m.can_release_offers,
            }
            for m, u in memberships
        ],
        "drives_count": len(drives),
        "drives": [
            {
                "id": d.id,
                "title": d.title,
                "role_title": d.role_title,
                "drive_status": d.drive_status,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in drives
        ],
    }
