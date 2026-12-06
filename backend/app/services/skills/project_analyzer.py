from typing import Any
from sqlalchemy.orm import Session

from app.core.ssrf import UnsafeURLError, validate_and_normalize_url
from app.models.skill_models import StudentProject, StudentProjectTechnology
from app.services.skills.dictionaries import extract_skills_from_text, normalize_skill_name

# Domain/architecture skills implied by technology stacks in documented projects
_CONCEPT_INFERENCES: dict[str, list[str]] = {
    "React": ["Frontend Development", "Web Development"],
    "Next.js": ["Frontend Development", "Web Development"],
    "Vue.js": ["Frontend Development", "Web Development"],
    "Angular": ["Frontend Development", "Web Development"],
    "Flask": ["Backend Development", "REST API Development"],
    "FastAPI": ["Backend Development", "REST API Development"],
    "Django": ["Backend Development", "REST API Development"],
    "Express": ["Backend Development", "REST API Development"],
    "Node.js": ["Backend Development"],
    "MySQL": ["Database Management", "SQL"],
    "PostgreSQL": ["Database Management", "SQL"],
    "SQLAlchemy": ["Database Management"],
    "MongoDB": ["Database Management"],
}


def map_project_technologies_and_skills(
    db: Session,
    project: StudentProject,
    explicit_technologies: list[str],
) -> list[dict[str, Any]]:
    """
    Analyze a student project's explicit technologies + description to create
    normalized technology records and project-to-skill mappings.
    """
    db.query(StudentProjectTechnology).filter(
        StudentProjectTechnology.project_id == project.id
    ).delete()

    mapped: dict[str, tuple[str, str, float]] = {}

    for raw_tech in explicit_technologies:
        norm_name, cat_slug = normalize_skill_name(raw_tech)
        if norm_name:
            mapped[norm_name] = (cat_slug, "MANUAL", 0.85)
            for implied in _CONCEPT_INFERENCES.get(norm_name, []):
                imp_norm, imp_cat = normalize_skill_name(implied)
                if imp_norm not in mapped:
                    mapped[imp_norm] = (imp_cat, "PROJECT_STACK_INFERENCE", 0.75)

    for desc_skill, cat_slug in extract_skills_from_text(
        f"{project.title} {project.description or ''} {project.student_contribution or ''}"
    ):
        if desc_skill not in mapped:
            mapped[desc_skill] = (cat_slug, "DESCRIPTION_PARSED", 0.70)

    results = []
    for tech_name, (cat_slug, source, conf) in mapped.items():
        row = StudentProjectTechnology(
            project_id=project.id,
            technology_name=tech_name,
            normalized_skill_name=tech_name,
            category_slug=cat_slug,
            source=source,
            confidence=conf,
        )
        db.add(row)
        results.append(
            {
                "technology_name": tech_name,
                "category_slug": cat_slug,
                "source": source,
                "confidence": conf,
            }
        )

    project.complexity_indicators = {
        "technology_count": len(mapped),
        "has_repository": bool(project.repository_url),
        "has_live_deployment": bool(project.live_deployment_url),
        "has_contribution_statement": bool((project.student_contribution or "").strip()),
        "has_documentation": project.has_documentation,
        "has_tests": project.has_tests,
    }
    db.flush()
    return results


def sanitize_optional_url(raw_url: str | None) -> str | None:
    if not raw_url or not raw_url.strip():
        return None
    try:
        return validate_and_normalize_url(raw_url.strip(), resolve_dns=False)
    except UnsafeURLError as exc:
        raise ValueError(f"Invalid URL '{raw_url}': {exc}") from exc
