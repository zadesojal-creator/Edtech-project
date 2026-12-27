from datetime import datetime, timezone
import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.entities import StudentPlatformAccount, User, VerificationAuditLog
from app.models.enums import SkillConfirmationStatus, SkillEvidenceStatus
from app.models.skill_models import (
    GitHubProjectAnalysis,
    GitHubRepositorySnapshot,
    SkillCategory,
    SkillEvidence,
    SkillExtractionRun,
    SkillProficiencyHistory,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
    StudentSkillConfirmation,
)
from app.schemas.skills import (
    AssessmentEvidenceRequest,
    GitHubAnalyzeRequest,
    ManualSkillAddRequest,
    ProjectCreateUpdateRequest,
    ResumeConfirmRequest,
    SkillConfirmRequest,
    SkillExtractRequest,
    SkillRejectRequest,
    StudentProfileUpsertRequest,
)
from app.services.platform_detector import detect_platform
from app.services.skills.completeness import compute_profile_completeness
from app.services.skills.dictionaries import ensure_skill_catalog_seeded, get_or_create_skill
from app.services.skills.extractor import run_skill_extraction_pipeline
from app.services.skills.github_analyzer import analyze_github_profile_for_skills
from app.services.skills.project_analyzer import (
    map_project_technologies_and_skills,
    sanitize_optional_url,
)
from app.services.skills.reports import (
    build_skill_profile_report,
    render_skill_profile_pdf,
)
from app.services.skills.resume_parser import (
    ResumeValidationError,
    parse_resume_document,
)
from app.services.skills.storage import (
    delete_resume_bytes,
    fetch_resume_bytes,
    store_resume_bytes,
)

router = APIRouter(prefix="/api/skills", tags=["skills"])


def _get_or_create_student_profile(db: Session, user: User) -> StudentProfile:
    prof = db.query(StudentProfile).filter(StudentProfile.student_id == user.id).first()
    if not prof:
        prof = StudentProfile(
            institution_id=user.institution_id,
            student_id=user.id,
            is_synthetic_demo=user.is_synthetic_demo,
        )
        db.add(prof)
        db.flush()
    return prof


def _serialize_project(p: StudentProject) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "description": p.description,
        "repository_url": p.repository_url,
        "live_deployment_url": p.live_deployment_url,
        "student_contribution": p.student_contribution,
        "project_category": p.project_category,
        "project_status": p.project_status,
        "source": p.source,
        "has_documentation": p.has_documentation,
        "has_tests": p.has_tests,
        "has_live_deployment": p.has_live_deployment,
        "complexity_indicators": p.complexity_indicators,
        "technologies": [
            {
                "name": t.normalized_skill_name,
                "category_slug": t.category_slug,
                "source": t.source,
                "confidence": t.confidence,
            }
            for t in p.technologies
        ],
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _serialize_student_skill(db: Session, sk: StudentSkill) -> dict:
    ev_rows = (
        db.query(SkillEvidence)
        .filter(SkillEvidence.student_skill_id == sk.id, SkillEvidence.is_revoked.is_(False))
        .order_by(SkillEvidence.collected_at.desc())
        .all()
    )
    return {
        "id": sk.id,
        "skill_id": sk.skill_id,
        "name": sk.skill.canonical_name if sk.skill else sk.skill_id,
        "category": sk.category.name if sk.category else "Other Technical Skills",
        "category_slug": sk.category.slug if sk.category else "other-technical",
        "proficiency_level": sk.proficiency_level,
        "evidence_confidence": sk.evidence_confidence,
        "evidence_status": sk.evidence_status,
        "confirmation_status": sk.confirmation_status,
        "evidence_count": sk.evidence_count,
        "sources": sk.sources,
        "proficiency_explanation": sk.proficiency_explanation,
        "student_proficiency_override": sk.student_proficiency_override,
        "is_active": sk.is_active,
        "last_extracted_at": sk.last_extracted_at.isoformat() if sk.last_extracted_at else None,
        "evidence": [
            {
                "id": e.id,
                "evidence_source": e.evidence_source,
                "evidence_reference": e.evidence_reference,
                "evidence_description": e.evidence_description,
                "source_reliability": e.source_reliability,
                "extraction_confidence": e.extraction_confidence,
                "verification_status": e.verification_status,
                "student_confirmation_status": e.student_confirmation_status,
                "is_system_original": e.is_system_original,
                "collected_at": e.collected_at.isoformat() if e.collected_at else None,
            }
            for e in ev_rows
        ],
    }


@router.post("/profile")
def upsert_student_skill_profile(
    payload: StudentProfileUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    ensure_skill_catalog_seeded(db)
    prof = _get_or_create_student_profile(db, current_user)

    if payload.full_name:
        current_user.full_name = payload.full_name.strip()

    if payload.professional_summary is not None:
        prof.professional_summary = payload.professional_summary.strip()
    prof.target_roles = payload.target_roles
    prof.areas_of_specialization = payload.areas_of_specialization
    if payload.manual_skills is not None:
        prof.manual_skills = payload.manual_skills.model_dump()
    prof.internships = payload.internships
    prof.certifications = payload.certifications
    prof.achievements = payload.achievements
    prof.competitions = payload.competitions
    prof.portfolio_links = payload.portfolio_links
    prof.consent_external_analysis = payload.consent_external_analysis
    if payload.share_learning_with_recruiters is not None:
        prof.share_learning_with_recruiters = payload.share_learning_with_recruiters

    if payload.academic_details is not None:
        acad = (
            db.query(StudentAcademicDetail)
            .filter(StudentAcademicDetail.student_id == current_user.id)
            .first()
        )
        if not acad:
            acad = StudentAcademicDetail(
                institution_id=current_user.institution_id,
                student_id=current_user.id,
            )
            db.add(acad)
        ad = payload.academic_details
        acad.college_name = ad.college_name
        acad.department = ad.department
        acad.current_academic_year = ad.current_academic_year
        acad.graduation_year = ad.graduation_year
        acad.cgpa = ad.cgpa
        acad.cgpa_scale = ad.cgpa_scale
        if ad.degree is not None:
            acad.degree = ad.degree
        if ad.percentage is not None:
            acad.percentage = ad.percentage
        if ad.tenth_percentage is not None:
            acad.tenth_percentage = ad.tenth_percentage
        if ad.twelfth_percentage is not None:
            acad.twelfth_percentage = ad.twelfth_percentage
        if ad.active_backlogs is not None:
            acad.active_backlogs = ad.active_backlogs
        if ad.historical_backlogs is not None:
            acad.historical_backlogs = ad.historical_backlogs
        if ad.verified_documents is not None:
            acad.verified_documents = ad.verified_documents
        if ad.department:
            current_user.department = ad.department
        if ad.graduation_year:
            current_user.graduation_year = ad.graduation_year

    completeness = compute_profile_completeness(db, current_user, persist_history=True)
    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="SKILL_PROFILE_UPDATED",
            entity_type="student_profile",
            entity_id=prof.id,
            new_state={"completeness": completeness["completeness_percentage"]},
            reason="Student updated skill profile and academic details.",
        )
    )
    db.commit()
    return get_student_skill_profile(db=db, current_user=current_user)


@router.get("/profile")
def get_student_skill_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    ensure_skill_catalog_seeded(db)
    prof = _get_or_create_student_profile(db, current_user)
    acad = (
        db.query(StudentAcademicDetail)
        .filter(StudentAcademicDetail.student_id == current_user.id)
        .first()
    )
    resumes = (
        db.query(StudentResume)
        .filter(StudentResume.student_id == current_user.id, StudentResume.is_revoked.is_(False))
        .order_by(StudentResume.uploaded_at.desc())
        .all()
    )
    projects = (
        db.query(StudentProject)
        .filter(StudentProject.student_id == current_user.id)
        .order_by(StudentProject.created_at.desc())
        .all()
    )
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.is_active.is_(True))
        .order_by(StudentSkill.evidence_confidence.desc())
        .all()
    )
    gh_snaps = (
        db.query(GitHubRepositorySnapshot, GitHubProjectAnalysis)
        .outerjoin(GitHubProjectAnalysis, GitHubProjectAnalysis.snapshot_id == GitHubRepositorySnapshot.id)
        .filter(GitHubRepositorySnapshot.student_id == current_user.id)
        .all()
    )
    categories = (
        db.query(SkillCategory).order_by(SkillCategory.display_order.asc()).all()
    )
    completeness = compute_profile_completeness(db, current_user, persist_history=False)
    db.commit()

    return {
        "student": {
            "id": current_user.id,
            "full_name": current_user.full_name,
            "email": current_user.email,
            "institution_id": current_user.institution_id,
            "institution_name": current_user.institution.name if current_user.institution else None,
            "department": current_user.department,
            "graduation_year": current_user.graduation_year,
            "is_synthetic_demo": current_user.is_synthetic_demo,
        },
        "profile": {
            "id": prof.id,
            "professional_summary": prof.professional_summary,
            "target_roles": prof.target_roles,
            "areas_of_specialization": prof.areas_of_specialization,
            "manual_skills": prof.manual_skills,
            "internships": prof.internships,
            "certifications": prof.certifications,
            "achievements": prof.achievements,
            "competitions": prof.competitions,
            "portfolio_links": prof.portfolio_links,
            "consent_external_analysis": prof.consent_external_analysis,
            "share_learning_with_recruiters": prof.share_learning_with_recruiters,
        },
        "academic_details": {
            "college_name": acad.college_name if acad else (current_user.institution.name if current_user.institution else None),
            "department": (acad.department if acad else None) or current_user.department,
            "current_academic_year": acad.current_academic_year if acad else None,
            "graduation_year": (acad.graduation_year if acad else None) or current_user.graduation_year,
            "cgpa": acad.cgpa if acad else None,
            "cgpa_scale": acad.cgpa_scale if acad else 10.0,
            "degree": acad.degree if acad else None,
            "percentage": acad.percentage if acad else None,
            "tenth_percentage": acad.tenth_percentage if acad else None,
            "twelfth_percentage": acad.twelfth_percentage if acad else None,
            "active_backlogs": acad.active_backlogs if acad else None,
            "historical_backlogs": acad.historical_backlogs if acad else None,
            "academic_verified": acad.academic_verified if acad else False,
            "verified_documents": acad.verified_documents if acad else [],
        },
        "resumes": [
            {
                "id": r.id,
                "original_filename": r.original_filename,
                "file_extension": r.file_extension,
                "file_size_bytes": r.file_size_bytes,
                "parsing_status": r.parsing_status,
                "parsed_payload": r.parsed_payload,
                "confirmed_payload": r.confirmed_payload,
                "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None,
                "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            }
            for r in resumes
        ],
        "projects": [_serialize_project(p) for p in projects],
        "github_repositories": [
            {
                "id": snap.id,
                "github_username": snap.github_username,
                "repo_name": snap.repo_name,
                "repo_url": snap.repo_url,
                "description": snap.description,
                "primary_language": snap.primary_language,
                "languages_bytes": snap.languages_bytes,
                "topics": snap.topics,
                "is_fork": snap.is_fork,
                "has_readme": snap.has_readme,
                "has_tests": snap.has_tests,
                "project_category": analysis.project_category if analysis else "Software Engineering",
                "classification_evidence": analysis.classification_evidence if analysis else [],
                "detected_technologies": analysis.detected_technologies if analysis else [],
            }
            for snap, analysis in gh_snaps
        ],
        "skills": [_serialize_student_skill(db, s) for s in skills],
        "categories": [{"slug": c.slug, "name": c.name, "description": c.description} for c in categories],
        "completeness": completeness,
    }


@router.post("/resume/upload", status_code=status.HTTP_201_CREATED)
async def upload_and_parse_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    settings = get_settings()
    raw_bytes = await file.read(settings.MAX_RESUME_BYTES + 1)
    if len(raw_bytes) > settings.MAX_RESUME_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum allowed size ({settings.MAX_RESUME_BYTES // (1024 * 1024)} MB).",
        )
    try:
        parsed = parse_resume_document(
            filename=file.filename or "",
            content_type=file.content_type,
            file_bytes=raw_bytes,
        )
    except ResumeValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse resume document: {exc}") from exc

    storage_backend, storage_object_key, db_file_bytes = await store_resume_bytes(
        institution_id=current_user.institution_id,
        student_id=current_user.id,
        file_extension=parsed["file_extension"],
        mime_type=parsed["mime_type"],
        file_bytes=raw_bytes,
    )

    resume = StudentResume(
        institution_id=current_user.institution_id,
        student_id=current_user.id,
        original_filename=file.filename or "resume",
        mime_type=parsed["mime_type"],
        file_extension=parsed["file_extension"],
        file_size_bytes=parsed["file_size_bytes"],
        sha256_hash=parsed["sha256_hash"],
        storage_backend=storage_backend,
        storage_object_key=storage_object_key,
        file_bytes=db_file_bytes,
        parsing_status="PARSED",
        extracted_text_excerpt=parsed["text_excerpt"],
        parsed_payload=parsed,
    )
    db.add(resume)
    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="RESUME_UPLOADED_AND_PARSED",
            entity_type="student_resume",
            entity_id=current_user.id,
            new_state={"filename": resume.original_filename, "skills_extracted": len(parsed["skills"])},
            reason="Student uploaded resume for private parsing.",
        )
    )
    db.commit()
    db.refresh(resume)

    return {
        "resume_id": resume.id,
        "original_filename": resume.original_filename,
        "storage_backend": resume.storage_backend,
        "parsing_status": resume.parsing_status,
        "parsed_payload": resume.parsed_payload,
    }


@router.get("/resume/{resume_id}/download")
async def download_resume_file(
    resume_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    resume = db.query(StudentResume).filter(StudentResume.id == resume_id, StudentResume.is_revoked.is_(False)).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found.")
    enforce_tenant_isolation(current_user.institution_id, resume.institution_id)
    if current_user.role == "student" and resume.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's resume.")
    content = await fetch_resume_bytes(
        storage_backend=resume.storage_backend,
        storage_object_key=resume.storage_object_key,
        db_file_bytes=resume.file_bytes,
    )
    if content is None:
        raise HTTPException(status_code=404, detail="Resume file content is no longer available.")
    safe_name = resume.original_filename.replace('"', "").replace("\n", "").replace("\r", "")
    return Response(
        content=content,
        media_type=resume.mime_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.get("/resume/{resume_id}")
def get_parsed_resume(
    resume_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    resume = db.query(StudentResume).filter(StudentResume.id == resume_id, StudentResume.is_revoked.is_(False)).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found.")
    enforce_tenant_isolation(current_user.institution_id, resume.institution_id)
    if current_user.role == "student" and resume.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's resume.")
    return {
        "resume_id": resume.id,
        "original_filename": resume.original_filename,
        "file_extension": resume.file_extension,
        "file_size_bytes": resume.file_size_bytes,
        "parsing_status": resume.parsing_status,
        "parsed_payload": resume.parsed_payload,
        "confirmed_payload": resume.confirmed_payload,
        "uploaded_at": resume.uploaded_at.isoformat() if resume.uploaded_at else None,
    }


@router.post("/resume/{resume_id}/confirm")
def confirm_parsed_resume(
    resume_id: str,
    payload: ResumeConfirmRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    resume = db.query(StudentResume).filter(StudentResume.id == resume_id, StudentResume.is_revoked.is_(False)).first()
    if not resume or resume.student_id != current_user.id:
        raise HTTPException(status_code=404, detail="Resume not found.")

    base = dict(resume.parsed_payload or {})
    if payload.confirmed_skills is not None:
        base["skills"] = [
            {"skill": s, "source": "resume", "evidence_status": "STUDENT_PROVIDED", "confidence": 0.90}
            for s in payload.confirmed_skills
        ]
    if payload.confirmed_education is not None:
        base["education"] = payload.confirmed_education
    if payload.confirmed_experience is not None:
        base["experience"] = payload.confirmed_experience
    if payload.confirmed_certifications is not None:
        base["certifications"] = payload.confirmed_certifications

    resume.confirmed_payload = base
    resume.parsing_status = "CONFIRMED"
    resume.confirmed_at = datetime.now(timezone.utc)
    db.commit()

    run_id = None
    if payload.run_extraction:
        run = run_skill_extraction_pipeline(db, current_user)
        run_id = run.id

    return {"resume_id": resume.id, "parsing_status": resume.parsing_status, "extraction_run_id": run_id}


@router.delete("/resume/{resume_id}")
async def revoke_and_delete_resume(
    resume_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    resume = db.query(StudentResume).filter(StudentResume.id == resume_id, StudentResume.student_id == current_user.id).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found.")

    await delete_resume_bytes(
        storage_backend=resume.storage_backend,
        storage_object_key=resume.storage_object_key,
    )
    resume.is_revoked = True
    resume.file_bytes = None
    resume.storage_object_key = None
    db.query(SkillEvidence).filter(
        SkillEvidence.student_id == current_user.id,
        SkillEvidence.evidence_reference == f"resume:{resume.id}",
    ).update({"is_revoked": True})
    db.add(
        VerificationAuditLog(
            institution_id=current_user.institution_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            action="RESUME_REVOKED_AND_DELETED",
            entity_type="student_resume",
            entity_id=resume.id,
            reason="Student deleted/revoked resume under data retention controls.",
        )
    )
    db.commit()
    return {"revoked": True, "resume_id": resume.id}


@router.post("/extract")
def trigger_skill_extraction(
    payload: SkillExtractRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    run = run_skill_extraction_pipeline(
        db,
        current_user,
        assessment_inputs=payload.assessment_inputs if payload else None,
    )
    return {
        "run_id": run.id,
        "status": run.status,
        "sources_processed": run.sources_processed,
        "skills_detected_count": run.skills_detected_count,
        "skills_updated_count": run.skills_updated_count,
        "summary_payload": run.summary_payload,
    }


@router.get("/extract/{run_id}")
def get_skill_extraction_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    run = db.query(SkillExtractionRun).filter(SkillExtractionRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Extraction run not found.")
    enforce_tenant_isolation(current_user.institution_id, run.institution_id)
    if current_user.role == "student" and run.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    return {
        "run_id": run.id,
        "status": run.status,
        "sources_processed": run.sources_processed,
        "skills_detected_count": run.skills_detected_count,
        "skills_updated_count": run.skills_updated_count,
        "summary_payload": run.summary_payload,
        "error_message": run.error_message,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


@router.post("/github/analyze")
async def analyze_github_for_skills(
    payload: GitHubAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    prof = _get_or_create_student_profile(db, current_user)
    if not prof.consent_external_analysis:
        raise HTTPException(status_code=403, detail="External analysis consent is disabled in student profile settings.")

    gh_account = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == current_user.id, StudentPlatformAccount.platform == "github")
        .first()
    )

    username = None
    if payload.github_url_or_username:
        raw = payload.github_url_or_username.strip()
        if "://" in raw:
            try:
                det = detect_platform(raw, resolve_dns=False)
                if det.platform != "github" or not det.username:
                    raise HTTPException(status_code=400, detail="Provided URL is not a valid GitHub user profile.")
                username = det.username
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            username = raw.lstrip("@")
    elif gh_account and gh_account.username:
        username = gh_account.username

    if not username:
        raise HTTPException(status_code=400, detail="No GitHub username provided or linked in profile verification.")

    settings = get_settings()
    async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
        try:
            result = await analyze_github_profile_for_skills(
                db=db,
                student=current_user,
                github_username=username,
                http_client=client,
                platform_account=gh_account,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    if payload.run_extraction:
        run = run_skill_extraction_pipeline(db, current_user)
        result["extraction_run_id"] = run.id
    return result


@router.get("/projects")
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    projects = (
        db.query(StudentProject)
        .filter(StudentProject.student_id == current_user.id)
        .order_by(StudentProject.created_at.desc())
        .all()
    )
    return {"projects": [_serialize_project(p) for p in projects]}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        repo_url = sanitize_optional_url(payload.repository_url)
        live_url = sanitize_optional_url(payload.live_deployment_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    proj = StudentProject(
        institution_id=current_user.institution_id,
        student_id=current_user.id,
        title=payload.title.strip(),
        description=payload.description,
        repository_url=repo_url,
        live_deployment_url=live_url,
        student_contribution=payload.student_contribution,
        project_category=payload.project_category or "Software Engineering",
        project_status=payload.project_status,
        source="MANUAL",
        has_documentation=payload.has_documentation,
        has_tests=payload.has_tests,
        has_live_deployment=bool(live_url),
    )
    db.add(proj)
    db.flush()
    map_project_technologies_and_skills(db, proj, payload.technologies)
    db.commit()
    db.refresh(proj)
    return _serialize_project(proj)


@router.put("/projects/{project_id}")
def update_project(
    project_id: str,
    payload: ProjectCreateUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    proj = (
        db.query(StudentProject)
        .filter(StudentProject.id == project_id, StudentProject.student_id == current_user.id)
        .first()
    )
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    try:
        repo_url = sanitize_optional_url(payload.repository_url)
        live_url = sanitize_optional_url(payload.live_deployment_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    proj.title = payload.title.strip()
    proj.description = payload.description
    proj.repository_url = repo_url
    proj.live_deployment_url = live_url
    proj.student_contribution = payload.student_contribution
    proj.project_category = payload.project_category or proj.project_category
    proj.project_status = payload.project_status
    proj.has_documentation = payload.has_documentation
    proj.has_tests = payload.has_tests
    proj.has_live_deployment = bool(live_url)

    map_project_technologies_and_skills(db, proj, payload.technologies)
    db.commit()
    db.refresh(proj)
    return _serialize_project(proj)


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    proj = (
        db.query(StudentProject)
        .filter(StudentProject.id == project_id, StudentProject.student_id == current_user.id)
        .first()
    )
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    db.delete(proj)
    db.commit()
    return {"deleted": True, "project_id": project_id}


@router.get("/evidence")
def list_all_skill_evidence(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.is_active.is_(True))
        .all()
    )
    return {"skills": [_serialize_student_skill(db, s) for s in skills]}


@router.get("/completeness")
def get_skill_profile_completeness(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    res = compute_profile_completeness(db, current_user, persist_history=False)
    db.commit()
    return res


@router.get("/report")
def get_skill_profile_report(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    return build_skill_profile_report(db, current_user)


@router.get("/report/pdf")
def download_skill_profile_pdf(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    rep = build_skill_profile_report(db, current_user)
    pdf_bytes = render_skill_profile_pdf(rep)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="skillbridge_skill_profile.pdf"'},
    )


# Downstream Agent Integration Endpoints (Section 17)
@router.get("/integration/gap-analysis")
def get_skill_gap_agent_payload(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.is_active.is_(True))
        .all()
    )
    return {
        "student_id": current_user.id,
        "institution_id": current_user.institution_id,
        "skills": [
            {
                "name": s.skill.canonical_name if s.skill else s.skill_id,
                "category": s.category.name if s.category else None,
                "proficiency": s.proficiency_level,
                "evidence_status": (
                    "SUPPORTED"
                    if s.evidence_status in ("VERIFIED", "PARTIALLY_SUPPORTED", "SYSTEM_DETECTED")
                    else s.evidence_status
                ),
                "evidence_confidence": s.evidence_confidence,
            }
            for s in skills
        ],
    }


@router.get("/integration/learning-path")
def get_learning_path_agent_payload(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    prof = _get_or_create_student_profile(db, current_user)
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.is_active.is_(True))
        .all()
    )
    weak_or_unproven = [
        {
            "name": s.skill.canonical_name if s.skill else s.skill_id,
            "proficiency": s.proficiency_level,
            "evidence_status": s.evidence_status,
        }
        for s in skills
        if s.proficiency_level in ("BEGINNER", "INSUFFICIENT_EVIDENCE")
    ]
    return {
        "student_id": current_user.id,
        "target_roles": prof.target_roles,
        "areas_of_specialization": prof.areas_of_specialization,
        "weak_or_insufficient_skills": weak_or_unproven,
        "confirmed_skills": [
            s.skill.canonical_name
            for s in skills
            if s.confirmation_status in ("CONFIRMED", "EDITED", "STUDENT_ADDED") and s.skill
        ],
    }


@router.post("/integration/assessment-evidence")
def ingest_assessment_evidence(
    payload: AssessmentEvidenceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    run = run_skill_extraction_pipeline(
        db,
        current_user,
        assessment_inputs=[payload.model_dump()],
    )
    return {"run_id": run.id, "status": run.status, "updated_skill": payload.skill}


@router.get("/integration/eligibility-evidence")
def get_eligibility_agent_payload(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.is_active.is_(True))
        .all()
    )
    return {
        "student_id": current_user.id,
        "note": "Skill evidence only; placement eligibility is evaluated separately by the Eligibility Agent.",
        "verified_or_supported_skills": [
            {
                "name": s.skill.canonical_name if s.skill else s.skill_id,
                "proficiency": s.proficiency_level,
                "evidence_status": s.evidence_status,
                "evidence_count": s.evidence_count,
                "sources": s.sources,
            }
            for s in skills
            if s.evidence_status in ("VERIFIED", "PARTIALLY_SUPPORTED", "SYSTEM_DETECTED")
        ],
    }


@router.post("/add", status_code=status.HTTP_201_CREATED)
def add_manual_skill(
    payload: ManualSkillAddRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    skill_obj = get_or_create_skill(db, payload.skill_name, preferred_category_slug=payload.category_slug)
    existing = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == current_user.id, StudentSkill.skill_id == skill_obj.id)
        .first()
    )
    if existing and existing.is_active:
        raise HTTPException(status_code=409, detail=f"Skill '{skill_obj.canonical_name}' already exists in your profile.")

    if existing:
        st_skill = existing
        st_skill.is_active = True
    else:
        st_skill = StudentSkill(
            institution_id=current_user.institution_id,
            student_id=current_user.id,
            skill_id=skill_obj.id,
            category_id=skill_obj.category_id,
            is_synthetic_demo=current_user.is_synthetic_demo,
        )
        db.add(st_skill)
        db.flush()

    st_skill.confirmation_status = SkillConfirmationStatus.STUDENT_ADDED.value
    st_skill.evidence_status = SkillEvidenceStatus.STUDENT_PROVIDED.value
    st_skill.student_proficiency_override = payload.proficiency_claim
    st_skill.proficiency_level = payload.proficiency_claim
    st_skill.evidence_confidence = 0.65
    st_skill.proficiency_explanation = (
        "Added manually by student (STUDENT_PROVIDED; not independently verified until corroborated by projects/GitHub/assessments)."
    )

    ev_url = None
    if payload.supporting_evidence_url:
        try:
            ev_url = sanitize_optional_url(payload.supporting_evidence_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.add(
        SkillEvidence(
            student_skill_id=st_skill.id,
            student_id=current_user.id,
            skill_id=skill_obj.id,
            evidence_source="student_input",
            evidence_reference=ev_url or f"manual:{current_user.id}",
            evidence_description=payload.note or "Manually added by student.",
            source_reliability="LOW",
            extraction_confidence=0.65,
            verification_status=SkillEvidenceStatus.STUDENT_PROVIDED.value,
            student_confirmation_status=SkillConfirmationStatus.STUDENT_ADDED.value,
            is_system_original=False,
        )
    )
    st_skill.evidence_count = (st_skill.evidence_count or 0) + 1
    st_skill.sources = sorted(set((st_skill.sources or []) + ["student_input"]))
    db.add(
        StudentSkillConfirmation(
            student_skill_id=st_skill.id,
            student_id=current_user.id,
            action="ADD",
            new_state={"skill": skill_obj.canonical_name, "proficiency": payload.proficiency_claim},
            student_note=payload.note,
            supporting_evidence_url=ev_url,
        )
    )
    db.commit()
    db.refresh(st_skill)
    return _serialize_student_skill(db, st_skill)


@router.get("/{skill_id}/evidence")
def get_individual_skill_evidence(
    skill_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    sk = (
        db.query(StudentSkill)
        .filter((StudentSkill.id == skill_id) | (StudentSkill.skill_id == skill_id))
        .filter(StudentSkill.student_id == current_user.id if current_user.role == "student" else True)
        .first()
    )
    if not sk:
        raise HTTPException(status_code=404, detail="Skill record not found.")
    enforce_tenant_isolation(current_user.institution_id, sk.institution_id)
    if current_user.role == "student" and sk.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")

    hist = (
        db.query(SkillProficiencyHistory)
        .filter(SkillProficiencyHistory.student_skill_id == sk.id)
        .order_by(SkillProficiencyHistory.recorded_at.desc())
        .all()
    )
    confs = (
        db.query(StudentSkillConfirmation)
        .filter(StudentSkillConfirmation.student_skill_id == sk.id)
        .order_by(StudentSkillConfirmation.created_at.desc())
        .all()
    )
    data = _serialize_student_skill(db, sk)
    data["proficiency_history"] = [
        {
            "previous_proficiency": h.previous_proficiency,
            "new_proficiency": h.new_proficiency,
            "evidence_confidence": h.evidence_confidence,
            "evidence_status": h.evidence_status,
            "explanation": h.explanation,
            "trigger": h.trigger,
            "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
        }
        for h in hist
    ]
    data["confirmation_history"] = [
        {
            "action": c.action,
            "previous_state": c.previous_state,
            "new_state": c.new_state,
            "student_note": c.student_note,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in confs
    ]
    return data


@router.post("/{skill_id}/confirm")
def confirm_or_edit_skill(
    skill_id: str,
    payload: SkillConfirmRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    sk = (
        db.query(StudentSkill)
        .filter((StudentSkill.id == skill_id) | (StudentSkill.skill_id == skill_id))
        .filter(StudentSkill.student_id == current_user.id)
        .first()
    )
    if not sk:
        raise HTTPException(status_code=404, detail="Student skill not found.")

    prev_state = {
        "proficiency_level": sk.proficiency_level,
        "confirmation_status": sk.confirmation_status,
        "evidence_status": sk.evidence_status,
    }
    action = "EDIT" if payload.proficiency_override else "CONFIRM"
    sk.confirmation_status = (
        SkillConfirmationStatus.EDITED.value
        if payload.proficiency_override
        else SkillConfirmationStatus.CONFIRMED.value
    )

    if payload.proficiency_override:
        prev_prof = sk.proficiency_level
        sk.student_proficiency_override = payload.proficiency_override
        sk.proficiency_level = payload.proficiency_override
        db.add(
            SkillProficiencyHistory(
                student_skill_id=sk.id,
                student_id=current_user.id,
                previous_proficiency=prev_prof,
                new_proficiency=payload.proficiency_override,
                evidence_confidence=sk.evidence_confidence,
                evidence_status=sk.evidence_status,
                explanation=f"Student adjusted proficiency estimate: {payload.student_note or 'Confirmed by student.'}",
                trigger="STUDENT_EDIT",
            )
        )

    # Note: Do NOT alter original system evidence records (`is_system_original=True`)
    # If student attaches supporting evidence, append a separate student-contributed evidence record
    if payload.supporting_evidence_url or payload.supporting_evidence_description:
        ev_url = None
        if payload.supporting_evidence_url:
            try:
                ev_url = sanitize_optional_url(payload.supporting_evidence_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        db.add(
            SkillEvidence(
                student_skill_id=sk.id,
                student_id=current_user.id,
                skill_id=sk.skill_id,
                evidence_source="student_input",
                evidence_reference=ev_url or f"student_note:{sk.id}",
                evidence_description=payload.supporting_evidence_description or "Student-provided supporting context.",
                source_reliability="LOW",
                extraction_confidence=0.70,
                verification_status=SkillEvidenceStatus.STUDENT_PROVIDED.value,
                student_confirmation_status=sk.confirmation_status,
                is_system_original=False,
            )
        )
        sk.evidence_count = (sk.evidence_count or 0) + 1

    # A student-confirmed skill is NEVER auto-promoted to VERIFIED unless verified evidence already exists
    if sk.evidence_status == SkillEvidenceStatus.UNVERIFIED.value:
        sk.evidence_status = SkillEvidenceStatus.STUDENT_PROVIDED.value

    db.add(
        StudentSkillConfirmation(
            student_skill_id=sk.id,
            student_id=current_user.id,
            action=action,
            previous_state=prev_state,
            new_state={
                "proficiency_level": sk.proficiency_level,
                "confirmation_status": sk.confirmation_status,
                "evidence_status": sk.evidence_status,
            },
            student_note=payload.student_note,
            supporting_evidence_url=payload.supporting_evidence_url,
        )
    )
    db.commit()
    db.refresh(sk)
    return _serialize_student_skill(db, sk)


@router.post("/{skill_id}/reject")
def reject_detected_skill(
    skill_id: str,
    payload: SkillRejectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    sk = (
        db.query(StudentSkill)
        .filter((StudentSkill.id == skill_id) | (StudentSkill.skill_id == skill_id))
        .filter(StudentSkill.student_id == current_user.id)
        .first()
    )
    if not sk:
        raise HTTPException(status_code=404, detail="Student skill not found.")

    prev_state = {
        "proficiency_level": sk.proficiency_level,
        "confirmation_status": sk.confirmation_status,
        "is_active": sk.is_active,
    }
    sk.confirmation_status = SkillConfirmationStatus.REJECTED.value
    sk.is_active = False

    db.add(
        StudentSkillConfirmation(
            student_skill_id=sk.id,
            student_id=current_user.id,
            action="REJECT",
            previous_state=prev_state,
            new_state={"confirmation_status": sk.confirmation_status, "is_active": False},
            student_note=payload.reason,
        )
    )
    db.commit()
    return {"rejected": True, "skill_id": sk.id, "confirmation_status": sk.confirmation_status}
