from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import enforce_tenant_isolation, require_roles
from app.models.assessment_models import (
    AssessmentAttempt,
    AssessmentAuditLog,
    AssessmentResponse,
    AssessmentResult,
    AssessmentSection,
    CodingExecutionResult,
    CodingProblem,
    CodingSubmission,
    InterviewEvaluation,
    InterviewQuestion,
    InterviewResponse,
    InterviewSession,
    QuestionBankItem,
    QuestionOption,
    QuestionVersion,
)
from app.models.entities import User
from app.schemas.assessment import (
    AssessmentGenerateRequest,
    CodingSubmissionRequest,
    InterviewRespondRequest,
    QuestionBankCreateRequest,
    QuestionBankGenerateAIRequest,
    QuestionBankUpdateRequest,
    SaveMcqResponseRequest,
)
from app.services.assessment.code_runner import detect_execution_capability
from app.services.assessment.evaluator import (
    evaluate_coding_submission,
    finalize_interview_session,
    save_mcq_response,
    submit_and_evaluate_interview_response,
    submit_mcq_assessment,
)
from app.services.assessment.generator import (
    gather_student_assessment_context,
    generate_assessment_attempt,
    select_adaptive_difficulty,
)
from app.services.assessment.question_bank import (
    APTITUDE_SECTIONS,
    compute_content_hash,
    create_question_item,
    ensure_question_bank_seeded,
    generate_question_draft_with_ai,
    validate_question_payload,
)

router = APIRouter(prefix="/api/assessments", tags=["assessments"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _get_student_attempt_or_403(
    db: Session, attempt_id: str, current_user: User, allow_admin: bool = False
) -> AssessmentAttempt:
    attempt = db.query(AssessmentAttempt).filter(AssessmentAttempt.id == attempt_id).first()
    if not attempt:
        raise HTTPException(status_code=404, detail="Assessment attempt not found.")
    enforce_tenant_isolation(current_user.institution_id, attempt.institution_id)
    if current_user.role == "student" and attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to another student's assessment attempt.")
    if not allow_admin and current_user.role != "student":
        raise HTTPException(status_code=403, detail="Only the owning student can perform this action.")
    return attempt


def _serialize_coding_submission(sub: CodingSubmission, db: Session) -> dict:
    exec_rows = (
        db.query(CodingExecutionResult)
        .filter(CodingExecutionResult.submission_id == sub.id)
        .all()
    )
    # CRITICAL SECURITY CONTROL: Hidden test case inputs/outputs are NEVER exposed to students.
    cases_payload = [
        {
            "id": er.id,
            "is_sample": er.is_sample,
            "verdict": er.verdict,
            "runtime_ms": er.runtime_ms,
            "actual_output_excerpt": er.actual_output_excerpt if er.is_sample else None,
            "error_excerpt": er.error_excerpt if er.is_sample else None,
        }
        for er in exec_rows
    ]
    return {
        "id": sub.id,
        "attempt_id": sub.attempt_id,
        "problem_id": sub.problem_id,
        "language": sub.language,
        "status": sub.status,
        "passed_count": sub.passed_count,
        "total_count": sub.total_count,
        "score": sub.score,
        "max_score": sub.max_score,
        "compile_output": sub.compile_output,
        "execution_environment": sub.execution_environment,
        "is_sample_run": sub.is_sample_run,
        "submitted_at": sub.submitted_at.isoformat() if sub.submitted_at else None,
        "case_results": cases_payload,
    }


def _serialize_attempt_detail(db: Session, attempt: AssessmentAttempt) -> dict:
    reveal_answers = attempt.status in {"SUBMITTED", "EXPIRED"}
    now = _utcnow()
    seconds_remaining = max(0, int((_as_utc(attempt.expires_at) - now).total_seconds()))

    payload: dict = {
        "id": attempt.id,
        "assessment_type": attempt.assessment_type,
        "title": attempt.title,
        "target_role": attempt.target_role,
        "difficulty_selected": attempt.difficulty_selected,
        "difficulty_rationale": attempt.difficulty_rationale,
        "time_limit_minutes": attempt.time_limit_minutes,
        "seconds_remaining": seconds_remaining if attempt.status == "IN_PROGRESS" else 0,
        "status": attempt.status,
        "started_at": attempt.started_at.isoformat() if attempt.started_at else None,
        "expires_at": attempt.expires_at.isoformat() if attempt.expires_at else None,
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "target_skills": attempt.target_skills,
        "adaptive_context": attempt.adaptive_context,
        "total_score": attempt.total_score,
        "max_score": attempt.max_score,
        "percentage": attempt.percentage,
        "scoring_formula": attempt.scoring_formula,
        "integrity_controls": attempt.integrity_controls,
    }

    if attempt.assessment_type in {"APTITUDE", "SKILL_SPECIFIC", "LEARNING_PROGRESS"}:
        responses = (
            db.query(AssessmentResponse)
            .filter(AssessmentResponse.attempt_id == attempt.id)
            .order_by(AssessmentResponse.question_order.asc())
            .all()
        )
        q_map = {
            q.id: q
            for q in db.query(QuestionBankItem)
            .filter(QuestionBankItem.id.in_([r.question_id for r in responses]))
            .all()
        }
        items = []
        for r in responses:
            q = q_map.get(r.question_id)
            if not q:
                continue
            item = {
                "question_id": q.id,
                "order": r.question_order,
                "section_name": q.section_name,
                "topic": q.topic,
                "difficulty": q.difficulty,
                "question_text": q.question_text,
                "options": [{"index": o.option_index, "text": o.option_text} for o in q.options],
                "selected_option_index": r.selected_option_index,
                "is_marked_for_review": r.is_marked_for_review,
            }
            # STRICT ANSWER PROTECTION: Only reveal answer key & explanation after submission
            if reveal_answers:
                item["correct_option_index"] = q.correct_option_index
                item["is_correct"] = r.is_correct
                item["explanation"] = q.explanation
            items.append(item)
        payload["questions"] = items

    elif attempt.assessment_type == "CODING":
        probs = (
            db.query(CodingProblem)
            .filter(CodingProblem.id.in_(attempt.coding_problem_ids or []))
            .all()
        )
        prob_by_id = {p.id: p for p in probs}
        subs = (
            db.query(CodingSubmission)
            .filter(CodingSubmission.attempt_id == attempt.id)
            .order_by(CodingSubmission.submitted_at.desc())
            .all()
        )
        subs_by_prob: dict[str, list[dict]] = {}
        for s_row in subs:
            subs_by_prob.setdefault(s_row.problem_id, []).append(_serialize_coding_submission(s_row, db))

        coding_items = []
        for pid in attempt.coding_problem_ids or []:
            p = prob_by_id.get(pid)
            if not p:
                continue
            # STRICT HIDDEN TEST CASE GUARD: Expose ONLY sample test cases to students
            sample_cases = [
                {
                    "id": tc.id,
                    "order_index": tc.order_index,
                    "input_data": tc.input_data,
                    "expected_output": tc.expected_output,
                }
                for tc in p.test_cases
                if tc.is_sample
            ]
            hidden_count = sum(1 for tc in p.test_cases if not tc.is_sample)
            coding_items.append(
                {
                    "problem_id": p.id,
                    "title": p.title,
                    "difficulty": p.difficulty,
                    "problem_statement": p.problem_statement,
                    "input_format": p.input_format,
                    "output_format": p.output_format,
                    "constraints": p.constraints,
                    "supported_languages": p.supported_languages,
                    "starter_code": p.starter_code,
                    "required_skills": p.required_skills,
                    "time_limit_ms": p.time_limit_ms,
                    "memory_limit_mb": p.memory_limit_mb,
                    "sample_test_cases": sample_cases,
                    "hidden_test_cases_count": hidden_count,
                    "submissions": subs_by_prob.get(p.id, [])[:10],
                }
            )
        payload["coding_problems"] = coding_items
        payload["execution_capability"] = detect_execution_capability()

    elif attempt.assessment_type == "TECHNICAL_INTERVIEW":
        sess = db.query(InterviewSession).filter(InterviewSession.attempt_id == attempt.id).first()
        if sess:
            qs = (
                db.query(InterviewQuestion)
                .filter(InterviewQuestion.session_id == sess.id)
                .order_by(InterviewQuestion.question_order.asc())
                .all()
            )
            q_payload = []
            for q in qs:
                resp_row = db.query(InterviewResponse).filter(InterviewResponse.question_id == q.id).first()
                eval_row = (
                    db.query(InterviewEvaluation).filter(InterviewEvaluation.response_id == resp_row.id).first()
                    if resp_row
                    else None
                )
                q_payload.append(
                    {
                        "question_id": q.id,
                        "order": q.question_order,
                        "skill_name": q.skill_name,
                        "difficulty": q.difficulty,
                        "question_text": q.question_text,
                        "rationale": q.rationale,
                        "rubric_weights": q.rubric_weights,
                        "student_response": resp_row.student_response if resp_row else None,
                        "evaluation": (
                            {
                                "score_out_of_10": eval_row.score_out_of_10,
                                "rubric_scores": eval_row.rubric_scores,
                                "explanation": eval_row.explanation,
                                "improvement_suggestions": eval_row.improvement_suggestions,
                                "evidence_quotes": eval_row.evidence_quotes,
                                "evaluation_confidence": eval_row.evaluation_confidence,
                                "evaluator_mode": eval_row.evaluator_mode,
                            }
                            if eval_row
                            else None
                        ),
                    }
                )
            payload["interview_session"] = {
                "session_id": sess.id,
                "target_role": sess.target_role,
                "status": sess.status,
                "overall_score_out_of_10": sess.overall_score_out_of_10,
                "rubric_breakdown": sess.rubric_breakdown,
                "strengths": sess.strengths,
                "improvement_areas": sess.improvement_areas,
                "summary_feedback": sess.summary_feedback,
                "evaluation_confidence": sess.evaluation_confidence,
                "questions": q_payload,
            }

    return payload


@router.get("/available")
def get_available_assessments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    ensure_question_bank_seeded(db)
    ctx = gather_student_assessment_context(db, current_user)
    active_attempts = (
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.student_id == current_user.id,
            AssessmentAttempt.status == "IN_PROGRESS",
        )
        .order_by(AssessmentAttempt.started_at.desc())
        .all()
    )
    runner_cap = detect_execution_capability()

    catalog = []
    for a_type, title, desc, mins, max_lbl in [
        ("APTITUDE", "Aptitude Assessment (30 Questions)", "5 balanced sections: Quant, Logical, Verbal, Analytical & Problem-Solving.", 35, "30 marks"),
        ("CODING", "Coding Assessment (2 C++ Problems)", "Isolated C++17 compilation & execution against sample and hidden test cases.", 60, "100 marks"),
        ("TECHNICAL_INTERVIEW", "Technical Mock Interview (/10)", "Adaptive technical prompts grounded in your Skill Profile, Gaps & Target Role.", 30, "10.0 score"),
        ("SKILL_SPECIFIC", "Skill-Gap Targeted Assessment", "Dynamic technical MCQs targeting your Industry Skill Gap results.", 15, "Adaptive MCQs"),
        ("LEARNING_PROGRESS", "Learning Path Progress Check", "Evaluates active/completed Personalized Learning Path skills.", 15, "Adaptive MCQs"),
    ]:
        diff, rationale = select_adaptive_difficulty(db, current_user.id, a_type)
        catalog.append(
            {
                "assessment_type": a_type,
                "title": title,
                "description": desc,
                "default_time_limit_minutes": mins,
                "scoring_scale": max_lbl,
                "recommended_difficulty": diff,
                "difficulty_rationale": rationale,
            }
        )

    return {
        "catalog": catalog,
        "student_context": ctx,
        "coding_execution_capability": runner_cap,
        "active_attempts": [_serialize_attempt_detail(db, a) for a in active_attempts],
    }


@router.post("/generate")
def create_and_start_assessment(
    payload: AssessmentGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    try:
        attempt = generate_assessment_attempt(
            db=db,
            student=current_user,
            assessment_type=payload.assessment_type,
            requested_difficulty=payload.difficulty,
            target_role=payload.target_role,
            target_skills=payload.target_skills,
            time_limit_minutes=payload.time_limit_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _serialize_attempt_detail(db, attempt)


@router.get("/attempts/{attempt_id}")
def get_assessment_attempt(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user, allow_admin=True)
    return _serialize_attempt_detail(db, attempt)


@router.put("/attempts/{attempt_id}/responses")
def autosave_mcq_response_endpoint(
    attempt_id: str,
    payload: SaveMcqResponseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    try:
        resp = save_mcq_response(
            db=db,
            student=current_user,
            attempt=attempt,
            question_id=payload.question_id,
            selected_option_index=payload.selected_option_index,
            is_marked_for_review=payload.is_marked_for_review,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "question_id": resp.question_id,
        "selected_option_index": resp.selected_option_index,
        "is_marked_for_review": resp.is_marked_for_review,
        "saved_at": resp.saved_at.isoformat() if resp.saved_at else None,
    }


@router.post("/attempts/{attempt_id}/submit")
def submit_mcq_assessment_endpoint(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    if attempt.assessment_type not in {"APTITUDE", "SKILL_SPECIFIC", "LEARNING_PROGRESS"}:
        raise HTTPException(status_code=400, detail="Use coding or interview endpoints for this attempt type.")
    res = submit_mcq_assessment(db, current_user, attempt)
    return get_assessment_results_endpoint(attempt.id, db=db, current_user=current_user)


@router.get("/attempts/{attempt_id}/coding")
def get_coding_attempt_problems(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    if attempt.assessment_type != "CODING":
        raise HTTPException(status_code=400, detail="Attempt is not a CODING assessment.")
    return _serialize_attempt_detail(db, attempt)


@router.post("/attempts/{attempt_id}/coding/submit")
async def submit_coding_solution_endpoint(
    attempt_id: str,
    payload: CodingSubmissionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    try:
        sub = await evaluate_coding_submission(
            db=db,
            student=current_user,
            attempt=attempt,
            problem_id=payload.problem_id,
            language=payload.language,
            source_code=payload.source_code,
            is_sample_run=payload.is_sample_run,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        code = 429 if "Rate limit exceeded" in str(exc) else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return {
        "submission": _serialize_coding_submission(sub, db),
        "attempt_status": attempt.status,
        "attempt_total_score": attempt.total_score,
    }


@router.get("/coding/submissions/{submission_id}")
def get_coding_submission_status(
    submission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    sub = db.query(CodingSubmission).filter(CodingSubmission.id == submission_id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")
    _get_student_attempt_or_403(db, sub.attempt_id, current_user, allow_admin=True)
    return _serialize_coding_submission(sub, db)


@router.post("/attempts/{attempt_id}/interview/respond")
async def submit_interview_response_endpoint(
    attempt_id: str,
    payload: InterviewRespondRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    try:
        resp_row, eval_row = await submit_and_evaluate_interview_response(
            db=db,
            student=current_user,
            attempt=attempt,
            question_id=payload.question_id,
            response_text=payload.student_response,
            response_time_seconds=payload.response_time_seconds,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "question_id": resp_row.question_id,
        "student_response": resp_row.student_response,
        "evaluation": {
            "score_out_of_10": eval_row.score_out_of_10,
            "rubric_scores": eval_row.rubric_scores,
            "explanation": eval_row.explanation,
            "improvement_suggestions": eval_row.improvement_suggestions,
            "evidence_quotes": eval_row.evidence_quotes,
            "evaluation_confidence": eval_row.evaluation_confidence,
            "evaluator_mode": eval_row.evaluator_mode,
        },
    }


@router.post("/attempts/{attempt_id}/interview/evaluate")
def finalize_interview_endpoint(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    try:
        finalize_interview_session(db, current_user, attempt)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_assessment_results_endpoint(attempt.id, db=db, current_user=current_user)


@router.get("/attempts/{attempt_id}/results")
def get_assessment_results_endpoint(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student", "tnp_admin")),
):
    attempt = _get_student_attempt_or_403(db, attempt_id, current_user, allow_admin=True)
    res = db.query(AssessmentResult).filter(AssessmentResult.attempt_id == attempt.id).first()
    if not res:
        raise HTTPException(status_code=400, detail="Assessment has not been submitted or evaluated yet.")

    sections = (
        db.query(AssessmentSection)
        .filter(AssessmentSection.attempt_id == attempt.id)
        .all()
    )
    return {
        "attempt": _serialize_attempt_detail(db, attempt),
        "result": {
            "id": res.id,
            "assessment_type": res.assessment_type,
            "score": res.score,
            "max_score": res.max_score,
            "percentage": res.percentage,
            "accuracy_pct": res.accuracy_pct,
            "time_taken_seconds": res.time_taken_seconds,
            "weak_topics": res.weak_topics,
            "strengths": res.strengths,
            "feedback_summary": res.feedback_summary,
            "skill_breakdown": res.skill_breakdown,
            "needs_reassessment": res.needs_reassessment,
            "reassessment_requested": res.reassessment_requested,
            "created_at": res.created_at.isoformat() if res.created_at else None,
        },
        "sections": [
            {
                "section_name": s.section_name,
                "total_items": s.total_items,
                "correct_count": s.correct_count,
                "incorrect_count": s.incorrect_count,
                "unanswered_count": s.unanswered_count,
                "score": s.score,
                "max_score": s.max_score,
            }
            for s in sections
        ],
    }


@router.get("/history")
def get_assessment_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    results = (
        db.query(AssessmentResult)
        .filter(AssessmentResult.student_id == current_user.id)
        .order_by(AssessmentResult.created_at.desc())
        .limit(50)
        .all()
    )
    attempt_map = {
        a.id: a
        for a in db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.student_id == current_user.id)
        .all()
    }
    return {
        "history": [
            {
                "attempt_id": r.attempt_id,
                "title": attempt_map[r.attempt_id].title if r.attempt_id in attempt_map else r.assessment_type,
                "target_role": attempt_map[r.attempt_id].target_role if r.attempt_id in attempt_map else None,
                "difficulty": attempt_map[r.attempt_id].difficulty_selected if r.attempt_id in attempt_map else None,
                "assessment_type": r.assessment_type,
                "score": r.score,
                "max_score": r.max_score,
                "percentage": r.percentage,
                "accuracy_pct": r.accuracy_pct,
                "time_taken_seconds": r.time_taken_seconds,
                "weak_topics": r.weak_topics,
                "strengths": r.strengths,
                "needs_reassessment": r.needs_reassessment,
                "reassessment_requested": r.reassessment_requested,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in results
        ]
    }


@router.get("/analytics")
def get_student_performance_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    """Per-student assessment analytics separated cleanly by mode + documented optional composite formula."""
    results = (
        db.query(AssessmentResult)
        .filter(AssessmentResult.student_id == current_user.id)
        .order_by(AssessmentResult.created_at.asc())
        .all()
    )
    by_type: dict[str, list[AssessmentResult]] = {}
    for r in results:
        by_type.setdefault(r.assessment_type, []).append(r)

    def _latest_and_avg(key: str) -> dict | None:
        rows = by_type.get(key)
        if not rows:
            return None
        return {
            "attempts": len(rows),
            "latest_score": rows[-1].score,
            "latest_max": rows[-1].max_score,
            "latest_pct": rows[-1].percentage,
            "average_pct": round(sum(r.percentage for r in rows) / len(rows), 1),
        }

    apt = _latest_and_avg("APTITUDE")
    cod = _latest_and_avg("CODING")
    ivw = _latest_and_avg("TECHNICAL_INTERVIEW")
    sk = _latest_and_avg("SKILL_SPECIFIC")
    lp = _latest_and_avg("LEARNING_PROGRESS")

    # Configurable transparent composite formula (only over completed core tracks, never fabricated!)
    weighted_parts = []
    if apt:
        weighted_parts.append(("Aptitude (30%)", 0.30, apt["latest_pct"]))
    if cod:
        weighted_parts.append(("Coding (35%)", 0.35, cod["latest_pct"]))
    if ivw:
        weighted_parts.append(("Technical Interview (35%)", 0.35, ivw["latest_pct"]))

    combined_readiness = None
    if weighted_parts:
        w_sum = sum(w for _, w, _ in weighted_parts)
        combined_readiness = round(sum(w * v for _, w, v in weighted_parts) / w_sum, 1)

    skill_agg: dict[str, list[float]] = {}
    reassess_areas: set[str] = set()
    for r in results:
        if r.needs_reassessment:
            for wt in (r.weak_topics or []):
                reassess_areas.add(wt)
        for sk_name, bd in (r.skill_breakdown or {}).items():
            if isinstance(bd, dict) and "percentage" in bd:
                skill_agg.setdefault(sk_name, []).append(float(bd["percentage"]))

    return {
        "total_completed": len(results),
        "aptitude_summary": apt,
        "coding_summary": cod,
        "interview_summary": ivw,
        "skill_specific_summary": sk,
        "learning_progress_summary": lp,
        "combined_readiness_index": combined_readiness,
        "combined_formula_explanation": (
            "Weighted normalized average across completed tracks: Aptitude 30%, Coding 35%, Interview 35% "
            "(kept separate above; never combines unattempted categories)."
        ),
        "skill_progress": [
            {"skill": k, "avg_pct": round(sum(v) / len(v), 1), "evaluations": len(v)}
            for k, v in sorted(skill_agg.items())
        ],
        "areas_needing_reassessment": sorted(reassess_areas),
        "trend": [
            {
                "date": r.created_at.strftime("%m-%d %H:%M") if r.created_at else "",
                "type": r.assessment_type,
                "percentage": r.percentage,
                "score_label": f"{r.score}/{r.max_score}",
            }
            for r in results[-12:]
        ],
    }


@router.post("/attempts/{attempt_id}/reassess")
def request_reassessment_endpoint(
    attempt_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("student")),
):
    prior_attempt = _get_student_attempt_or_403(db, attempt_id, current_user)
    res = db.query(AssessmentResult).filter(AssessmentResult.attempt_id == prior_attempt.id).first()
    if res:
        res.reassessment_requested = True

    new_attempt = generate_assessment_attempt(
        db=db,
        student=current_user,
        assessment_type=prior_attempt.assessment_type,
        target_role=prior_attempt.target_role,
        target_skills=(res.weak_topics if (res and res.weak_topics) else prior_attempt.target_skills),
    )
    return _serialize_attempt_detail(db, new_attempt)


# ---------------------------------------------------------------------------
# T&P Admin Question Bank Management & Cohort Assessment Integrity Analytics
# ---------------------------------------------------------------------------

@router.get("/question-bank")
def list_question_bank(
    question_type: str | None = Query(default=None),
    section_name: str | None = Query(default=None),
    difficulty: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    ensure_question_bank_seeded(db)
    q = db.query(QuestionBankItem).filter(
        (QuestionBankItem.institution_id.is_(None))
        | (QuestionBankItem.institution_id == current_user.institution_id)
    )
    if question_type:
        q = q.filter(QuestionBankItem.question_type == question_type.upper())
    if section_name:
        q = q.filter(QuestionBankItem.section_name == section_name)
    if difficulty:
        q = q.filter(QuestionBankItem.difficulty == difficulty.upper())

    rows = q.order_by(QuestionBankItem.created_at.desc()).limit(150).all()
    return {
        "total": len(rows),
        "sections": APTITUDE_SECTIONS,
        "questions": [
            {
                "id": item.id,
                "question_text": item.question_text,
                "question_type": item.question_type,
                "section_name": item.section_name,
                "topic": item.topic,
                "difficulty": item.difficulty,
                "options": [o.option_text for o in item.options],
                "correct_option_index": item.correct_option_index,
                "explanation": item.explanation,
                "skills": [m.skill_name for m in item.skill_mappings],
                "source": item.source,
                "generation_method": item.generation_method,
                "validation_status": item.validation_status,
                "is_active": item.is_active,
                "current_version": item.current_version,
            }
            for item in rows
        ],
    }


@router.post("/question-bank/generate-ai")
def generate_question_bank_draft_ai_endpoint(
    payload: QuestionBankGenerateAIRequest,
    _admin: User = Depends(require_roles("tnp_admin")),
):
    """Generate an editable AI draft question via Gemini (does NOT save until reviewed)."""
    try:
        draft = generate_question_draft_with_ai(
            question_type=payload.question_type,
            section_name=payload.section_name,
            topic=payload.topic,
            difficulty=payload.difficulty,
            level=payload.level,
            skill_names=payload.skill_names,
            additional_context=payload.additional_context,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"draft": draft}


@router.post("/question-bank", status_code=201)
def create_question_bank_item_endpoint(
    payload: QuestionBankCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    try:
        item = create_question_item(
            db=db,
            institution_id=current_user.institution_id,
            question_text=payload.question_text,
            question_type=payload.question_type.upper(),
            section_name=payload.section_name,
            topic=payload.topic,
            difficulty=payload.difficulty.upper(),
            options=payload.options,
            correct_option_index=payload.correct_option_index,
            explanation=payload.explanation,
            skill_names=payload.skill_names or [payload.topic],
            source="ADMIN_AUTHORED",
            generation_method="TNP_ADMIN",
            validation_status=payload.validation_status.upper(),
            created_by=current_user.id,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": item.id, "validation_status": item.validation_status, "is_active": item.is_active}


@router.put("/question-bank/{question_id}")
def update_question_bank_item_endpoint(
    question_id: str,
    payload: QuestionBankUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    item = db.query(QuestionBankItem).filter(QuestionBankItem.id == question_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Question not found.")
    if item.institution_id is not None:
        enforce_tenant_isolation(current_user.institution_id, item.institution_id)

    new_text = payload.question_text or item.question_text
    new_diff = (payload.difficulty or item.difficulty).upper()
    new_opts = payload.options if payload.options is not None else [o.option_text for o in item.options]
    new_ans = payload.correct_option_index if payload.correct_option_index is not None else item.correct_option_index
    new_exp = payload.explanation or item.explanation

    try:
        validate_question_payload(
            question_text=new_text,
            question_type=item.question_type,
            difficulty=new_diff,
            options=new_opts,
            correct_option_index=new_ans,
            explanation=new_exp,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    item.question_text = new_text.strip()
    if payload.section_name:
        item.section_name = payload.section_name.strip()
    if payload.topic:
        item.topic = payload.topic.strip()
    item.difficulty = new_diff
    item.correct_option_index = new_ans
    item.explanation = new_exp.strip()
    item.content_hash = compute_content_hash(item.question_type, item.question_text)
    if payload.validation_status:
        item.validation_status = payload.validation_status.upper()
    if payload.is_active is not None:
        item.is_active = payload.is_active
    item.current_version += 1

    if payload.options is not None:
        db.query(QuestionOption).filter(QuestionOption.question_id == item.id).delete()
        for idx, opt_text in enumerate(payload.options):
            db.add(QuestionOption(question_id=item.id, option_index=idx, option_text=opt_text.strip()))

    db.add(
        QuestionVersion(
            question_id=item.id,
            version_number=item.current_version,
            snapshot={
                "question_text": item.question_text,
                "difficulty": item.difficulty,
                "options": new_opts,
                "correct_option_index": new_ans,
                "validation_status": item.validation_status,
                "is_active": item.is_active,
            },
            changed_by=current_user.id,
            change_reason=payload.change_reason or "Admin update",
        )
    )
    db.commit()
    return {"id": item.id, "current_version": item.current_version, "is_active": item.is_active}


@router.get("/analytics/cohort")
def get_cohort_assessment_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("tnp_admin")),
):
    results = (
        db.query(AssessmentResult, User)
        .join(User, User.id == AssessmentResult.student_id)
        .filter(AssessmentResult.institution_id == current_user.institution_id)
        .order_by(AssessmentResult.created_at.desc())
        .all()
    )
    audit_count = (
        db.query(AssessmentAuditLog)
        .filter(AssessmentAuditLog.institution_id == current_user.institution_id)
        .count()
    )

    by_type: dict[str, list[float]] = {}
    weak_counts: dict[str, int] = {}
    recent = []
    for r, u in results:
        by_type.setdefault(r.assessment_type, []).append(r.percentage)
        for wt in (r.weak_topics or []):
            weak_counts[wt] = weak_counts.get(wt, 0) + 1
        if len(recent) < 20:
            recent.append(
                {
                    "attempt_id": r.attempt_id,
                    "student_name": u.full_name,
                    "assessment_type": r.assessment_type,
                    "score": r.score,
                    "max_score": r.max_score,
                    "percentage": r.percentage,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
            )

    return {
        "total_assessments_completed": len(results),
        "audit_events_logged": audit_count,
        "averages_by_type": {k: round(sum(v) / len(v), 1) for k, v in by_type.items()},
        "top_weak_topics": [
            {"topic": k, "count": v}
            for k, v in sorted(weak_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        ],
        "coding_execution_capability": detect_execution_capability(),
        "recent_attempts": recent,
    }
