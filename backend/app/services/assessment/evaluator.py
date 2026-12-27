"""Scoring, Deterministic/Validated Interview Rubric Evaluator, Security Guards, & Agent Integration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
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
    QuestionSkillMapping,
)
from app.models.entities import User
from app.models.gap_models import SkillGapAnalysis
from app.models.learning_models import LearningAssessment, LearningObjective, LearningPath
from app.services.assessment.code_runner import execute_code_submission
from app.services.gap.analyzer import run_gap_analysis_for_student
from app.services.skills.extractor import run_skill_extraction_pipeline

CODE_RATE_LIMIT_MAX_PER_MINUTE = 10


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def enforce_attempt_timer(attempt: AssessmentAttempt, grace_seconds: int = 15) -> bool:
    """Return True if within allowed server-side timer (including small network grace)."""
    return _utcnow() <= (_as_utc(attempt.expires_at) + timedelta(seconds=grace_seconds))


def _sync_skill_evidence_and_gaps(
    db: Session,
    student: User,
    assessment_inputs: list[dict[str, Any]],
) -> None:
    """
    Send actual assessment outcomes into Skill Profiling Agent WITHOUT falsely marking
    skills as independently VERIFIED (sets PARTIALLY_SUPPORTED internal assessment status).
    Also re-runs latest Industry Gap Analyses cleanly so gap readouts reflect assessment evidence.
    """
    if not assessment_inputs:
        return

    enriched = []
    for item in assessment_inputs:
        enriched.append(
            {
                **item,
                "verification_status": "PARTIALLY_SUPPORTED",
                "source_reliability": "MEDIUM",
                "extraction_confidence": 0.78,
                "is_externally_proctored": False,
            }
        )
    run_skill_extraction_pipeline(db, student, assessment_inputs=enriched)

    latest_gaps = (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.student_id == student.id, SkillGapAnalysis.is_latest.is_(True))
        .all()
    )
    for ga in latest_gaps:
        if ga.job_description:
            try:
                run_gap_analysis_for_student(db, student, ga.job_description)
            except ValueError:
                pass


def save_mcq_response(
    db: Session,
    student: User,
    attempt: AssessmentAttempt,
    question_id: str,
    selected_option_index: int | None,
    is_marked_for_review: bool | None = None,
) -> AssessmentResponse:
    if attempt.status != "IN_PROGRESS":
        raise ValueError(f"Attempt is {attempt.status} and cannot accept edits.")
    if not enforce_attempt_timer(attempt):
        attempt.status = "EXPIRED"
        db.commit()
        raise ValueError("Server-side assessment timer has expired.")

    resp = (
        db.query(AssessmentResponse)
        .filter(
            AssessmentResponse.attempt_id == attempt.id,
            AssessmentResponse.question_id == question_id,
        )
        .first()
    )
    if not resp:
        raise LookupError("Question does not belong to this assessment attempt.")

    if selected_option_index is not None:
        q = db.query(QuestionBankItem).filter(QuestionBankItem.id == question_id).first()
        max_opt = len(q.options) if q else 4
        if not (0 <= selected_option_index < max_opt):
            raise ValueError("Selected option index is out of range.")
        resp.selected_option_index = selected_option_index

    if is_marked_for_review is not None:
        resp.is_marked_for_review = bool(is_marked_for_review)

    resp.saved_at = _utcnow()
    db.commit()
    db.refresh(resp)
    return resp


def submit_mcq_assessment(db: Session, student: User, attempt: AssessmentAttempt) -> AssessmentResult:
    """Score APTITUDE, SKILL_SPECIFIC, or LEARNING_PROGRESS attempts cleanly."""
    if attempt.status == "SUBMITTED":
        existing_res = db.query(AssessmentResult).filter(AssessmentResult.attempt_id == attempt.id).first()
        if existing_res:
            return existing_res

    expired = not enforce_attempt_timer(attempt)
    now = _utcnow()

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
    sk_maps = db.query(QuestionSkillMapping).filter(
        QuestionSkillMapping.question_id.in_(list(q_map.keys()))
    ).all()
    skills_by_q: dict[str, list[str]] = {}
    for m in sk_maps:
        skills_by_q.setdefault(m.question_id, []).append(m.skill_name)

    sec_stats: dict[str, dict[str, Any]] = {}
    skill_stats: dict[str, dict[str, int]] = {}
    correct_total = 0
    answered_total = 0

    for r in responses:
        q = q_map.get(r.question_id)
        if not q:
            continue
        sec = sec_stats.setdefault(
            q.section_name,
            {"total": 0, "correct": 0, "incorrect": 0, "unanswered": 0, "score": 0.0, "max_score": 0.0},
        )
        sec["total"] += 1
        sec["max_score"] += 1.0

        is_corr = False
        if r.selected_option_index is None:
            sec["unanswered"] += 1
            r.is_correct = False
            r.score_awarded = 0.0
        else:
            answered_total += 1
            is_corr = r.selected_option_index == q.correct_option_index
            r.is_correct = is_corr
            if is_corr:
                correct_total += 1
                sec["correct"] += 1
                sec["score"] += 1.0
                r.score_awarded = 1.0
            else:
                sec["incorrect"] += 1
                r.score_awarded = 0.0

        for sk_name in skills_by_q.get(q.id, []):
            st = skill_stats.setdefault(sk_name, {"correct": 0, "total": 0})
            st["total"] += 1
            if is_corr:
                st["correct"] += 1

    # Update AssessmentSection rows
    db.query(AssessmentSection).filter(AssessmentSection.attempt_id == attempt.id).delete()
    weak_topics: list[str] = []
    strengths: list[str] = []
    for sec_name, st in sec_stats.items():
        db.add(
            AssessmentSection(
                attempt_id=attempt.id,
                section_name=sec_name,
                total_items=st["total"],
                correct_count=st["correct"],
                incorrect_count=st["incorrect"],
                unanswered_count=st["unanswered"],
                score=round(st["score"], 2),
                max_score=round(st["max_score"], 2),
            )
        )
        pct_sec = (st["score"] / max(1.0, st["max_score"])) * 100.0
        if pct_sec < 60.0:
            weak_topics.append(sec_name)
        elif pct_sec >= 80.0:
            strengths.append(sec_name)

    total_items = max(1, len(responses))
    total_score = float(correct_total)
    max_score = float(len(responses) or attempt.max_score)
    pct = round((total_score / max(1.0, max_score)) * 100.0, 1)
    acc = round((correct_total / answered_total) * 100.0, 1) if answered_total > 0 else 0.0
    elapsed = max(0, int((now - _as_utc(attempt.started_at)).total_seconds()))

    attempt.status = "EXPIRED" if expired and answered_total == 0 else "SUBMITTED"
    attempt.submitted_at = now
    attempt.total_score = total_score
    attempt.max_score = max_score
    attempt.percentage = pct

    skill_breakdown = {
        sk: {
            "correct": d["correct"],
            "total": d["total"],
            "percentage": round((d["correct"] / max(1, d["total"])) * 100.0, 1),
        }
        for sk, d in skill_stats.items()
    }
    needs_reassess = pct < 60.0 or len(weak_topics) > 0

    feedback_parts = [
        f"Scored {total_score:.0f}/{max_score:.0f} ({pct}%, {acc}% accuracy across {answered_total}/{total_items} answered)."
    ]
    if expired:
        feedback_parts.append("Submission occurred past timer expiry; autosaved answers were evaluated.")
    if weak_topics:
        feedback_parts.append(f"Priority revision areas: {', '.join(weak_topics)}.")
    if strengths:
        feedback_parts.append(f"Strong sections: {', '.join(strengths)}.")

    res = AssessmentResult(
        attempt_id=attempt.id,
        institution_id=student.institution_id,
        student_id=student.id,
        assessment_type=attempt.assessment_type,
        score=total_score,
        max_score=max_score,
        percentage=pct,
        accuracy_pct=acc,
        time_taken_seconds=elapsed,
        weak_topics=weak_topics,
        strengths=strengths,
        feedback_summary=" ".join(feedback_parts),
        skill_breakdown=skill_breakdown,
        needs_reassessment=needs_reassess,
    )
    db.add(res)
    db.add(
        AssessmentAuditLog(
            institution_id=student.institution_id,
            attempt_id=attempt.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="ASSESSMENT_SUBMITTED",
            details={"score": total_score, "max_score": max_score, "percentage": pct, "expired": expired},
        )
    )
    db.flush()

    # Downstream Skill Profiling + Learning Path integration (for technical skills, not raw aptitude alone)
    if attempt.assessment_type in {"SKILL_SPECIFIC", "LEARNING_PROGRESS"}:
        skill_inputs = [
            {
                "skill": sk_name,
                "score": bd["percentage"],
                "assessment_id": res.id,
                "title": attempt.title,
            }
            for sk_name, bd in skill_breakdown.items()
            if bd["total"] > 0 and bd["percentage"] >= 60.0
        ]
        _sync_skill_evidence_and_gaps(db, student, skill_inputs)

    if attempt.assessment_type == "LEARNING_PROGRESS":
        active_lp = (
            db.query(LearningPath)
            .filter(LearningPath.student_id == student.id, LearningPath.status == "ACTIVE")
            .first()
        )
        if active_lp:
            objs = (
                db.query(LearningObjective)
                .filter(LearningObjective.learning_path_id == active_lp.id)
                .all()
            )
            for obj in objs:
                if obj.skill_name in skill_breakdown:
                    sk_pct = skill_breakdown[obj.skill_name]["percentage"]
                    db.add(
                        LearningAssessment(
                            objective_id=obj.id,
                            student_id=student.id,
                            skill_id=obj.skill_id,
                            title=f"{attempt.title} ({obj.skill_name})",
                            score=sk_pct,
                            max_score=100.0,
                            passed=(sk_pct >= 70.0),
                            status="PASSED" if sk_pct >= 70.0 else "NEEDS_REVISION",
                            feedback=f"Learning Progress check: {sk_pct}%",
                        )
                    )

    db.commit()
    db.refresh(res)
    return res


def check_coding_submission_rate_limit(db: Session, student_id: str) -> None:
    window_start = _utcnow() - timedelta(seconds=60)
    recent_count = (
        db.query(CodingSubmission)
        .filter(
            CodingSubmission.student_id == student_id,
            CodingSubmission.submitted_at >= window_start,
        )
        .count()
    )
    if recent_count >= CODE_RATE_LIMIT_MAX_PER_MINUTE:
        raise ValueError(
            f"Rate limit exceeded: max {CODE_RATE_LIMIT_MAX_PER_MINUTE} code runs per minute."
        )


async def evaluate_coding_submission(
    db: Session,
    student: User,
    attempt: AssessmentAttempt,
    problem_id: str,
    language: str,
    source_code: str,
    is_sample_run: bool = False,
) -> CodingSubmission:
    """Compile & execute student code in isolated sandbox and compute test-case score."""
    if attempt.assessment_type != "CODING":
        raise ValueError("This attempt is not a CODING assessment.")
    if problem_id not in (attempt.coding_problem_ids or []):
        raise LookupError("Problem is not part of this coding assessment attempt.")
    if attempt.status not in {"IN_PROGRESS", "SUBMITTED"}:
        raise ValueError(f"Attempt status '{attempt.status}' does not accept code submissions.")
    if not enforce_attempt_timer(attempt):
        attempt.status = "EXPIRED"
        db.commit()
        raise ValueError("Server-side coding timer has expired.")

    check_coding_submission_rate_limit(db, student.id)

    problem = db.query(CodingProblem).filter(CodingProblem.id == problem_id).first()
    if not problem:
        raise LookupError("Coding problem not found.")

    cases_to_run = [tc for tc in problem.test_cases if (tc.is_sample or not is_sample_run)]
    tc_dicts = [
        {
            "id": tc.id,
            "input_data": tc.input_data,
            "expected_output": tc.expected_output,
            "is_sample": tc.is_sample,
            "weight": tc.weight,
        }
        for tc in cases_to_run
    ]

    run_res = await execute_code_submission(
        source_code=source_code,
        language=language,
        test_cases=tc_dicts,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_mb=problem.memory_limit_mb,
        max_score=50.0,
    )

    sub = CodingSubmission(
        attempt_id=attempt.id,
        problem_id=problem.id,
        student_id=student.id,
        language=language.lower(),
        source_code=source_code,
        status=run_res.status,
        passed_count=run_res.passed_count,
        total_count=run_res.total_count,
        score=0.0 if is_sample_run else run_res.score,
        max_score=50.0,
        compile_output=run_res.compile_output,
        execution_environment=run_res.execution_environment,
        is_sample_run=is_sample_run,
    )
    db.add(sub)
    db.flush()

    for cr in run_res.case_results:
        db.add(
            CodingExecutionResult(
                submission_id=sub.id,
                test_case_id=cr.test_case_id,
                is_sample=cr.is_sample,
                verdict=cr.verdict,
                runtime_ms=cr.runtime_ms,
                memory_kb=cr.memory_kb,
                actual_output_excerpt=cr.actual_output_excerpt if cr.is_sample else None,
                error_excerpt=cr.error_excerpt if cr.is_sample else None,
            )
        )

    db.add(
        AssessmentAuditLog(
            institution_id=student.institution_id,
            attempt_id=attempt.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="CODING_SAMPLE_RUN" if is_sample_run else "CODING_SUBMITTED",
            details={
                "problem_id": problem.id,
                "status": run_res.status,
                "passed": run_res.passed_count,
                "total": run_res.total_count,
                "env": run_res.execution_environment,
            },
        )
    )

    # Update cumulative coding score on attempt & AssessmentResult for final submissions
    if not is_sample_run and run_res.status != "RUNNER_UNAVAILABLE":
        best_by_prob: dict[str, CodingSubmission] = {}
        all_subs = (
            db.query(CodingSubmission)
            .filter(
                CodingSubmission.attempt_id == attempt.id,
                CodingSubmission.is_sample_run.is_(False),
            )
            .all()
        )
        for s_row in all_subs:
            cur = best_by_prob.get(s_row.problem_id)
            if cur is None or s_row.score > cur.score:
                best_by_prob[s_row.problem_id] = s_row

        total_code_score = round(sum(s_row.score for s_row in best_by_prob.values()), 2)
        attempt.total_score = total_code_score
        attempt.max_score = 100.0
        attempt.percentage = total_code_score
        if len(best_by_prob) >= len(attempt.coding_problem_ids or []):
            attempt.status = "SUBMITTED"
            attempt.submitted_at = _utcnow()

        elapsed = max(0, int((_utcnow() - _as_utc(attempt.started_at)).total_seconds()))
        weak = [p.title for p in db.query(CodingProblem).filter(CodingProblem.id.in_(attempt.coding_problem_ids)).all()
                if best_by_prob.get(p.id) is None or best_by_prob[p.id].score < 35.0]
        strengths = [p.title for p in db.query(CodingProblem).filter(CodingProblem.id.in_(attempt.coding_problem_ids)).all()
                     if best_by_prob.get(p.id) and best_by_prob[p.id].score >= 40.0]

        existing_res = db.query(AssessmentResult).filter(AssessmentResult.attempt_id == attempt.id).first()
        if existing_res:
            existing_res.score = total_code_score
            existing_res.percentage = total_code_score
            existing_res.time_taken_seconds = elapsed
            existing_res.weak_topics = weak
            existing_res.strengths = strengths
            existing_res.needs_reassessment = total_code_score < 60.0
            existing_res.feedback_summary = (
                f"Coding total {total_code_score}/100 across {len(best_by_prob)}/{len(attempt.coding_problem_ids or [])} submitted problems."
            )
        else:
            existing_res = AssessmentResult(
                attempt_id=attempt.id,
                institution_id=student.institution_id,
                student_id=student.id,
                assessment_type="CODING",
                score=total_code_score,
                max_score=100.0,
                percentage=total_code_score,
                accuracy_pct=total_code_score,
                time_taken_seconds=elapsed,
                weak_topics=weak,
                strengths=strengths,
                feedback_summary=(
                    f"Coding total {total_code_score}/100 across {len(best_by_prob)}/{len(attempt.coding_problem_ids or [])} submitted problems."
                ),
                skill_breakdown={sk: {"score": total_code_score} for sk in (attempt.target_skills or [])},
                needs_reassessment=total_code_score < 60.0,
            )
            db.add(existing_res)
        db.flush()

        # Feed C++ / DSA coding performance into Skill Profiling (never marks VERIFIED directly)
        if total_code_score >= 50.0:
            _sync_skill_evidence_and_gaps(
                db,
                student,
                [
                    {
                        "skill": sk,
                        "score": total_code_score,
                        "assessment_id": existing_res.id,
                        "title": attempt.title,
                    }
                    for sk in (problem.required_skills or ["C++", "Data Structures"])
                ],
            )

    db.commit()
    db.refresh(sub)
    return sub


async def _optional_gemini_rubric_assist(
    question: InterviewQuestion,
    response_text: str,
) -> dict[str, Any] | None:
    """Optional validated Gemini evaluation against explicit 6-criterion rubric when configured."""
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        return None
    prompt = (
        "Evaluate the following technical interview answer strictly against this 6-criterion rubric (each 0 to 10). "
        "Respond ONLY with valid JSON containing keys: technical_correctness, conceptual_understanding, "
        "problem_solving_approach, explanation_quality, communication_clarity, practical_application, explanation, "
        "improvement_suggestions (array of strings).\n"
        f"Question ({question.skill_name}): {question.question_text}\n"
        f"Expected technical concepts: {question.expected_concepts}\n"
        f"Candidate answer: {response_text[:3000]}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent"
    headers = {"x-goog-api-key": settings.GEMINI_API_KEY.strip(), "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                url,
                headers=headers,
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            if resp.status_code != 200:
                return None
            raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            if not m:
                return None
            parsed = json.loads(m.group(0))
            keys = [
                "technical_correctness",
                "conceptual_understanding",
                "problem_solving_approach",
                "explanation_quality",
                "communication_clarity",
                "practical_application",
            ]
            for k in keys:
                val = float(parsed[k])
                if not (0.0 <= val <= 10.0):
                    return None
            return parsed
    except Exception:
        return None


def _score_interview_response_deterministic(
    question: InterviewQuestion,
    response_text: str,
) -> dict[str, Any]:
    """
    Transparent, content-sensitive deterministic rubric evaluator out of 10.
    Analyzes actual tokens, expected technical concepts, causal reasoning, examples, and structure.
    Never awards high scores to empty, vague, or off-topic text.
    """
    cleaned = " ".join((response_text or "").strip().split())
    lower = cleaned.lower()
    words = re.findall(r"[a-z0-9_+#/\.\-]+", lower)
    word_count = len(words)
    unique_words = len(set(words))
    lexical_diversity = (unique_words / word_count) if word_count > 0 else 0.0

    # Immediate guard against empty, trivial, or spammy/repetitive responses
    if word_count < 8 or lexical_diversity < 0.25:
        zero_scores = {
            "technical_correctness": 1.0 if word_count > 0 else 0.0,
            "conceptual_understanding": 1.0 if word_count > 0 else 0.0,
            "problem_solving_approach": 0.5 if word_count > 0 else 0.0,
            "explanation_quality": 0.5 if word_count > 0 else 0.0,
            "communication_clarity": 1.5 if word_count > 0 else 0.0,
            "practical_application": 0.0,
        }
        return {
            "rubric_scores": zero_scores,
            "score_out_of_10": round(sum(zero_scores[k] * w for k, w in question.rubric_weights.items()), 2)
            if question.rubric_weights
            else 0.8,
            "explanation": (
                f"Response has insufficient technical substance ({word_count} words, lexical diversity {lexical_diversity:.2f}) "
                f"to demonstrate understanding of {question.skill_name}."
            ),
            "improvement_suggestions": [
                f"Directly address core {question.skill_name} concepts: {', '.join(question.expected_concepts[:4])}.",
                "Provide concrete reasoning, trade-offs, and an implementation example.",
            ],
            "evidence_quotes": [cleaned[:160]] if cleaned else [],
            "evaluation_confidence": 0.92,
            "evaluator_mode": "DETERMINISTIC_RUBRIC",
        }

    expected = [str(c).lower() for c in (question.expected_concepts or [])]
    matched_concepts = [c for c in expected if c in lower]
    missed_concepts = [c for c in expected if c not in lower]
    concept_ratio = (len(matched_concepts) / max(1, len(expected))) if expected else 0.3

    causal_markers = ["because", "therefore", "since", "prevents", "avoids", "causes", "trade-off", "tradeoff", "whereas", "however"]
    causal_hits = sum(1 for m in causal_markers if m in lower)

    practical_markers = ["for example", "e.g.", "production", "query", "endpoint", "test", "cache", "index", "o(", "ms", "latency", "deploy"]
    practical_hits = sum(1 for m in practical_markers if m in lower)

    length_factor = min(1.0, word_count / 55.0)
    sentences = [s.strip() for s in re.split(r"[.!?]+", cleaned) if len(s.strip()) > 8]

    tech_corr = min(10.0, round(2.0 + 7.5 * concept_ratio + min(1.0, causal_hits * 0.3), 1))
    concept_und = min(10.0, round(2.0 + 6.5 * concept_ratio + 1.5 * length_factor, 1))
    prob_solve = min(10.0, round(1.8 + min(3.5, causal_hits * 1.1) + 4.5 * concept_ratio, 1))
    expl_qual = min(10.0, round(2.0 + 3.5 * length_factor + 3.5 * concept_ratio + min(1.0, len(sentences) * 0.3), 1))
    comm_clar = min(10.0, round(2.5 + 3.5 * min(1.0, len(sentences) / 3.0) + 3.5 * min(1.0, lexical_diversity / 0.65), 1))
    prac_app = min(10.0, round(1.5 + min(4.5, practical_hits * 1.4) + 3.5 * concept_ratio, 1))

    # Penalty if zero domain concepts were matched (e.g. generic/off-topic essay)
    if len(matched_concepts) == 0:
        tech_corr = min(tech_corr, 2.5)
        concept_und = min(concept_und, 2.5)
        prob_solve = min(prob_solve, 2.5)
        prac_app = min(prac_app, 2.0)

    rubric_scores = {
        "technical_correctness": tech_corr,
        "conceptual_understanding": concept_und,
        "problem_solving_approach": prob_solve,
        "explanation_quality": expl_qual,
        "communication_clarity": comm_clar,
        "practical_application": prac_app,
    }
    weights = question.rubric_weights or {
        "technical_correctness": 0.30,
        "conceptual_understanding": 0.20,
        "problem_solving_approach": 0.15,
        "explanation_quality": 0.15,
        "communication_clarity": 0.10,
        "practical_application": 0.10,
    }
    total_out_of_10 = round(sum(rubric_scores[k] * float(weights.get(k, 0.0)) for k in rubric_scores), 2)

    quotes = sentences[:2] if sentences else [cleaned[:180]]
    suggestions: list[str] = []
    if missed_concepts:
        suggestions.append(
            f"Cover missing {question.skill_name} concepts: {', '.join(missed_concepts[:4])}."
        )
    if causal_hits == 0:
        suggestions.append("Explain cause-and-effect and architectural trade-offs explicitly.")
    if practical_hits == 0:
        suggestions.append("Ground your explanation with a concrete implementation or debugging example.")
    if not suggestions:
        suggestions.append("Strong technical depth; consider adding measurable latency/complexity bounds.")

    explanation = (
        f"Evaluated {word_count}-word answer on {question.skill_name}: matched {len(matched_concepts)}/{len(expected)} "
        f"key concepts ({', '.join(matched_concepts) or 'none'}), {causal_hits} reasoning indicator(s), "
        f"and {practical_hits} practical signal(s)."
    )
    confidence = round(min(0.95, 0.65 + 0.15 * length_factor + 0.15 * (1.0 if len(matched_concepts) else 0.0)), 2)

    return {
        "rubric_scores": rubric_scores,
        "score_out_of_10": total_out_of_10,
        "explanation": explanation,
        "improvement_suggestions": suggestions,
        "evidence_quotes": quotes,
        "evaluation_confidence": confidence,
        "evaluator_mode": "DETERMINISTIC_RUBRIC",
    }


async def submit_and_evaluate_interview_response(
    db: Session,
    student: User,
    attempt: AssessmentAttempt,
    question_id: str,
    response_text: str,
    response_time_seconds: int | None = None,
) -> tuple[InterviewResponse, InterviewEvaluation]:
    if attempt.assessment_type != "TECHNICAL_INTERVIEW":
        raise ValueError("Attempt is not a TECHNICAL_INTERVIEW.")
    if attempt.status not in {"IN_PROGRESS", "SUBMITTED"}:
        raise ValueError(f"Attempt is {attempt.status}.")
    if not enforce_attempt_timer(attempt):
        attempt.status = "EXPIRED"
        db.commit()
        raise ValueError("Server-side interview timer has expired.")

    session = db.query(InterviewSession).filter(InterviewSession.attempt_id == attempt.id).first()
    if not session:
        raise LookupError("Interview session not found.")

    q = (
        db.query(InterviewQuestion)
        .filter(InterviewQuestion.id == question_id, InterviewQuestion.session_id == session.id)
        .first()
    )
    if not q:
        raise LookupError("Interview question does not belong to this session.")

    existing_resp = db.query(InterviewResponse).filter(InterviewResponse.question_id == q.id).first()
    if existing_resp:
        existing_resp.student_response = response_text.strip()
        existing_resp.response_time_seconds = response_time_seconds
        existing_resp.submitted_at = _utcnow()
        resp_row = existing_resp
    else:
        resp_row = InterviewResponse(
            question_id=q.id,
            student_id=student.id,
            student_response=response_text.strip(),
            response_time_seconds=response_time_seconds,
        )
        db.add(resp_row)
    db.flush()

    ai_parsed = await _optional_gemini_rubric_assist(q, response_text)
    if ai_parsed:
        weights = q.rubric_weights or {
            "technical_correctness": 0.30,
            "conceptual_understanding": 0.20,
            "problem_solving_approach": 0.15,
            "explanation_quality": 0.15,
            "communication_clarity": 0.10,
            "practical_application": 0.10,
        }
        rubric_scores = {k: round(float(ai_parsed[k]), 1) for k in weights}
        total_10 = round(sum(rubric_scores[k] * float(w) for k, w in weights.items()), 2)
        eval_payload = {
            "rubric_scores": rubric_scores,
            "score_out_of_10": total_10,
            "explanation": str(ai_parsed.get("explanation") or "Evaluated against 6-criterion rubric."),
            "improvement_suggestions": [str(x) for x in (ai_parsed.get("improvement_suggestions") or [])[:5]],
            "evidence_quotes": [response_text.strip()[:160]],
            "evaluation_confidence": 0.82,
            "evaluator_mode": "GEMINI_VALIDATED_RUBRIC",
        }
    else:
        eval_payload = _score_interview_response_deterministic(q, response_text)

    existing_eval = db.query(InterviewEvaluation).filter(InterviewEvaluation.response_id == resp_row.id).first()
    if existing_eval:
        for k, v in eval_payload.items():
            setattr(existing_eval, k, v)
        existing_eval.evaluated_at = _utcnow()
        eval_row = existing_eval
    else:
        eval_row = InterviewEvaluation(response_id=resp_row.id, **eval_payload)
        db.add(eval_row)

    db.commit()
    db.refresh(resp_row)
    db.refresh(eval_row)
    return resp_row, eval_row


def finalize_interview_session(db: Session, student: User, attempt: AssessmentAttempt) -> AssessmentResult:
    """Aggregate per-question interview evaluations into session score /10 + downstream evidence."""
    session = db.query(InterviewSession).filter(InterviewSession.attempt_id == attempt.id).first()
    if not session:
        raise LookupError("Interview session not found.")

    questions = (
        db.query(InterviewQuestion)
        .filter(InterviewQuestion.session_id == session.id)
        .order_by(InterviewQuestion.question_order.asc())
        .all()
    )
    evals: list[tuple[InterviewQuestion, InterviewEvaluation]] = []
    for q in questions:
        r = db.query(InterviewResponse).filter(InterviewResponse.question_id == q.id).first()
        ev = db.query(InterviewEvaluation).filter(InterviewEvaluation.response_id == r.id).first() if r else None
        if ev:
            evals.append((q, ev))

    if not evals:
        raise ValueError("Submit at least one interview response before finalizing evaluation.")

    overall_10 = round(sum(ev.score_out_of_10 for _, ev in evals) / len(questions), 2)
    pct = round((overall_10 / 10.0) * 100.0, 1)

    agg_rubric: dict[str, float] = {}
    rubric_keys = [
        "technical_correctness",
        "conceptual_understanding",
        "problem_solving_approach",
        "explanation_quality",
        "communication_clarity",
        "practical_application",
    ]
    for rk in rubric_keys:
        agg_rubric[rk] = round(
            sum(float(ev.rubric_scores.get(rk, 0.0)) for _, ev in evals) / len(questions), 2
        )

    strengths = [q.skill_name for q, ev in evals if ev.score_out_of_10 >= 7.0]
    weak_topics = [q.skill_name for q, ev in evals if ev.score_out_of_10 < 5.5]
    unanswered_q = [q.skill_name for q in questions if q.id not in {eq.id for eq, _ in evals}]
    weak_topics.extend([u for u in unanswered_q if u not in weak_topics])

    avg_conf = round(sum(ev.evaluation_confidence for _, ev in evals) / len(evals), 2)
    summary = (
        f"Technical Interview scored {overall_10}/10 across {len(evals)}/{len(questions)} answered prompts. "
        + (f"Strongest areas: {', '.join(strengths)}. " if strengths else "")
        + (f"Focus improvement areas: {', '.join(weak_topics)}." if weak_topics else "")
    )

    session.overall_score_out_of_10 = overall_10
    session.rubric_breakdown = agg_rubric
    session.strengths = strengths
    session.improvement_areas = weak_topics
    session.summary_feedback = summary
    session.evaluation_confidence = avg_conf
    session.status = "EVALUATED"

    attempt.status = "SUBMITTED"
    attempt.submitted_at = _utcnow()
    attempt.total_score = overall_10
    attempt.max_score = 10.0
    attempt.percentage = pct

    elapsed = max(0, int((_utcnow() - _as_utc(attempt.started_at)).total_seconds()))
    skill_breakdown = {
        q.skill_name: {"score_out_of_10": ev.score_out_of_10, "percentage": round(ev.score_out_of_10 * 10.0, 1)}
        for q, ev in evals
    }

    existing_res = db.query(AssessmentResult).filter(AssessmentResult.attempt_id == attempt.id).first()
    if existing_res:
        existing_res.score = overall_10
        existing_res.percentage = pct
        existing_res.time_taken_seconds = elapsed
        existing_res.weak_topics = weak_topics
        existing_res.strengths = strengths
        existing_res.feedback_summary = summary
        existing_res.skill_breakdown = skill_breakdown
        existing_res.needs_reassessment = overall_10 < 6.0
        res_row = existing_res
    else:
        res_row = AssessmentResult(
            attempt_id=attempt.id,
            institution_id=student.institution_id,
            student_id=student.id,
            assessment_type="TECHNICAL_INTERVIEW",
            score=overall_10,
            max_score=10.0,
            percentage=pct,
            accuracy_pct=pct,
            time_taken_seconds=elapsed,
            weak_topics=weak_topics,
            strengths=strengths,
            feedback_summary=summary,
            skill_breakdown=skill_breakdown,
            needs_reassessment=overall_10 < 6.0,
        )
        db.add(res_row)

    db.add(
        AssessmentAuditLog(
            institution_id=student.institution_id,
            attempt_id=attempt.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="INTERVIEW_EVALUATED",
            details={"overall_score_out_of_10": overall_10, "answered": len(evals), "total": len(questions)},
        )
    )
    db.flush()

    # Feed high-scoring interview topics as PARTIALLY_SUPPORTED evidence (never VERIFIED!)
    skill_inputs = [
        {
            "skill": q.skill_name,
            "score": round(ev.score_out_of_10 * 10.0, 1),
            "assessment_id": res_row.id,
            "title": f"Technical Interview ({attempt.target_role})",
        }
        for q, ev in evals
        if ev.score_out_of_10 >= 6.5
    ]
    _sync_skill_evidence_and_gaps(db, student, skill_inputs)

    db.commit()
    db.refresh(res_row)
    return res_row
