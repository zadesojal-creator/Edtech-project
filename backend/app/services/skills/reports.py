from datetime import datetime, timezone
from io import BytesIO
from typing import Any
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.enums import SkillEvidenceStatus
from app.models.skill_models import (
    GitHubProjectAnalysis,
    GitHubRepositorySnapshot,
    SkillCategory,
    SkillEvidence,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
)
from app.services.skills.completeness import compute_profile_completeness


def build_skill_profile_report(db: Session, student: User) -> dict[str, Any]:
    profile = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()
    academic = db.query(StudentAcademicDetail).filter(StudentAcademicDetail.student_id == student.id).first()
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True))
        .order_by(StudentSkill.evidence_confidence.desc())
        .all()
    )
    categories = {c.id: c for c in db.query(SkillCategory).order_by(SkillCategory.display_order.asc()).all()}
    projects = db.query(StudentProject).filter(StudentProject.student_id == student.id).all()
    gh_repos = (
        db.query(GitHubRepositorySnapshot, GitHubProjectAnalysis)
        .outerjoin(GitHubProjectAnalysis, GitHubProjectAnalysis.snapshot_id == GitHubRepositorySnapshot.id)
        .filter(GitHubRepositorySnapshot.student_id == student.id)
        .all()
    )
    resumes = (
        db.query(StudentResume)
        .filter(StudentResume.student_id == student.id, StudentResume.is_revoked.is_(False))
        .all()
    )

    completeness = compute_profile_completeness(db, student, persist_history=False)

    by_category: dict[str, list[dict[str, Any]]] = {}
    verified_count = 0
    confirmed_count = 0
    insufficient_count = 0

    all_skills_flat: list[dict[str, Any]] = []
    for sk in skills:
        cat = categories.get(sk.category_id)
        cat_name = cat.name if cat else "Other Technical Skills"
        if sk.evidence_status == SkillEvidenceStatus.VERIFIED.value:
            verified_count += 1
        if sk.confirmation_status in ("CONFIRMED", "EDITED", "STUDENT_ADDED"):
            confirmed_count += 1
        if sk.proficiency_level == "INSUFFICIENT_EVIDENCE":
            insufficient_count += 1

        ev_rows = (
            db.query(SkillEvidence)
            .filter(SkillEvidence.student_skill_id == sk.id, SkillEvidence.is_revoked.is_(False))
            .all()
        )
        entry = {
            "student_skill_id": sk.id,
            "skill_id": sk.skill_id,
            "name": sk.skill.canonical_name if sk.skill else sk.skill_id,
            "category": cat_name,
            "category_slug": cat.slug if cat else "other-technical",
            "proficiency": sk.proficiency_level,
            "evidence_confidence": sk.evidence_confidence,
            "evidence_status": sk.evidence_status,
            "confirmation_status": sk.confirmation_status,
            "evidence_count": sk.evidence_count,
            "sources": sk.sources,
            "explanation": sk.proficiency_explanation,
            "evidence": [
                {
                    "source": e.evidence_source,
                    "reference": e.evidence_reference,
                    "description": e.evidence_description,
                    "reliability": e.source_reliability,
                    "verification_status": e.verification_status,
                }
                for e in ev_rows
            ],
        }
        all_skills_flat.append(entry)
        by_category.setdefault(cat_name, []).append(entry)

    return {
        "report_type": "STUDENT_SKILL_PROFILE",
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "email": student.email,
            "department": (academic.department if academic else None) or student.department,
            "college": academic.college_name if academic else None,
            "graduation_year": (academic.graduation_year if academic else None) or student.graduation_year,
            "cgpa": academic.cgpa if academic else None,
            "is_synthetic_demo": student.is_synthetic_demo,
        },
        "summary": {
            "total_skills": len(all_skills_flat),
            "verified_evidence_skills": verified_count,
            "student_confirmed_skills": confirmed_count,
            "insufficient_evidence_skills": insufficient_count,
            "projects_analyzed": len(projects) + len(gh_repos),
            "resumes_parsed": len(resumes),
            "completeness_percentage": completeness["completeness_percentage"],
        },
        "target_roles": profile.target_roles if profile else [],
        "skills_by_category": by_category,
        "skills": all_skills_flat,
        "projects": [
            {
                "id": p.id,
                "title": p.title,
                "category": p.project_category,
                "contribution": p.student_contribution,
                "repository_url": p.repository_url,
                "live_deployment_url": p.live_deployment_url,
                "technologies": [t.normalized_skill_name for t in p.technologies],
            }
            for p in projects
        ],
        "github_repositories": [
            {
                "repo_name": snap.repo_name,
                "repo_url": snap.repo_url,
                "category": analysis.project_category if analysis else None,
                "technologies": analysis.detected_technologies if analysis else [],
                "has_readme": snap.has_readme,
                "has_tests": snap.has_tests,
            }
            for snap, analysis in gh_repos
        ],
        "completeness": completeness,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def render_skill_profile_pdf(report: dict[str, Any]) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 9
    body.leading = 12
    title_style = ParagraphStyle("SkillTitle", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#0f172a"))
    sub_style = ParagraphStyle("SkillSub", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#312e81"), spaceBefore=10, spaceAfter=4)

    st = report["student"]
    sm = report["summary"]

    elements = [
        Paragraph("SkillBridge AI – Evidence-Backed Student Skill Profile", title_style),
        Paragraph(
            f"<b>Student:</b> {st.get('full_name')} ({st.get('email')}) | "
            f"<b>Dept:</b> {st.get('department') or 'N/A'} | "
            f"<b>CGPA:</b> {st.get('cgpa') or 'N/A'} | "
            f"<b>Completeness:</b> {sm.get('completeness_percentage')}%",
            body,
        ),
        Spacer(1, 6),
        Paragraph("Skill Summary", sub_style),
    ]

    sum_table = Table(
        [
            ["Total Skills", "Verified Evidence", "Confirmed", "Insufficient Ev.", "Projects Analyzed"],
            [
                str(sm["total_skills"]),
                str(sm["verified_evidence_skills"]),
                str(sm["student_confirmed_skills"]),
                str(sm["insufficient_evidence_skills"]),
                str(sm["projects_analyzed"]),
            ],
        ],
        colWidths=[32 * mm, 36 * mm, 30 * mm, 36 * mm, 38 * mm],
    )
    sum_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(sum_table)

    elements.append(Paragraph("Skills & Proficiency Matrix", sub_style))
    rows = [["Skill", "Category", "Proficiency", "Evidence Status", "Confidence", "Sources"]]
    for sk in report.get("skills", []):
        rows.append(
            [
                str(sk["name"]),
                str(sk["category"]),
                str(sk["proficiency"]),
                str(sk["evidence_status"]),
                f"{int(round(sk['evidence_confidence'] * 100))}%",
                ", ".join(sk.get("sources") or []),
            ]
        )
    if len(rows) > 1:
        sk_table = Table(rows, colWidths=[30 * mm, 36 * mm, 32 * mm, 30 * mm, 18 * mm, 30 * mm])
        sk_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#312e81")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(sk_table)

    missing = report.get("completeness", {}).get("missing_sections", [])
    if missing:
        elements.append(Paragraph("Missing Profile Sections", sub_style))
        for m in missing:
            elements.append(Paragraph(f"- {m['label']}", body))

    doc.build(elements)
    return buf.getvalue()
