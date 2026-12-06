"""Dynamic, adaptive Personalized Learning Path Engine with closed-loop Skill & Gap re-evaluation."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.models.entities import User, VerificationAuditLog
from app.models.gap_models import JobDescription, SkillGapAnalysis, SkillGapResult
from app.models.learning_models import (
    LearningActivity,
    LearningAssessment,
    LearningModule,
    LearningObjective,
    LearningPath,
    LearningPathHistory,
    LearningPathVersion,
    LearningProjectRecommendation,
    LearningResource,
    StudentLearningPreference,
    StudentLearningProgress,
)
from app.models.skill_models import Skill, StudentAcademicDetail, StudentProfile, StudentProject, StudentSkill
from app.services.gap.analyzer import run_gap_analysis_for_student
from app.services.learning.prioritizer import (
    CANONICAL_STAGES,
    SKILL_PREREQUISITES,
    build_weekly_schedule,
    classify_stage_for_objective,
    compute_assessment_weaknesses,
    compute_objective_priority,
    compute_skill_demand_counts,
    estimate_objective_hours,
    topologically_order_skills,
)
from app.services.learning.resource_discovery import get_or_verify_resources_for_skills
from app.services.skills.dictionaries import get_or_create_skill
from app.services.skills.extractor import run_skill_extraction_pipeline
from app.services.skills.project_analyzer import map_project_technologies_and_skills, sanitize_optional_url


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_or_create_preference(db: Session, student: User) -> StudentLearningPreference | None:
    return (
        db.query(StudentLearningPreference)
        .filter(StudentLearningPreference.student_id == student.id)
        .first()
    )


def upsert_student_preferences(
    db: Session,
    student: User,
    weekly_study_hours: float | None = None,
    preferred_format: str | None = None,
    preferred_languages: list[str] | None = None,
    target_completion_date: str | None = None,
    academic_workload_level: str | None = None,
    learning_goals: str | None = None,
) -> StudentLearningPreference:
    pref = _get_or_create_preference(db, student)
    if pref is None:
        pref = StudentLearningPreference(
            institution_id=student.institution_id,
            student_id=student.id,
        )
        db.add(pref)

    if weekly_study_hours is not None:
        pref.weekly_study_hours = float(weekly_study_hours)
    if preferred_format is not None:
        pref.preferred_format = preferred_format.strip() or None
    if preferred_languages is not None:
        pref.preferred_languages = [x.strip() for x in preferred_languages if x.strip()]
    if target_completion_date is not None:
        pref.target_completion_date = target_completion_date.strip() or None
    if academic_workload_level is not None:
        pref.academic_workload_level = academic_workload_level.strip().upper() or None
    if learning_goals is not None:
        pref.learning_goals = learning_goals.strip() or None
    pref.updated_at = _utcnow()
    db.flush()
    return pref


def _build_dynamic_objective_content(
    gap_result: SkillGapResult,
    skill_name: str,
    target_role: str,
    prereqs: list[str],
    preferred_format: str | None,
) -> dict[str, Any]:
    """Generate gap-specific why/outcomes/exercises/assessment/completion criteria dynamically."""
    actual = gap_result.actual_label
    target = gap_result.required_label
    req_type = gap_result.requirement_type.lower()

    if gap_result.gap_category == "INSUFFICIENT_EVIDENCE":
        why = (
            f"'{skill_name}' is {req_type} for {target_role} (min {target}), and while mentioned in your profile, "
            f"it currently lacks verifiable implementation/assessment proof."
        )
        outcomes = [
            f"Demonstrate verifiable {skill_name} competency at {target} level.",
            f"Produce documented code, architecture notes, and automated checks using {skill_name}.",
        ]
        exercises = [
            f"Build a standalone verifiable module applying {skill_name} core patterns.",
            f"Write unit/integration tests validating {skill_name} behavior and push to GitHub.",
        ]
        assessment_criteria = [
            f"Pass technical verification / evaluation >= 70% on {skill_name}.",
            f"Submit public repository or verifiable work artifact exercising {skill_name}.",
        ]
    elif gap_result.gap_category in {"MISSING", "MISSING_REQUIRED", "MISSING_PREFERRED"}:
        why = (
            f"'{skill_name}' is a {req_type} skill for {target_role} requiring {target} proficiency, "
            f"currently absent from your verified skill profile."
        )
        outcomes = [
            f"Learn core syntax, abstractions, and mental models of {skill_name}.",
            f"Apply {skill_name} in at least one end-to-end deliverable reaching {target} readiness.",
        ]
        exercises = [
            f"Complete guided documentation walkthrough for {skill_name} ({preferred_format or 'official docs'}).",
            f"Implement a scoped practice task in {skill_name} with clear inputs, error handling, and tests.",
            f"Integrate {skill_name} into a {target_role}-aligned mini-project.",
        ]
        assessment_criteria = [
            f"Score >= 70% on {skill_name} readiness assessment or pass project verification.",
            f"Demonstrate core {skill_name} concepts without boilerplate copy-pasting.",
        ]
    else:
        why = (
            f"Raise '{skill_name}' from current {actual} proficiency to target {target} proficiency "
            f"required for {target_role}."
        )
        outcomes = [
            f"Close the {gap_result.proficiency_gap or 1}-level gap in {skill_name} ({actual} -> {target}).",
            f"Apply production patterns, performance tuning, and testing in {skill_name}.",
        ]
        exercises = [
            f"Refactor or extend an existing workflow using advanced {skill_name} patterns.",
            f"Add edge-case handling, profiling/optimization, and automated tests for {skill_name}.",
        ]
        assessment_criteria = [
            f"Achieve >= 75% on {skill_name} ({target}-level) verification or review.",
            f"Document measurable improvement in a repository or assessment.",
        ]

    if prereqs:
        outcomes.insert(0, f"Connect prerequisite foundation ({', '.join(prereqs)}) directly into {skill_name}.")

    completion_conditions = [
        "Complete at least 1 practical exercise or verified project submission",
        f"Record concrete improvement evidence or pass {skill_name} assessment (>= 70%)",
        "Opening a learning resource alone does NOT complete this objective",
    ]
    return {
        "why_skill_matters": why,
        "learning_outcomes": outcomes,
        "practical_exercises": exercises,
        "assessment_criteria": assessment_criteria,
        "completion_conditions": completion_conditions,
    }


def _synthesize_project_recommendations(
    db: Session,
    learning_path: LearningPath,
    student: User,
    ordered_items: list[dict[str, Any]],
    target_role: str,
) -> list[LearningProjectRecommendation]:
    """
    Dynamically synthesize multi-skill mini-projects directly from this student's top gap skills.
    Preserves already submitted projects by matching skill signature.
    """
    existing = (
        db.query(LearningProjectRecommendation)
        .filter(LearningProjectRecommendation.learning_path_id == learning_path.id)
        .all()
    )
    existing_submitted = [p for p in existing if p.status == "SUBMITTED"]
    # Clear unsubmitted recommendations before generating fresh gap-aligned ones
    for p in existing:
        if p.status != "SUBMITTED":
            db.delete(p)
    db.flush()

    actionable = [it for it in ordered_items if not it.get("is_resolved")]
    if not actionable:
        return existing_submitted

    # Build up to 2 cohesive project clusters from top prioritized gap skills
    clusters: list[list[dict[str, Any]]] = []
    high_or_med = sorted(actionable, key=lambda x: (-x["priority_score"], x["order_index"]))
    if high_or_med[:3]:
        clusters.append(high_or_med[:3])
    if len(high_or_med) > 3:
        clusters.append(high_or_med[3:6])

    created: list[LearningProjectRecommendation] = list(existing_submitted)
    already_submitted_titles = {p.title for p in existing_submitted}

    for idx, cluster in enumerate(clusters, start=1):
        skill_names = [c["skill_name"] for c in cluster]
        skill_join = " + ".join(skill_names)
        title = f"{target_role} Capstone {idx}: {skill_join} Integration"
        if title in already_submitted_titles:
            continue

        top_gap = cluster[0]
        problem = (
            f"Design and build a verifiable {target_role} application component combining {skill_join}. "
            f"Directly addresses your top priority gap(s) ({', '.join(skill_names)}) identified in your "
            f"Industry Skill Gap Analysis."
        )
        deliverables = [
            f"Public GitHub repository with clean README documenting architecture for {skill_join}",
            f"Working implementation exercising {', '.join(skill_names)} together",
            "Automated test suite covering core paths and edge cases",
        ]
        milestones = [
            f"Milestone 1: Setup workspace & prerequisite scaffolding ({skill_names[0]})",
            f"Milestone 2: Core implementation integrating {', '.join(skill_names)}",
            "Milestone 3: Verification tests, documentation & live submission to SkillBridge",
        ]
        eval_criteria = [
            f"Repository verifies real usage of {sk} in codebase" for sk in skill_names
        ] + ["Includes documentation (README) and automated tests"]

        hours = round(sum(min(6.0, float(c["estimated_hours"]) * 0.6) for c in cluster), 1)
        proj = LearningProjectRecommendation(
            learning_path_id=learning_path.id,
            objective_id=top_gap.get("objective_id"),
            student_id=student.id,
            title=title,
            problem_statement=problem,
            required_skills=skill_names,
            expected_deliverables=deliverables,
            milestones=milestones,
            evaluation_criteria=eval_criteria,
            difficulty="ADVANCED" if any(c["target_proficiency"] in {"ADVANCED", "EXPERT"} for c in cluster) else "INTERMEDIATE",
            estimated_hours=max(6.0, hours),
            status="RECOMMENDED",
        )
        db.add(proj)
        created.append(proj)

    db.flush()
    return created


def _recompute_path_rollups(db: Session, learning_path: LearningPath) -> None:
    """Recompute module statuses, overall_progress_pct, total_estimated_hours, and total_actual_hours."""
    latest_ver = (
        db.query(LearningPathVersion)
        .filter(
            LearningPathVersion.learning_path_id == learning_path.id,
            LearningPathVersion.version_number == learning_path.current_version,
        )
        .first()
    )
    if not latest_ver:
        return

    modules = (
        db.query(LearningModule)
        .filter(LearningModule.version_id == latest_ver.id)
        .order_by(LearningModule.stage_order.asc())
        .all()
    )
    all_objs = (
        db.query(LearningObjective)
        .join(LearningModule, LearningModule.id == LearningObjective.module_id)
        .filter(LearningModule.version_id == latest_ver.id)
        .all()
    )
    progress_rows = (
        db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id.in_([o.id for o in all_objs]))
        .all()
    ) if all_objs else []
    prog_by_obj = {p.objective_id: p for p in progress_rows}

    total_est = 0.0
    total_act = 0.0
    completed_count = 0

    objs_by_mod: dict[str, list[LearningObjective]] = {}
    for o in all_objs:
        objs_by_mod.setdefault(o.module_id, []).append(o)
        total_est += float(o.estimated_hours or 0.0)
        pr = prog_by_obj.get(o.id)
        if pr and pr.actual_study_hours:
            total_act += float(pr.actual_study_hours)
        if o.status == "COMPLETED":
            completed_count += 1

    for mod in modules:
        m_objs = objs_by_mod.get(mod.id, [])
        if m_objs:
            if all(o.status == "COMPLETED" for o in m_objs):
                mod.status = "COMPLETED"
            elif any(o.status in {"IN_PROGRESS", "COMPLETED"} for o in m_objs):
                mod.status = "IN_PROGRESS"
            else:
                mod.status = "NOT_STARTED"
        elif mod.stage_name == "Project development":
            projs = (
                db.query(LearningProjectRecommendation)
                .filter(LearningProjectRecommendation.learning_path_id == learning_path.id)
                .all()
            )
            if projs and all(p.status == "SUBMITTED" for p in projs):
                mod.status = "COMPLETED"
            elif any(p.status == "SUBMITTED" for p in projs):
                mod.status = "IN_PROGRESS"
            else:
                mod.status = "NOT_STARTED"

    learning_path.total_estimated_hours = round(total_est, 1)
    learning_path.total_actual_hours = round(total_act, 1)
    learning_path.overall_progress_pct = round(
        (completed_count / len(all_objs)) * 100.0, 1
    ) if all_objs else 100.0
    learning_path.updated_at = _utcnow()
    db.flush()


async def generate_or_update_learning_path(
    db: Session,
    student: User,
    analysis: SkillGapAnalysis,
    trigger_event: str = "GAP_ANALYSIS_GENERATED",
    change_reason: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> LearningPath:
    """
    Build or adapt a personalized versioned LearningPath directly from persisted:
    - SkillGapAnalysis & SkillGapResults
    - StudentLearningPreference
    - Active industry demand & prerequisite graph
    - Assessment history
    - Verified live learning resources
    """
    pref = _get_or_create_preference(db, student)
    gap_results = (
        db.query(SkillGapResult)
        .filter(SkillGapResult.analysis_id == analysis.id)
        .all()
    )

    # Check for an existing active LearningPath for this student + job_description or target_role
    existing_path = (
        db.query(LearningPath)
        .filter(
            LearningPath.student_id == student.id,
            LearningPath.target_role == analysis.target_role_title,
            LearningPath.status == "ACTIVE",
        )
        .order_by(LearningPath.updated_at.desc())
        .first()
    )

    # Carry forward prior objective progress & resolved skills from the previous version
    prev_progress_by_skill: dict[str, dict[str, Any]] = {}
    prev_skill_ids_in_path: set[str] = set()
    prev_progress_pct = 0.0

    if existing_path:
        prev_progress_pct = float(existing_path.overall_progress_pct or 0.0)
        prev_ver = (
            db.query(LearningPathVersion)
            .filter(
                LearningPathVersion.learning_path_id == existing_path.id,
                LearningPathVersion.version_number == existing_path.current_version,
            )
            .first()
        )
        if prev_ver:
            prev_objs = (
                db.query(LearningObjective)
                .join(LearningModule, LearningModule.id == LearningObjective.module_id)
                .filter(LearningModule.version_id == prev_ver.id)
                .all()
            )
            prev_progs = {
                p.objective_id: p
                for p in db.query(StudentLearningProgress)
                .filter(StudentLearningProgress.objective_id.in_([o.id for o in prev_objs]))
                .all()
            } if prev_objs else {}
            for po in prev_objs:
                prev_skill_ids_in_path.add(po.skill_id)
                pr = prev_progs.get(po.id)
                prev_progress_by_skill[po.skill_id] = {
                    "status": po.status,
                    "actual_study_hours": pr.actual_study_hours if pr else None,
                    "completed_exercises": list(pr.completed_exercises or []) if pr else [],
                    "evidence_of_improvement": pr.evidence_of_improvement if pr else None,
                    "student_confirmed": pr.student_confirmed if pr else False,
                    "started_at": pr.started_at if pr else None,
                    "completed_at": pr.completed_at if pr else None,
                }

    actionable_gaps = [g for g in gap_results if g.gap_category != "MEETING_REQUIREMENT"]
    resolved_gaps = [
        g for g in gap_results
        if g.gap_category == "MEETING_REQUIREMENT" and g.skill_id in prev_skill_ids_in_path
    ]

    demand_counts = compute_skill_demand_counts(db)
    weak_assessments = compute_assessment_weaknesses(db, student.id)

    # Determine prerequisite leverage among the actionable gap skill names
    actionable_names = set()
    skills_by_id: dict[str, Skill] = {}
    for g in actionable_gaps + resolved_gaps:
        sk = g.skill or db.query(Skill).filter(Skill.id == g.skill_id).first()
        if sk:
            skills_by_id[sk.id] = sk
            if g in actionable_gaps:
                actionable_names.add(sk.canonical_name)

    prereq_of_counts: dict[str, int] = {}
    for dep_name in actionable_names:
        for req_name in SKILL_PREREQUISITES.get(dep_name, []):
            if req_name in actionable_names:
                prereq_of_counts[req_name] = prereq_of_counts.get(req_name, 0) + 1

    # Verify/discover real resources for all involved skills
    await get_or_verify_resources_for_skills(
        db=db,
        skills=list(skills_by_id.values()),
        preferred_format=pref.preferred_format if pref else None,
        http_client=http_client,
    )

    raw_items: list[dict[str, Any]] = []
    for g in actionable_gaps:
        sk = skills_by_id.get(g.skill_id)
        sk_name = sk.canonical_name if sk else g.original_required_term
        p_score, p_label, p_rationale = compute_objective_priority(
            gap_result=g,
            demand_count=demand_counts.get(g.skill_id, 0),
            prerequisite_of_count=prereq_of_counts.get(sk_name, 0),
            has_weak_assessment=g.skill_id in weak_assessments,
            skill_name=sk_name,
        )
        stage_name = classify_stage_for_objective(g, sk_name, prereq_of_counts.get(sk_name, 0) > 0)
        est_hours = estimate_objective_hours(
            g, academic_workload_level=pref.academic_workload_level if pref else None
        )
        prereqs = [p for p in SKILL_PREREQUISITES.get(sk_name, []) if p in actionable_names]
        content = _build_dynamic_objective_content(
            gap_result=g,
            skill_name=sk_name,
            target_role=analysis.target_role_title,
            prereqs=prereqs,
            preferred_format=pref.preferred_format if pref else None,
        )
        raw_items.append(
            {
                "gap_result": g,
                "skill": sk,
                "skill_id": g.skill_id,
                "skill_name": sk_name,
                "current_proficiency": g.actual_label,
                "target_proficiency": g.required_label,
                "priority_score": p_score,
                "priority_label": p_label,
                "priority_rationale": p_rationale,
                "stage_name": stage_name,
                "estimated_hours": est_hours,
                "prerequisite_skills": prereqs,
                "is_resolved": False,
                **content,
            }
        )

    ordered_items = topologically_order_skills(raw_items)

    # Append previously active objectives that were resolved in this adaptation as COMPLETED milestones
    for rg in resolved_gaps:
        sk = skills_by_id.get(rg.skill_id)
        sk_name = sk.canonical_name if sk else rg.original_required_term
        ordered_items.append(
            {
                "gap_result": rg,
                "skill": sk,
                "skill_id": rg.skill_id,
                "skill_name": sk_name,
                "current_proficiency": rg.actual_label,
                "target_proficiency": rg.required_label,
                "priority_score": 0.0,
                "priority_label": "LOW",
                "priority_rationale": f"{sk_name} now meets {rg.required_label} requirement based on verified evidence.",
                "why_skill_matters": f"Verified readiness milestone achieved for {analysis.target_role_title}.",
                "prerequisite_skills": [],
                "learning_outcomes": [f"Target {rg.required_label} proficiency demonstrated in {sk_name}."],
                "practical_exercises": ["Verified via updated Skill Profile & Gap Analysis"],
                "assessment_criteria": ["Gap Analysis category: MEETING_REQUIREMENT"],
                "completion_conditions": ["Verified by updated Skill Profiling + Gap Analysis"],
                "stage_name": "Assessment and revision",
                "estimated_hours": 2.0,
                "is_resolved": True,
            }
        )

    for idx, item in enumerate(ordered_items, start=1):
        item["order_index"] = idx

    weekly_schedule = build_weekly_schedule(
        [it for it in ordered_items if not it["is_resolved"]], pref
    )

    if existing_path is None:
        learning_path = LearningPath(
            institution_id=student.institution_id,
            student_id=student.id,
            gap_analysis_id=analysis.id,
            target_role=analysis.target_role_title,
            current_version=1,
            overall_progress_pct=0.0,
            total_estimated_hours=0.0,
            total_actual_hours=0.0,
            weekly_schedule=weekly_schedule,
            status="ACTIVE",
        )
        db.add(learning_path)
        db.flush()
        new_version_num = 1
    else:
        learning_path = existing_path
        learning_path.gap_analysis_id = analysis.id
        learning_path.current_version = int(existing_path.current_version or 1) + 1
        learning_path.weekly_schedule = weekly_schedule
        new_version_num = learning_path.current_version
        db.flush()

    resolved_names = [it["skill_name"] for it in ordered_items if it["is_resolved"]]
    reason = change_reason or (
        f"Adaptive update v{new_version_num}: {len([i for i in ordered_items if not i['is_resolved']])} active gap objective(s)"
        + (f", resolved {', '.join(resolved_names)}" if resolved_names else "")
    )
    version = LearningPathVersion(
        learning_path_id=learning_path.id,
        version_number=new_version_num,
        gap_analysis_id=analysis.id,
        change_reason=reason,
        roadmap_snapshot={},
    )
    db.add(version)
    db.flush()

    # Group objectives into only relevant stages from CANONICAL_STAGES
    objs_by_stage: dict[str, list[dict[str, Any]]] = {}
    for item in ordered_items:
        objs_by_stage.setdefault(item["stage_name"], []).append(item)

    # Ensure Project development stage exists when we have actionable multi-skill project recommendations
    has_actionable = any(not it["is_resolved"] for it in ordered_items)

    for stage_name, stage_order in CANONICAL_STAGES:
        stage_items = objs_by_stage.get(stage_name, [])
        if not stage_items and not (stage_name == "Project development" and has_actionable):
            continue

        mod_hours = round(sum(float(i["estimated_hours"]) for i in stage_items), 1)
        module = LearningModule(
            learning_path_id=learning_path.id,
            version_id=version.id,
            stage_name=stage_name,
            stage_order=stage_order,
            title=f"{stage_name} — {analysis.target_role_title}",
            estimated_hours=mod_hours,
            status="NOT_STARTED",
        )
        db.add(module)
        db.flush()

        for item in stage_items:
            prev_state = prev_progress_by_skill.get(item["skill_id"], {})
            if item["is_resolved"]:
                obj_status = "COMPLETED"
            elif prev_state.get("status") in {"IN_PROGRESS", "COMPLETED"}:
                obj_status = prev_state["status"]
            else:
                obj_status = "NOT_STARTED"

            obj = LearningObjective(
                learning_path_id=learning_path.id,
                module_id=module.id,
                skill_id=item["skill_id"],
                skill_name=item["skill_name"],
                current_proficiency=item["current_proficiency"],
                target_proficiency=item["target_proficiency"],
                priority_score=item["priority_score"],
                priority_label=item["priority_label"],
                priority_rationale=item["priority_rationale"],
                why_skill_matters=item["why_skill_matters"],
                prerequisite_skills=item["prerequisite_skills"],
                learning_outcomes=item["learning_outcomes"],
                practical_exercises=item["practical_exercises"],
                assessment_criteria=item["assessment_criteria"],
                completion_conditions=item["completion_conditions"],
                estimated_hours=item["estimated_hours"],
                status=obj_status,
                order_index=item["order_index"],
            )
            db.add(obj)
            db.flush()
            item["objective_id"] = obj.id

            progress = StudentLearningProgress(
                objective_id=obj.id,
                student_id=student.id,
                status=obj_status,
                started_at=prev_state.get("started_at") or (_utcnow() if obj_status != "NOT_STARTED" else None),
                completed_at=prev_state.get("completed_at") or (_utcnow() if obj_status == "COMPLETED" else None),
                actual_study_hours=prev_state.get("actual_study_hours"),
                completed_exercises=prev_state.get("completed_exercises", []),
                evidence_of_improvement=prev_state.get("evidence_of_improvement") or (
                    "Resolved automatically after verified profile improvement" if item["is_resolved"] else None
                ),
                student_confirmed=bool(prev_state.get("student_confirmed", item["is_resolved"])),
            )
            db.add(progress)

    _synthesize_project_recommendations(
        db=db,
        learning_path=learning_path,
        student=student,
        ordered_items=ordered_items,
        target_role=analysis.target_role_title,
    )
    _recompute_path_rollups(db, learning_path)

    # Save snapshot in version & history log
    snapshot = {
        "version": new_version_num,
        "target_role": learning_path.target_role,
        "overall_progress_pct": learning_path.overall_progress_pct,
        "total_estimated_hours": learning_path.total_estimated_hours,
        "active_skills": [it["skill_name"] for it in ordered_items if not it["is_resolved"]],
        "resolved_skills": resolved_names,
    }
    version.roadmap_snapshot = snapshot

    db.add(
        LearningPathHistory(
            learning_path_id=learning_path.id,
            student_id=student.id,
            version_number=new_version_num,
            trigger_event=trigger_event,
            change_summary=reason,
            previous_progress_pct=prev_progress_pct,
            new_progress_pct=learning_path.overall_progress_pct,
            snapshot=snapshot,
        )
    )
    db.add(
        VerificationAuditLog(
            institution_id=student.institution_id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="LEARNING_PATH_GENERATED" if new_version_num == 1 else "LEARNING_PATH_ADAPTED",
            entity_type="LearningPath",
            entity_id=learning_path.id,
            new_state={
                "version": new_version_num,
                "trigger": trigger_event,
                "target_role": learning_path.target_role,
            },
            reason=reason,
        )
    )
    db.commit()
    db.refresh(learning_path)
    return learning_path


def _assert_objective_owner(db: Session, student: User, objective_id: str) -> tuple[LearningObjective, LearningPath]:
    obj = db.query(LearningObjective).filter(LearningObjective.id == objective_id).first()
    if not obj:
        raise LookupError("Learning objective not found.")
    path = db.query(LearningPath).filter(LearningPath.id == obj.learning_path_id).first()
    if not path:
        raise LookupError("Parent learning path not found.")
    if path.institution_id != student.institution_id or path.student_id != student.id:
        raise PermissionError("Access denied to another student's learning objective.")
    return obj, path


def start_objective(db: Session, student: User, objective_id: str) -> LearningPath:
    obj, path = _assert_objective_owner(db, student, objective_id)
    prog = (
        db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id == obj.id)
        .first()
    )
    if prog is None:
        prog = StudentLearningProgress(objective_id=obj.id, student_id=student.id)
        db.add(prog)

    if obj.status == "NOT_STARTED":
        obj.status = "IN_PROGRESS"
        prog.status = "IN_PROGRESS"
        prog.started_at = prog.started_at or _utcnow()

    db.add(
        LearningActivity(
            objective_id=obj.id,
            student_id=student.id,
            activity_type="OBJECTIVE_STARTED",
            title=f"Started {obj.skill_name} learning objective",
            description=f"Moved from {obj.current_proficiency} toward {obj.target_proficiency}.",
        )
    )
    _recompute_path_rollups(db, path)
    db.commit()
    return path


def log_resource_view(db: Session, student: User, objective_id: str, resource_id: str) -> LearningActivity:
    """
    Log when a student opens/views a learning resource.
    Crucial: Viewing or clicking a resource NEVER marks an objective as COMPLETED.
    """
    obj, _ = _assert_objective_owner(db, student, objective_id)
    res = db.query(LearningResource).filter(LearningResource.id == resource_id).first()
    if not res:
        raise LookupError("Learning resource not found.")
    act = LearningActivity(
        objective_id=obj.id,
        student_id=student.id,
        activity_type="RESOURCE_VIEWED",
        title=f"Viewed resource: {res.title}",
        evidence_url=res.url,
    )
    db.add(act)
    db.commit()
    return act


def update_objective_progress(
    db: Session,
    student: User,
    objective_id: str,
    completed_exercises: list[str] | None = None,
    actual_study_hours_delta: float | None = None,
    evidence_of_improvement: str | None = None,
    student_confirmed: bool | None = None,
    activity_note: str | None = None,
    evidence_url: str | None = None,
) -> LearningPath:
    obj, path = _assert_objective_owner(db, student, objective_id)
    prog = (
        db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id == obj.id)
        .first()
    )
    if prog is None:
        prog = StudentLearningProgress(objective_id=obj.id, student_id=student.id)
        db.add(prog)

    if obj.status == "NOT_STARTED":
        obj.status = "IN_PROGRESS"
        prog.status = "IN_PROGRESS"
        prog.started_at = prog.started_at or _utcnow()

    if completed_exercises is not None:
        merged = list(dict.fromkeys([*(prog.completed_exercises or []), *[x.strip() for x in completed_exercises if x.strip()]]))
        prog.completed_exercises = merged

    if actual_study_hours_delta is not None and actual_study_hours_delta > 0:
        prog.actual_study_hours = round(float(prog.actual_study_hours or 0.0) + float(actual_study_hours_delta), 2)

    if evidence_of_improvement is not None and evidence_of_improvement.strip():
        prog.evidence_of_improvement = evidence_of_improvement.strip()

    if student_confirmed is not None:
        prog.student_confirmed = bool(student_confirmed)

    sanitized_url = sanitize_optional_url(evidence_url) if evidence_url else None
    db.add(
        LearningActivity(
            objective_id=obj.id,
            student_id=student.id,
            activity_type="PROGRESS_UPDATE",
            title=f"Logged progress on {obj.skill_name}",
            description=activity_note or evidence_of_improvement,
            evidence_url=sanitized_url,
            hours_spent=actual_study_hours_delta,
        )
    )
    _recompute_path_rollups(db, path)
    db.commit()
    return path


async def complete_objective(
    db: Session,
    student: User,
    objective_id: str,
    evidence_of_improvement: str | None = None,
    hours_spent: float | None = None,
    student_confirmed: bool = True,
    http_client: httpx.AsyncClient | None = None,
) -> LearningPath:
    """
    Enforce completion conditions before marking an objective COMPLETED:
    Must have at least one completed exercise OR a submitted project for this path
    OR a passing assessment (>=70%) OR explicit non-empty improvement evidence + confirmation.
    """
    obj, path = _assert_objective_owner(db, student, objective_id)
    prog = (
        db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id == obj.id)
        .first()
    )
    if prog is None:
        prog = StudentLearningProgress(objective_id=obj.id, student_id=student.id)
        db.add(prog)

    if evidence_of_improvement and evidence_of_improvement.strip():
        prog.evidence_of_improvement = evidence_of_improvement.strip()
    if hours_spent is not None and hours_spent > 0:
        prog.actual_study_hours = round(float(prog.actual_study_hours or 0.0) + float(hours_spent), 2)

    passed_assessment = (
        db.query(LearningAssessment)
        .filter(
            LearningAssessment.objective_id == obj.id,
            LearningAssessment.student_id == student.id,
            LearningAssessment.passed.is_(True),
        )
        .first()
    )
    submitted_proj = (
        db.query(LearningProjectRecommendation)
        .filter(
            LearningProjectRecommendation.learning_path_id == path.id,
            LearningProjectRecommendation.student_id == student.id,
            LearningProjectRecommendation.status == "SUBMITTED",
        )
        .first()
    )

    has_exercises = len(prog.completed_exercises or []) > 0
    has_written_evidence = bool((prog.evidence_of_improvement or "").strip()) and bool(student_confirmed)

    if not (has_exercises or passed_assessment or submitted_proj or has_written_evidence):
        raise ValueError(
            "Completion conditions not met: opening resources alone cannot complete an objective. "
            "Complete at least one exercise, pass an assessment (>=70%), submit project evidence, "
            "or provide written improvement evidence with confirmation."
        )

    obj.status = "COMPLETED"
    prog.status = "COMPLETED"
    prog.started_at = prog.started_at or _utcnow()
    prog.completed_at = _utcnow()
    prog.student_confirmed = bool(student_confirmed)

    db.add(
        LearningActivity(
            objective_id=obj.id,
            student_id=student.id,
            activity_type="OBJECTIVE_COMPLETED",
            title=f"Completed objective: {obj.skill_name}",
            description=prog.evidence_of_improvement or "Completion criteria verified.",
            hours_spent=hours_spent,
        )
    )
    _recompute_path_rollups(db, path)

    # Record completion milestone in LearningPathHistory
    db.add(
        LearningPathHistory(
            learning_path_id=path.id,
            student_id=student.id,
            version_number=path.current_version,
            trigger_event="OBJECTIVE_COMPLETED",
            change_summary=f"Completed objective '{obj.skill_name}' ({path.overall_progress_pct}% overall progress).",
            previous_progress_pct=path.overall_progress_pct,
            new_progress_pct=path.overall_progress_pct,
            snapshot={"completed_skill": obj.skill_name, "overall_progress_pct": path.overall_progress_pct},
        )
    )
    db.commit()
    return path


async def _trigger_closed_loop_adaptation(
    db: Session,
    student: User,
    path: LearningPath,
    trigger_event: str,
    change_reason: str,
    assessment_inputs: list[dict[str, Any]] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> LearningPath:
    """Re-run Student Skill Profiling -> Industry Gap Analysis -> Adaptive Learning Path."""
    run_skill_extraction_pipeline(db, student, assessment_inputs=assessment_inputs)
    if path.gap_analysis_id:
        prior_analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == path.gap_analysis_id).first()
        if prior_analysis and prior_analysis.job_description:
            gap_dict = run_gap_analysis_for_student(db, student, prior_analysis.job_description)
            new_analysis = db.query(SkillGapAnalysis).filter(SkillGapAnalysis.id == gap_dict["analysis_id"]).first()
            if new_analysis:
                return await generate_or_update_learning_path(
                    db=db,
                    student=student,
                    analysis=new_analysis,
                    trigger_event=trigger_event,
                    change_reason=change_reason,
                    http_client=http_client,
                )
    _recompute_path_rollups(db, path)
    db.commit()
    return path


async def submit_project_evidence(
    db: Session,
    student: User,
    recommendation_id: str,
    repository_url: str,
    live_deployment_url: str | None = None,
    description: str | None = None,
    student_contribution: str | None = None,
    hours_spent: float | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """
    Persist submitted project evidence into StudentProject + map technologies, then execute
    the full closed loop: Skill Profiling -> Gap Re-analysis -> Adaptive Learning Path update.
    """
    rec = db.query(LearningProjectRecommendation).filter(LearningProjectRecommendation.id == recommendation_id).first()
    if not rec:
        raise LookupError("Project recommendation not found.")
    path = db.query(LearningPath).filter(LearningPath.id == rec.learning_path_id).first()
    if not path or path.student_id != student.id or path.institution_id != student.institution_id:
        raise PermissionError("Access denied.")

    clean_repo = sanitize_optional_url(repository_url)
    if not clean_repo:
        raise ValueError("A valid public repository URL is required.")
    clean_live = sanitize_optional_url(live_deployment_url) if live_deployment_url else None

    student_project = StudentProject(
        institution_id=student.institution_id,
        student_id=student.id,
        title=rec.title,
        description=description or rec.problem_statement,
        repository_url=clean_repo,
        live_deployment_url=clean_live,
        student_contribution=student_contribution or "Built end-to-end learning capstone project with tests and README.",
        project_category="LEARNING_CAPSTONE",
        project_status="COMPLETED",
        source="LEARNING_PATH",
        supporting_evidence={"learning_path_id": path.id, "recommendation_id": rec.id, "repository_url": clean_repo},
        has_documentation=True,
        has_tests=True,
        has_live_deployment=bool(clean_live),
    )
    db.add(student_project)
    db.flush()

    map_project_technologies_and_skills(
        db=db,
        project=student_project,
        explicit_technologies=list(rec.required_skills or []),
    )

    rec.status = "SUBMITTED"
    rec.submitted_repo_url = clean_repo
    rec.submitted_project_id = student_project.id

    if rec.objective_id:
        db.add(
            LearningActivity(
                objective_id=rec.objective_id,
                student_id=student.id,
                activity_type="PROJECT_SUBMITTED",
                title=f"Submitted project: {rec.title}",
                description=description or rec.problem_statement,
                evidence_url=clean_repo,
                hours_spent=hours_spent,
            )
        )
        prog = (
            db.query(StudentLearningProgress)
            .filter(StudentLearningProgress.objective_id == rec.objective_id)
            .first()
        )
        if prog:
            prog.evidence_of_improvement = f"Submitted project repository: {clean_repo}"
            if hours_spent:
                prog.actual_study_hours = round(float(prog.actual_study_hours or 0.0) + float(hours_spent), 2)

    db.flush()
    adapted_path = await _trigger_closed_loop_adaptation(
        db=db,
        student=student,
        path=path,
        trigger_event="PROJECT_SUBMITTED",
        change_reason=f"Adapted after capstone project submission '{rec.title}' covering {', '.join(rec.required_skills or [])}.",
        http_client=http_client,
    )
    return {
        "submitted_project_id": student_project.id,
        "learning_path": serialize_learning_path(db, adapted_path),
    }


async def record_assessment_result(
    db: Session,
    student: User,
    objective_id: str,
    score: float,
    max_score: float = 100.0,
    title: str | None = None,
    feedback: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """
    Record a technical assessment score for a learning objective, feed verified evidence
    into the Skill Profiling Agent (if passed), and adapt the Learning Path.
    """
    obj, path = _assert_objective_owner(db, student, objective_id)
    if max_score <= 0:
        raise ValueError("max_score must be positive.")

    pct = round((float(score) / float(max_score)) * 100.0, 1)
    passed = pct >= 70.0
    assess = LearningAssessment(
        objective_id=obj.id,
        student_id=student.id,
        skill_id=obj.skill_id,
        title=title or f"{obj.skill_name} Readiness Check",
        score=float(score),
        max_score=float(max_score),
        passed=passed,
        status="PASSED" if passed else "NEEDS_REVISION",
        feedback=feedback or (
            f"Passed ({pct}%) — ready to advance."
            if passed
            else f"Scored {pct}% (<70%) — skill remains prioritized for revision."
        ),
    )
    db.add(assess)
    db.flush()

    db.add(
        LearningActivity(
            objective_id=obj.id,
            student_id=student.id,
            activity_type="ASSESSMENT_COMPLETED",
            title=f"Assessment '{assess.title}': {pct}% ({assess.status})",
            description=assess.feedback,
        )
    )

    prog = (
        db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id == obj.id)
        .first()
    )
    if passed:
        obj.status = "COMPLETED"
        if prog:
            prog.status = "COMPLETED"
            prog.completed_at = _utcnow()
            prog.student_confirmed = True
            prog.evidence_of_improvement = f"Passed assessment '{assess.title}' with {pct}%."
    else:
        if obj.status == "NOT_STARTED":
            obj.status = "IN_PROGRESS"
        if prog:
            prog.status = "IN_PROGRESS"
            prog.started_at = prog.started_at or _utcnow()

    db.flush()

    assessment_inputs = None
    if passed:
        assessment_inputs = [
            {
                "skill": obj.skill_name,
                "score": pct,
                "assessment_id": assess.id,
                "title": assess.title,
            }
        ]

    adapted_path = await _trigger_closed_loop_adaptation(
        db=db,
        student=student,
        path=path,
        trigger_event="ASSESSMENT_PASSED" if passed else "ASSESSMENT_FAILED",
        change_reason=f"Assessment '{assess.title}' scored {pct}% ({assess.status}) for {obj.skill_name}.",
        assessment_inputs=assessment_inputs,
        http_client=http_client,
    )
    return {
        "assessment": {
            "id": assess.id,
            "objective_id": assess.objective_id,
            "skill_name": obj.skill_name,
            "title": assess.title,
            "score": assess.score,
            "max_score": assess.max_score,
            "percentage": pct,
            "passed": assess.passed,
            "status": assess.status,
            "feedback": assess.feedback,
            "assessed_at": assess.assessed_at.isoformat() if assess.assessed_at else None,
        },
        "learning_path": serialize_learning_path(db, adapted_path),
    }


def serialize_learning_path(db: Session, path: LearningPath) -> dict[str, Any]:
    pref = (
        db.query(StudentLearningPreference)
        .filter(StudentLearningPreference.student_id == path.student_id)
        .first()
    )
    latest_ver = (
        db.query(LearningPathVersion)
        .filter(
            LearningPathVersion.learning_path_id == path.id,
            LearningPathVersion.version_number == path.current_version,
        )
        .first()
    )
    modules = (
        db.query(LearningModule)
        .filter(LearningModule.version_id == latest_ver.id)
        .order_by(LearningModule.stage_order.asc())
        .all()
    ) if latest_ver else []

    objs = (
        db.query(LearningObjective)
        .filter(LearningObjective.module_id.in_([m.id for m in modules]))
        .order_by(LearningObjective.order_index.asc())
        .all()
    ) if modules else []

    obj_ids = [o.id for o in objs]
    skill_ids = list({o.skill_id for o in objs})

    progs = {
        p.objective_id: p
        for p in db.query(StudentLearningProgress)
        .filter(StudentLearningProgress.objective_id.in_(obj_ids))
        .all()
    } if obj_ids else {}

    res_by_skill: dict[str, list[LearningResource]] = {}
    if skill_ids:
        for r in db.query(LearningResource).filter(LearningResource.skill_id.in_(skill_ids)).all():
            res_by_skill.setdefault(r.skill_id, []).append(r)

    acts_by_obj: dict[str, list[LearningActivity]] = {}
    assess_by_obj: dict[str, list[LearningAssessment]] = {}
    if obj_ids:
        for a in (
            db.query(LearningActivity)
            .filter(LearningActivity.objective_id.in_(obj_ids))
            .order_by(LearningActivity.created_at.desc())
            .all()
        ):
            acts_by_obj.setdefault(a.objective_id, []).append(a)
        for asmt in (
            db.query(LearningAssessment)
            .filter(LearningAssessment.objective_id.in_(obj_ids))
            .order_by(LearningAssessment.assessed_at.desc())
            .all()
        ):
            assess_by_obj.setdefault(asmt.objective_id, []).append(asmt)

    projs = (
        db.query(LearningProjectRecommendation)
        .filter(LearningProjectRecommendation.learning_path_id == path.id)
        .all()
    )

    objs_by_mod: dict[str, list[LearningObjective]] = {}
    for o in objs:
        objs_by_mod.setdefault(o.module_id, []).append(o)

    verified_res_count = 0
    unavailable_res_count = 0
    seen_res_ids: set[str] = set()

    stages_out: list[dict[str, Any]] = []
    flat_modules_compat: list[dict[str, Any]] = []

    for m in modules:
        m_objs = objs_by_mod.get(m.id, [])
        serialized_objs = []
        for o in m_objs:
            pr = progs.get(o.id)
            skill_resources = res_by_skill.get(o.skill_id, [])
            res_payload = []
            for r in skill_resources:
                if r.id not in seen_res_ids:
                    seen_res_ids.add(r.id)
                    if r.is_verified_accessible:
                        verified_res_count += 1
                    else:
                        unavailable_res_count += 1
                res_payload.append(
                    {
                        "id": r.id,
                        "title": r.title,
                        "url": r.url,
                        "provider": r.provider,
                        "resource_type": r.resource_type,
                        "cost_status": r.cost_status,
                        "difficulty": r.difficulty,
                        "is_verified_accessible": r.is_verified_accessible,
                        "availability_status": "VERIFIED_ACCESSIBLE" if r.is_verified_accessible else "UNAVAILABLE",
                        "verification_note": r.verification_note,
                        "last_checked_at": r.last_checked_at.isoformat() if r.last_checked_at else None,
                    }
                )

            serialized_objs.append(
                {
                    "id": o.id,
                    "skill_id": o.skill_id,
                    "skill_name": o.skill_name,
                    "current_proficiency": o.current_proficiency,
                    "target_proficiency": o.target_proficiency,
                    "priority_score": o.priority_score,
                    "priority_label": o.priority_label,
                    "priority_rationale": o.priority_rationale,
                    "why_skill_matters": o.why_skill_matters,
                    "prerequisite_skills": o.prerequisite_skills,
                    "learning_outcomes": o.learning_outcomes,
                    "practical_exercises": o.practical_exercises,
                    "assessment_criteria": o.assessment_criteria,
                    "completion_conditions": o.completion_conditions,
                    "estimated_hours": o.estimated_hours,
                    "status": o.status,
                    "order_index": o.order_index,
                    "resources": res_payload,
                    "progress": {
                        "status": pr.status if pr else o.status,
                        "started_at": pr.started_at.isoformat() if (pr and pr.started_at) else None,
                        "completed_at": pr.completed_at.isoformat() if (pr and pr.completed_at) else None,
                        "actual_study_hours": pr.actual_study_hours if pr else None,
                        "completed_exercises": pr.completed_exercises if pr else [],
                        "evidence_of_improvement": pr.evidence_of_improvement if pr else None,
                        "student_confirmed": pr.student_confirmed if pr else False,
                    },
                    "activities": [
                        {
                            "id": a.id,
                            "activity_type": a.activity_type,
                            "title": a.title,
                            "description": a.description,
                            "evidence_url": a.evidence_url,
                            "hours_spent": a.hours_spent,
                            "created_at": a.created_at.isoformat() if a.created_at else None,
                        }
                        for a in acts_by_obj.get(o.id, [])[:10]
                    ],
                    "assessments": [
                        {
                            "id": asmt.id,
                            "title": asmt.title,
                            "score": asmt.score,
                            "max_score": asmt.max_score,
                            "passed": asmt.passed,
                            "status": asmt.status,
                            "feedback": asmt.feedback,
                            "assessed_at": asmt.assessed_at.isoformat() if asmt.assessed_at else None,
                        }
                        for asmt in assess_by_obj.get(o.id, [])
                    ],
                }
            )
            flat_modules_compat.append(
                {
                    "order": o.order_index,
                    "skill_name": o.skill_name,
                    "category": m.stage_name,
                    "priority": o.priority_label,
                    "requirement_type": "GAP_OBJECTIVE",
                    "action_type": "PRACTICE_AND_BUILD",
                    "current_proficiency": o.current_proficiency,
                    "target_proficiency": o.target_proficiency,
                    "learning_objective": o.why_skill_matters,
                    "activities": o.practical_exercises,
                }
            )

        stages_out.append(
            {
                "id": m.id,
                "stage_name": m.stage_name,
                "stage_order": m.stage_order,
                "title": m.title,
                "estimated_hours": m.estimated_hours,
                "status": m.status,
                "objectives": serialized_objs,
            }
        )

    completed_objs = sum(1 for o in objs if o.status == "COMPLETED")
    in_progress_objs = sum(1 for o in objs if o.status == "IN_PROGRESS")

    return {
        "id": path.id,
        "plan_id": path.id,  # backward compatibility alias for SkillGapPage
        "gap_analysis_id": path.gap_analysis_id,
        "target_role": path.target_role,
        "current_version": path.current_version,
        "overall_progress_pct": path.overall_progress_pct,
        "total_estimated_hours": path.total_estimated_hours,
        "total_actual_hours": path.total_actual_hours,
        "weekly_schedule": path.weekly_schedule,
        "status": path.status,
        "created_at": path.created_at.isoformat() if path.created_at else None,
        "updated_at": path.updated_at.isoformat() if path.updated_at else None,
        "preferences": {
            "weekly_study_hours": pref.weekly_study_hours if pref else None,
            "preferred_format": pref.preferred_format if pref else None,
            "preferred_languages": pref.preferred_languages if pref else [],
            "target_completion_date": pref.target_completion_date if pref else None,
            "academic_workload_level": pref.academic_workload_level if pref else None,
            "learning_goals": pref.learning_goals if pref else None,
            "status": "CONFIGURED" if pref else "UNAVAILABLE",
        },
        "stages": stages_out,
        "project_recommendations": [
            {
                "id": p.id,
                "objective_id": p.objective_id,
                "title": p.title,
                "problem_statement": p.problem_statement,
                "required_skills": p.required_skills,
                "expected_deliverables": p.expected_deliverables,
                "milestones": p.milestones,
                "evaluation_criteria": p.evaluation_criteria,
                "difficulty": p.difficulty,
                "estimated_hours": p.estimated_hours,
                "submitted_repo_url": p.submitted_repo_url,
                "submitted_project_id": p.submitted_project_id,
                "status": p.status,
            }
            for p in projs
        ],
        "modules": flat_modules_compat,
        "summary": {
            "total_modules": len(objs),
            "total_stages": len(stages_out),
            "total_objectives": len(objs),
            "completed_objectives": completed_objs,
            "in_progress_objectives": in_progress_objs,
            "high_priority_count": sum(1 for o in objs if o.priority_label == "HIGH"),
            "missing_skills_addressed": sum(1 for o in objs if o.current_proficiency in {"NO_EVIDENCE", "MISSING"}),
            "improvement_skills_addressed": sum(
                1 for o in objs if o.current_proficiency not in {"NO_EVIDENCE", "MISSING", "INSUFFICIENT_EVIDENCE"}
            ),
            "evidence_gaps_addressed": sum(1 for o in objs if o.current_proficiency == "INSUFFICIENT_EVIDENCE"),
            "verified_resource_count": verified_res_count,
            "unavailable_resource_count": unavailable_res_count,
        },
    }


def compute_cohort_learning_analytics(
    db: Session,
    institution_id: str,
    department: str | None = None,
    graduation_year: int | None = None,
) -> dict[str, Any]:
    """Real cohort-wide learning progress, bottleneck skills, and readiness analytics for T&P Admins."""
    query = (
        db.query(LearningPath, User, StudentAcademicDetail)
        .join(User, User.id == LearningPath.student_id)
        .outerjoin(StudentAcademicDetail, StudentAcademicDetail.student_id == User.id)
        .filter(
            LearningPath.institution_id == institution_id,
            LearningPath.status == "ACTIVE",
        )
    )
    if department:
        query = query.filter(StudentAcademicDetail.department == department)
    if graduation_year is not None:
        query = query.filter(StudentAcademicDetail.graduation_year == graduation_year)

    rows = query.all()
    if not rows:
        return {
            "active_learners_count": 0,
            "avg_progress_pct": 0.0,
            "total_estimated_hours": 0.0,
            "total_actual_hours": 0.0,
            "submitted_projects_count": 0,
            "assessment_pass_rate_pct": None,
            "top_bottleneck_skills": [],
            "stage_distribution": [],
            "student_paths": [],
        }

    path_ids = [lp.id for lp, _, _ in rows]
    avg_progress = round(sum(float(lp.overall_progress_pct or 0.0) for lp, _, _ in rows) / len(rows), 1)
    total_est = round(sum(float(lp.total_estimated_hours or 0.0) for lp, _, _ in rows), 1)
    total_act = round(sum(float(lp.total_actual_hours or 0.0) for lp, _, _ in rows), 1)

    latest_ver_ids = []
    for lp, _, _ in rows:
        v = (
            db.query(LearningPathVersion.id)
            .filter(
                LearningPathVersion.learning_path_id == lp.id,
                LearningPathVersion.version_number == lp.current_version,
            )
            .first()
        )
        if v:
            latest_ver_ids.append(v[0])

    objs = (
        db.query(LearningObjective, LearningModule.stage_name)
        .join(LearningModule, LearningModule.id == LearningObjective.module_id)
        .filter(LearningModule.version_id.in_(latest_ver_ids))
        .all()
    ) if latest_ver_ids else []

    bottleneck_counts: dict[str, dict[str, Any]] = {}
    stage_stats: dict[str, dict[str, int]] = {}
    for o, stage_name in objs:
        st = stage_stats.setdefault(stage_name, {"stage": stage_name, "total": 0, "completed": 0, "in_progress": 0})
        st["total"] += 1
        if o.status == "COMPLETED":
            st["completed"] += 1
        elif o.status == "IN_PROGRESS":
            st["in_progress"] += 1

        if o.status != "COMPLETED":
            b = bottleneck_counts.setdefault(
                o.skill_name, {"skill_name": o.skill_name, "pending_students": 0, "high_priority_count": 0}
            )
            b["pending_students"] += 1
            if o.priority_label == "HIGH":
                b["high_priority_count"] += 1

    submitted_projects = (
        db.query(LearningProjectRecommendation)
        .filter(
            LearningProjectRecommendation.learning_path_id.in_(path_ids),
            LearningProjectRecommendation.status == "SUBMITTED",
        )
        .count()
    )

    student_ids = [u.id for _, u, _ in rows]
    assessments = (
        db.query(LearningAssessment)
        .filter(LearningAssessment.student_id.in_(student_ids))
        .all()
    ) if student_ids else []
    graded = [a for a in assessments if a.passed is not None]
    pass_rate = round((sum(1 for a in graded if a.passed) / len(graded)) * 100.0, 1) if graded else None

    student_summaries = [
        {
            "learning_path_id": lp.id,
            "student_id": u.id,
            "student_name": u.full_name,
            "department": acad.department if acad else None,
            "target_role": lp.target_role,
            "current_version": lp.current_version,
            "overall_progress_pct": lp.overall_progress_pct,
            "total_estimated_hours": lp.total_estimated_hours,
            "total_actual_hours": lp.total_actual_hours,
            "updated_at": lp.updated_at.isoformat() if lp.updated_at else None,
        }
        for lp, u, acad in rows
    ]

    return {
        "active_learners_count": len(rows),
        "avg_progress_pct": avg_progress,
        "total_estimated_hours": total_est,
        "total_actual_hours": total_act,
        "submitted_projects_count": submitted_projects,
        "assessment_pass_rate_pct": pass_rate,
        "top_bottleneck_skills": sorted(
            bottleneck_counts.values(),
            key=lambda x: (-x["pending_students"], -x["high_priority_count"], x["skill_name"]),
        )[:10],
        "stage_distribution": list(stage_stats.values()),
        "student_paths": sorted(student_summaries, key=lambda x: (-x["overall_progress_pct"], x["student_name"])),
    }
