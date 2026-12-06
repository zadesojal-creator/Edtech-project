from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import StudentPlatformAccount, User
from app.models.skill_models import (
    ProfileCompletenessHistory,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
)


def compute_profile_completeness(
    db: Session,
    student: User,
    persist_history: bool = True,
) -> dict[str, Any]:
    """
    Compute Profile Completeness independently from skill proficiency or placement readiness.
    Evaluates 8 structured sections.
    """
    profile = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()
    academic = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == student.id).first()
    resume = (
        db.query(StudentResume)
        .filter(StudentResume.student_id == student.id, StudentResume.is_revoked.is_(False))
        .first()
    )
    projects_count = db.query(StudentProject).filter(StudentProject.student_id == student.id).count()
    skills_count = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True))
        .count()
    )
    external_accounts = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == student.id)
        .all()
    )

    has_basic = bool(
        student.full_name
        and profile
        and (profile.professional_summary or "").strip()
    )
    has_academic = bool(
        academic
        and (academic.college_name or "").strip()
        and (academic.department or student.department)
        and (academic.graduation_year or student.graduation_year)
    )
    has_resume = resume is not None
    has_manual_or_extracted_skills = skills_count > 0 or bool(
        profile
        and any((profile.manual_skills or {}).get(k) for k in ("programming_languages", "frameworks", "databases", "development_tools", "core_cs_subjects"))
    )
    has_projects = projects_count > 0
    has_external_evidence = any(a.platform == "github" or a.verification_status == "VERIFIED" for a in external_accounts)
    has_creds = bool(
        profile
        and (
            len(profile.certifications or []) > 0
            or len(profile.internships or []) > 0
            or len(profile.achievements or []) > 0
        )
    )
    has_targets = bool(profile and len(profile.target_roles or []) > 0)

    checks = [
        ("basic_information", "Basic Information & Summary", has_basic, 15, "Add a concise professional summary to your student profile."),
        ("academic_details", "Academic Information", has_academic, 15, "Complete your college, department, graduation year, and CGPA details."),
        ("resume", "Resume Upload & Parsing", has_resume, 15, "Upload a PDF or DOCX resume for structured skill and project extraction."),
        ("technical_skills", "Technical Skills", has_manual_or_extracted_skills, 15, "Add or extract technical skills and confirm them."),
        ("projects", "Projects & Contributions", has_projects, 15, "Add at least one project with technologies and your personal contribution."),
        ("external_evidence", "GitHub / Verified External Profile", has_external_evidence, 10, "Link and verify your GitHub or competitive programming account."),
        ("certifications_and_experience", "Certifications, Internships & Achievements", has_creds, 10, "Record internships, certifications, or competition achievements."),
        ("target_job_roles", "Target Job Roles & Specializations", has_targets, 5, "Select your target placement roles (e.g., Backend Engineer, ML Engineer)."),
    ]

    completed_sections = []
    missing_sections = []
    recommendations = []
    total_pct = 0.0

    for slug, label, ok, weight, rec in checks:
        if ok:
            total_pct += weight
            completed_sections.append({"key": slug, "label": label, "weight": weight})
        else:
            missing_sections.append({"key": slug, "label": label, "weight": weight})
            recommendations.append(rec)

    total_pct = round(total_pct, 1)

    if profile:
        profile.completeness_percentage = total_pct

    if persist_history:
        db.add(
            ProfileCompletenessHistory(
                institution_id=student.institution_id,
                student_id=student.id,
                completeness_percentage=total_pct,
                completed_sections=completed_sections,
                missing_sections=missing_sections,
                recommendations=recommendations,
                recorded_at=datetime.now(timezone.utc),
            )
        )
        db.flush()

    return {
        "completeness_percentage": total_pct,
        "completed_sections": completed_sections,
        "missing_sections": missing_sections,
        "recommendations": recommendations,
        "note": "Profile completeness measures how much information has been populated, independent of skill proficiency.",
    }
