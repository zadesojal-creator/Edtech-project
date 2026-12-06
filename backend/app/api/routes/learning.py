from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.entities import User
from app.models.gap_models import JobDescription, SkillGapAnalysis
from app.models.learning_models import (
    LearningPath,
    LearningPathHistory,
    LearningPathVersion,
    LearningResource,
    StudentLearningPreference,
)
from app.models.skill_models import Skill
from app.schemas.learning import (
    LearningGenerateRequest,
    LearningPreferenceUpdateRequest,
    ObjectiveAssessmentRequest,
    ObjectiveCompleteRequest,
    ObjectiveProgressUpdateRequest,
    ProjectEvidenceSubmitRequest,
    ResourceViewLogRequest,
)
from app.services.gap.analyzer import run_gap_analysis_for_student
from app.services.learning.resource_discovery import get_or_verify_resources_for_skills
from app.services.learning.roadmap_engine import (
    complete_objective,
    compute_cohort_learning_analytics,
    generate_or_update_learning_path,
    log_resource_view,
    record_assessment_result,
    serialize_learning_path,
    start_objective,
    submit_project_evidence,
    update_objective_progress,
    upsert_student_preferences,
)

router = APIRouter(prefix="/api/learning", tags=["learning-path"])


def _serialize_preferences(pref: StudentLearningPreference | None) -> dict:
    if not pref:
        return {
            "weekly_study_hours": None,
            "preferred_format": None,
            "preferred_languages": [],
            "target_completion_date": None,
            "academic_workload_level": None,
            "learning_goals": None,
            "status": "UNAVAILABLE",
        }
    return {
        "weekly_study_hours": pref.weekly_study_hours,
        "preferred_format": pref.preferred_format,
        "preferred_languages": pref.preferred_languages,
        "target_completion_date": pref.target_completion_date,
        "academic_workload_level": pref.academic_workload_level,
        "learning_goals": pref.learning_goals,
        "status": "CONFIGURED",
        "updated_at": pref.updated_at.isoformat() if pref.updated_at else None,
    }


@router.post("/generate")
async def generate_learning_path_endpoint(
    payload: LearningGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    analysis: SkillGapAnalysis | None = None
    if payload.gap_analysis_id:
        analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == payload.gap_analysis_id).first()
        if not analysis:
            raise HTTPException(status_code=404, detail="Gap analysis not found.")
        enforce_tenant_isolation(current_user.institution_id, analysis.institution_id)
        if analysis.student_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied to another student's gap analysis.")
    elif payload.job_description_id:
        jd = (
            db.query(JobDescription)
            .filter(JobDescription.id == payload.job_description_id, JobDescription.is_active.is_(True))
            .first()
        )
        if not jd:
            raise HTTPException(status_code=404, detail="Job description not found.")
        enforce_tenant_isolation(current_user.institution_id, jd.institution_id)
        try:
            gap_result = run_gap_analysis_for_student(db, current_user, jd)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == gap_result["analysis_id"]).first()
    else:
        analysis = (
            db.query(SkillGapAnalysis)
            .filter(
                SkillGapAnalysis.student_id == current_user.id,
                SkillGapAnalysis.is_latest.is_(True),
            )
            .order_by(SkillGapAnalysis.analyzed_at.desc())
            .first()
        )

    if not analysis:
        raise HTTPException(
            status_code=400,
            detail="No Skill Gap Analysis available yet. Run a Skill Gap Analysis first or provide a job_description_id.",
        )

    lp = await generate_or_update_learning_path(
        db=db,
        student=current_user,
        analysis=analysis,
        trigger_event="EXPLICIT_GENERATE",
        change_reason=payload.change_reason,
    )
    return serialize_learning_path(db, lp)


@router.get("/path")
def get_student_learning_path(
    path_id: str | None = Query(default=None),
    gap_analysis_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    pref = (
        db.query(StudentLearningPreference)
        .filter(StudentLearningPreference.student_id == current_user.id)
        .first()
    )
    query = db.query(LearningPath).filter(
        LearningPath.student_id == current_user.id,
        LearningPath.institution_id == current_user.institution_id,
        LearningPath.status == "ACTIVE",
    )
    if path_id:
        query = query.filter(LearningPath.id == path_id)
    elif gap_analysis_id:
        query = query.filter(LearningPath.gap_analysis_id == gap_analysis_id)

    paths = query.order_by(LearningPath.updated_at.desc()).all()
    if not paths:
        return {
            "active_path": None,
            "paths": [],
            "preferences": _serialize_preferences(pref),
        }

    serialized_paths = [serialize_learning_path(db, p) for p in paths]
    return {
        "active_path": serialized_paths[0],
        "paths": serialized_paths,
        "preferences": _serialize_preferences(pref),
    }


@router.get("/paths/{path_id}/history")
def get_learning_path_history(
    path_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    lp = db.query(LearningPath).filter(LearningPath.id == path_id).first()
    if not lp:
        raise HTTPException(status_code=404, detail="Learning path not found.")
    enforce_tenant_isolation(current_user.institution_id, lp.institution_id)
    if current_user.role == "student" and lp.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")

    versions = (
        db.query(LearningPathVersion)
        .filter(LearningPathVersion.learning_path_id == lp.id)
        .order_by(LearningPathVersion.version_number.desc())
        .all()
    )
    history = (
        db.query(LearningPathHistory)
        .filter(LearningPathHistory.learning_path_id == lp.id)
        .order_by(LearningPathHistory.recorded_at.desc())
        .all()
    )
    return {
        "learning_path_id": lp.id,
        "target_role": lp.target_role,
        "current_version": lp.current_version,
        "versions": [
            {
                "id": v.id,
                "version_number": v.version_number,
                "gap_analysis_id": v.gap_analysis_id,
                "change_reason": v.change_reason,
                "roadmap_snapshot": v.roadmap_snapshot,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in versions
        ],
        "history": [
            {
                "id": h.id,
                "version_number": h.version_number,
                "trigger_event": h.trigger_event,
                "change_summary": h.change_summary,
                "previous_progress_pct": h.previous_progress_pct,
                "new_progress_pct": h.new_progress_pct,
                "snapshot": h.snapshot,
                "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
            }
            for h in history
        ],
    }


@router.put("/preferences")
async def update_learning_preferences(
    payload: LearningPreferenceUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    pref = upsert_student_preferences(
        db=db,
        student=current_user,
        weekly_study_hours=payload.weekly_study_hours,
        preferred_format=payload.preferred_format,
        preferred_languages=payload.preferred_languages,
        target_completion_date=payload.target_completion_date,
        academic_workload_level=payload.academic_workload_level,
        learning_goals=payload.learning_goals,
    )
    db.commit()

    # Re-adapt the active path's schedule if one exists
    active_lp = (
        db.query(LearningPath)
        .filter(
            LearningPath.student_id == current_user.id,
            LearningPath.status == "ACTIVE",
        )
        .order_by(LearningPath.updated_at.desc())
        .first()
    )
    adapted = None
    if active_lp and active_lp.gap_analysis_id:
        analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == active_lp.gap_analysis_id).first()
        if analysis:
            updated_lp = await generate_or_update_learning_path(
                db=db,
                student=current_user,
                analysis=analysis,
                trigger_event="PREFERENCES_UPDATED",
                change_reason="Adapted weekly study schedule and resource ranking from updated learning preferences.",
            )
            adapted = serialize_learning_path(db, updated_lp)

    return {"preferences": _serialize_preferences(pref), "active_path": adapted}


@router.post("/objectives/{objective_id}/start")
def start_learning_objective_endpoint(
    objective_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        lp = start_objective(db, current_user, objective_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return serialize_learning_path(db, lp)


@router.post("/objectives/{objective_id}/resource-view")
def log_resource_view_endpoint(
    objective_id: str,
    payload: ResourceViewLogRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        act = log_resource_view(db, current_user, objective_id, payload.resource_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "activity_id": act.id,
        "activity_type": act.activity_type,
        "note": "Resource view recorded. Objective completion still requires completing exercises, assessments, or project evidence.",
    }


@router.put("/objectives/{objective_id}/progress")
def update_objective_progress_endpoint(
    objective_id: str,
    payload: ObjectiveProgressUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        lp = update_objective_progress(
            db=db,
            student=current_user,
            objective_id=objective_id,
            completed_exercises=payload.completed_exercises,
            actual_study_hours_delta=payload.actual_study_hours_delta,
            evidence_of_improvement=payload.evidence_of_improvement,
            student_confirmed=payload.student_confirmed,
            activity_note=payload.activity_note,
            evidence_url=payload.evidence_url,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_learning_path(db, lp)


@router.post("/objectives/{objective_id}/complete")
async def complete_objective_endpoint(
    objective_id: str,
    payload: ObjectiveCompleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        lp = await complete_objective(
            db=db,
            student=current_user,
            objective_id=objective_id,
            evidence_of_improvement=payload.evidence_of_improvement,
            hours_spent=payload.hours_spent,
            student_confirmed=payload.student_confirmed,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_learning_path(db, lp)


@router.post("/objectives/{objective_id}/assess")
async def record_objective_assessment_endpoint(
    objective_id: str,
    payload: ObjectiveAssessmentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        return await record_assessment_result(
            db=db,
            student=current_user,
            objective_id=objective_id,
            score=payload.score,
            max_score=payload.max_score,
            title=payload.title,
            feedback=payload.feedback,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{recommendation_id}/submit")
async def submit_project_evidence_endpoint(
    recommendation_id: str,
    payload: ProjectEvidenceSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        return await submit_project_evidence(
            db=db,
            student=current_user,
            recommendation_id=recommendation_id,
            repository_url=payload.repository_url,
            live_deployment_url=payload.live_deployment_url,
            description=payload.description,
            student_contribution=payload.student_contribution,
            hours_spent=payload.hours_spent,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/resources")
async def get_learning_resources(
    skill_name: str | None = Query(default=None),
    verify: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    if skill_name:
        skill = db.query(Skill).filter(Skill.canonical_name.ilike(skill_name.strip())).first()
        if not skill:
            return {"resources": []}
        res_map = await get_or_verify_resources_for_skills(
            db=db, skills=[skill], force_recheck=verify
        )
        if verify:
            db.commit()
        rows = res_map.get(skill.id, [])
    else:
        rows = (
            db.query(LearningResource)
            .order_by(LearningResource.skill_name.asc(), LearningResource.is_verified_accessible.desc())
            .limit(100)
            .all()
        )
    return {
        "resources": [
            {
                "id": r.id,
                "skill_name": r.skill_name,
                "title": r.title,
                "url": r.url,
                "provider": r.provider,
                "resource_type": r.resource_type,
                "cost_status": r.cost_status,
                "difficulty": r.difficulty,
                "is_verified_accessible": r.is_verified_accessible,
                "verification_note": r.verification_note,
                "last_checked_at": r.last_checked_at.isoformat() if r.last_checked_at else None,
            }
            for r in rows
        ]
    }


@router.post("/paths/{path_id}/regenerate")
async def regenerate_learning_path_endpoint(
    path_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    lp = db.query(LearningPath).filter(LearningPath.id == path_id).first()
    if not lp:
        raise HTTPException(status_code=404, detail="Learning path not found.")
    enforce_tenant_isolation(current_user.institution_id, lp.institution_id)
    if lp.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    if not lp.gap_analysis_id:
        raise HTTPException(status_code=400, detail="Learning path is not linked to a gap analysis.")

    analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == lp.gap_analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Linked gap analysis not found.")

    # Pick up latest gap analysis for the same job description if re-analyzed
    latest_for_jd = (
        db.query(SkillGapAnalysis)
        .filter(
            SkillGapAnalysis.student_id == current_user.id,
            SkillGapAnalysis.job_description_id == analysis.job_description_id,
            SkillGapAnalysis.is_latest.is_(True),
        )
        .first()
    )
    target_analysis = latest_for_jd or analysis
    updated = await generate_or_update_learning_path(
        db=db,
        student=current_user,
        analysis=target_analysis,
        trigger_event="MANUAL_REGENERATE",
        change_reason="Regenerated roadmap from latest persisted profile, gap analysis, and live resources.",
    )
    return serialize_learning_path(db, updated)


@router.get("/analytics/cohort")
def get_cohort_learning_analytics(
    department: str | None = Query(default=None),
    graduation_year: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    return compute_cohort_learning_analytics(
        db=db,
        institution_id=current_user.institution_id,
        department=department,
        graduation_year=graduation_year,
    )
