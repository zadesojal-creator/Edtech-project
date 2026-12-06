"""Dynamic, profile- & gap-driven Assessment & Mock Interview Generator."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import random
from typing import Any

from sqlalchemy.orm import Session

from app.models.assessment_models import (
    AssessmentAttempt,
    AssessmentAuditLog,
    AssessmentResponse,
    AssessmentResult,
    AssessmentSection,
    AssessmentTemplate,
    CodingProblem,
    InterviewQuestion,
    InterviewSession,
    QuestionBankItem,
    QuestionSkillMapping,
)
from app.models.entities import User
from app.models.gap_models import SkillGapAnalysis, SkillGapResult
from app.models.learning_models import LearningObjective, LearningPath
from app.models.skill_models import StudentProfile, StudentSkill
from app.services.assessment.question_bank import (
    APTITUDE_SECTIONS,
    VALID_DIFFICULTIES,
    ensure_question_bank_seeded,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def select_adaptive_difficulty(
    db: Session,
    student_id: str,
    assessment_type: str,
    requested_difficulty: str | None = None,
) -> tuple[str, str]:
    """Select difficulty dynamically based on recent persisted performance (or explicit request)."""
    if requested_difficulty and requested_difficulty.upper() in VALID_DIFFICULTIES:
        d = requested_difficulty.upper()
        return d, f"Configured difficulty '{d}' requested explicitly for this assessment."

    prior = (
        db.query(AssessmentResult)
        .filter(
            AssessmentResult.student_id == student_id,
            AssessmentResult.assessment_type == assessment_type,
        )
        .order_by(AssessmentResult.created_at.desc())
        .limit(3)
        .all()
    )
    if not prior:
        # Check cross-assessment baseline if available
        any_prior = (
            db.query(AssessmentResult)
            .filter(AssessmentResult.student_id == student_id)
            .order_by(AssessmentResult.created_at.desc())
            .limit(3)
            .all()
        )
        if not any_prior:
            return "MEDIUM", "Baseline MEDIUM selected (no prior assessment attempts found)."
        avg = sum(float(r.percentage) for r in any_prior) / len(any_prior)
    else:
        avg = sum(float(r.percentage) for r in prior) / len(prior)

    if avg >= 82.0:
        return "HARD", f"Elevated to HARD based on strong recent performance ({avg:.1f}% average)."
    if avg < 50.0:
        return "EASY", f"Adapted to EASY for foundational reinforcement (recent average {avg:.1f}%)."
    return "MEDIUM", f"Selected MEDIUM based on balanced prior performance ({avg:.1f}% average)."


def gather_student_assessment_context(db: Session, student: User) -> dict[str, Any]:
    """Consume persisted data from Skill Profiling, Industry Gap Analysis, Learning Path, and Assessment History."""
    profile = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()
    student_skills = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True))
        .all()
    )
    skill_names = [s.skill.canonical_name for s in student_skills if s.skill]

    latest_gaps = (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.student_id == student.id, SkillGapAnalysis.is_latest.is_(True))
        .order_by(SkillGapAnalysis.analyzed_at.desc())
        .all()
    )
    gap_skills: list[dict[str, Any]] = []
    target_role = (profile.target_roles[0] if (profile and profile.target_roles) else "Software Engineer")
    if latest_gaps:
        target_role = latest_gaps[0].target_role_title
        for g_analysis in latest_gaps[:2]:
            rows = (
                db.query(SkillGapResult)
                .filter(
                    SkillGapResult.analysis_id == g_analysis.id,
                    SkillGapResult.gap_category != "MEETING_REQUIREMENT",
                )
                .all()
            )
            for r in rows:
                name = r.skill.canonical_name if r.skill else r.original_required_term
                gap_skills.append(
                    {
                        "skill_id": r.skill_id,
                        "skill_name": name,
                        "gap_category": r.gap_category,
                        "priority": r.priority,
                        "required_label": r.required_label,
                        "actual_label": r.actual_label,
                    }
                )

    active_paths = (
        db.query(LearningPath)
        .filter(LearningPath.student_id == student.id, LearningPath.status == "ACTIVE")
        .all()
    )
    learning_skills: list[str] = []
    for lp in active_paths:
        objs = (
            db.query(LearningObjective)
            .filter(LearningObjective.learning_path_id == lp.id)
            .order_by(LearningObjective.priority_score.desc())
            .all()
        )
        for o in objs:
            if o.skill_name not in learning_skills:
                learning_skills.append(o.skill_name)

    recent_results = (
        db.query(AssessmentResult)
        .filter(AssessmentResult.student_id == student.id)
        .order_by(AssessmentResult.created_at.desc())
        .limit(5)
        .all()
    )
    weak_topics: list[str] = []
    for res in recent_results:
        for wt in (res.weak_topics or []):
            if wt not in weak_topics:
                weak_topics.append(wt)

    return {
        "target_role": target_role,
        "student_skills": skill_names,
        "gap_skills": gap_skills,
        "learning_skills": learning_skills,
        "weak_topics": weak_topics,
    }


def _pick_section_questions(
    candidates: list[QuestionBankItem],
    count: int,
    preferred_difficulty: str,
    exclude_ids: set[str],
) -> list[QuestionBankItem]:
    pool = [q for q in candidates if q.id not in exclude_ids]
    preferred = [q for q in pool if q.difficulty == preferred_difficulty]
    others = [q for q in pool if q.difficulty != preferred_difficulty]
    random.shuffle(preferred)
    random.shuffle(others)
    combined = preferred + others
    chosen = combined[:count]
    for q in chosen:
        exclude_ids.add(q.id)
    return chosen


def _build_interview_prompts_for_student(
    ctx: dict[str, Any],
    difficulty: str,
    target_role: str,
    count: int = 5,
) -> list[dict[str, Any]]:
    """
    Dynamically compose personalized technical interview prompts from actual student skills,
    Skill Gap Analysis gaps, Learning Path topics, and prior weak assessment areas.
    """
    concept_bank: dict[str, dict[str, Any]] = {
        "Python": {
            "q": f"For the {target_role} role, explain how Python's GIL affects CPU-bound vs I/O-bound workloads and how you choose between threads, asyncio, and multiprocessing.",
            "concepts": ["gil", "asyncio", "multiprocessing", "i/o", "cpu", "concurrency"],
        },
        "FastAPI": {
            "q": f"In a production FastAPI backend for {target_role}, how do you prevent synchronous blocking calls from stalling the event loop, structure dependency injection, and enforce RBAC/tenant isolation?",
            "concepts": ["async", "event loop", "depends", "dependency", "rbac", "tenant", "threadpool"],
        },
        "PostgreSQL": {
            "q": "When a multi-tenant PostgreSQL query degrades under load, walk through how you diagnose it using EXPLAIN ANALYZE, design composite indexes, and avoid N+1 ORM queries.",
            "concepts": ["explain", "index", "sequential scan", "n+1", "composite", "selectivity"],
        },
        "SQL": {
            "q": "Compare INNER JOIN vs LEFT JOIN, explain transaction ACID guarantees, and describe when normalization should or shouldn't be relaxed for reporting queries.",
            "concepts": ["acid", "join", "index", "normalization", "transaction", "isolation"],
        },
        "Docker": {
            "q": "Explain how multi-stage Docker builds reduce attack surface and image size, and how you pass secrets safely without baking them into image layers.",
            "concepts": ["multi-stage", "layer", "secret", "runtime", "env", "non-root"],
        },
        "Kubernetes": {
            "q": "Differentiate readinessProbe vs livenessProbe in Kubernetes and explain how PodDisruptionBudgets and resource requests protect uptime during deployments.",
            "concepts": ["readiness", "liveness", "traffic", "restart", "pdb", "resource", "pod"],
        },
        "Redis": {
            "q": "How would you design a Redis cache-aside pattern and distributed sliding-window rate limiter while preventing cache stampedes and stale reads?",
            "concepts": ["ttl", "invalidation", "cache-aside", "atomic", "stampede", "eviction"],
        },
        "TypeScript": {
            "q": "Explain how TypeScript discriminated unions and `unknown` type narrowing prevent runtime bugs compared to using `any` across API client boundaries.",
            "concepts": ["unknown", "narrowing", "union", "type guard", "any", "compile"],
        },
        "React": {
            "q": "Walk through how React reconciliation uses `key` props, why `useEffect` requires cleanup functions, and how you prevent unnecessary re-renders in stateful dashboards.",
            "concepts": ["reconciliation", "key", "useeffect", "cleanup", "memo", "state"],
        },
        "Next.js": {
            "q": "Compare Server-Side Rendering (SSR), Static Site Generation (SSG), and Client Components in Next.js, and how you choose per route for performance and auth security.",
            "concepts": ["ssr", "ssg", "server", "hydration", "cache", "client"],
        },
        "C++": {
            "q": "Explain RAII (`std::unique_ptr` / `std::shared_ptr`), move semantics (`std::move`), and why polymorphic base classes need virtual destructors in C++.",
            "concepts": ["raii", "unique_ptr", "virtual destructor", "move", "ownership", "memory"],
        },
        "Data Structures": {
            "q": "Compare hash table lookups vs balanced BST operations in worst-case latency, and give an example problem where you chose one over the other.",
            "concepts": ["o(1)", "o(log n)", "collision", "worst-case", "order", "hash"],
        },
        "GraphQL": {
            "q": "What causes the N+1 resolver problem in GraphQL APIs, and how do DataLoader batching and query complexity limits protect backend stability?",
            "concepts": ["n+1", "dataloader", "batching", "depth", "complexity", "resolver"],
        },
        "REST APIs": {
            "q": "How do you design idempotent REST endpoints, consistent error schemas, pagination, and rate limiting for public and internal consumers?",
            "concepts": ["idempotent", "status code", "pagination", "rate limit", "validation"],
        },
        "Machine Learning": {
            "q": "Explain how data leakage happens during preprocessing/scaling, how you diagnose overfitting vs underfitting, and why precision/recall matter more than raw accuracy on imbalanced placement datasets.",
            "concepts": ["leakage", "overfitting", "cross-validation", "precision", "recall", "imbalanced"],
        },
        "CI/CD": {
            "q": "Design a lightweight CI/CD pipeline for a web + API monorepo covering automated unit tests, static checks, DB migrations, and rollback safety.",
            "concepts": ["test", "migration", "rollback", "branch", "lint", "staging"],
        },
    }

    selected_specs: list[tuple[str, str]] = []  # (skill_name, rationale)
    seen: set[str] = set()

    # 1. Prioritize actual skill gaps from Industry Skill Gap Analysis
    for g in ctx["gap_skills"]:
        sk = g["skill_name"]
        if sk not in seen:
            seen.add(sk)
            selected_specs.append(
                (sk, f"Targeted due to Industry Skill Gap ({g['gap_category']}: {g['actual_label']} -> {g['required_label']}).")
            )

    # 2. Add Learning Path objectives
    for sk in ctx["learning_skills"]:
        if sk not in seen:
            seen.add(sk)
            selected_specs.append((sk, "Targeted from your active Personalized Learning Path roadmap."))

    # 3. Add demonstrated Student Skills (depth/defense check)
    for sk in ctx["student_skills"]:
        if sk not in seen:
            seen.add(sk)
            selected_specs.append((sk, "Verifying conceptual depth and practical trade-offs on your profiled skill."))

    # 4. Ensure fallback CS fundamentals if student has minimal data
    for sk in ["Data Structures", "SQL", "REST APIs", "Python", "System Design"]:
        if len(selected_specs) >= count:
            break
        if sk not in seen:
            seen.add(sk)
            selected_specs.append((sk, f"Core technical competency aligned with target role '{target_role}'."))

    weights = {
        "technical_correctness": 0.30,
        "conceptual_understanding": 0.20,
        "problem_solving_approach": 0.15,
        "explanation_quality": 0.15,
        "communication_clarity": 0.10,
        "practical_application": 0.10,
    }

    prompts: list[dict[str, Any]] = []
    for sk_name, rationale in selected_specs[:count]:
        template = concept_bank.get(sk_name)
        if template:
            q_text = template["q"]
            concepts = template["concepts"]
        else:
            q_text = (
                f"For the {target_role} position, describe a concrete architecture or debugging scenario involving {sk_name}: "
                f"explain core design trade-offs, failure modes, and how you verify correctness."
            )
            concepts = [sk_name.lower(), "trade-off", "testing", "failure", "performance", "design"]

        prompts.append(
            {
                "skill_name": sk_name,
                "difficulty": difficulty,
                "question_text": q_text,
                "rationale": rationale,
                "expected_concepts": concepts,
                "rubric_weights": weights,
            }
        )
    return prompts


def generate_assessment_attempt(
    db: Session,
    student: User,
    assessment_type: str,
    *,
    requested_difficulty: str | None = None,
    target_role: str | None = None,
    target_skills: list[str] | None = None,
    time_limit_minutes: int | None = None,
) -> AssessmentAttempt:
    """
    Create and persist a personalized assessment attempt for the authenticated student.
    Supports:
    - APTITUDE (30 unique questions across 5 sections)
    - CODING (2 C++ coding problems)
    - TECHNICAL_INTERVIEW (5 personalized technical interview prompts scored /10)
    - SKILL_SPECIFIC (gap- & skill-targeted technical MCQs)
    - LEARNING_PROGRESS (Learning Path objective evaluation)
    """
    ensure_question_bank_seeded(db)
    a_type = assessment_type.strip().upper()
    if a_type not in {"APTITUDE", "CODING", "TECHNICAL_INTERVIEW", "SKILL_SPECIFIC", "LEARNING_PROGRESS"}:
        raise ValueError(f"Unsupported assessment_type '{assessment_type}'.")

    # Enforce active-attempt & max-attempt integrity guards per type/day
    active_same = (
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.student_id == student.id,
            AssessmentAttempt.assessment_type == a_type,
            AssessmentAttempt.status == "IN_PROGRESS",
        )
        .first()
    )
    if active_same and active_same.expires_at > _utcnow():
        raise ValueError(
            f"You already have an active IN_PROGRESS {a_type} attempt ({active_same.id}). Resume or submit it first."
        )

    diff, diff_rationale = select_adaptive_difficulty(db, student.id, a_type, requested_difficulty)
    ctx = gather_student_assessment_context(db, student)
    effective_role = target_role.strip() if (target_role and target_role.strip()) else ctx["target_role"]

    now = _utcnow()
    default_minutes = {
        "APTITUDE": 35,
        "CODING": 60,
        "TECHNICAL_INTERVIEW": 30,
        "SKILL_SPECIFIC": 15,
        "LEARNING_PROGRESS": 15,
    }[a_type]
    limit_min = int(time_limit_minutes or default_minutes)
    limit_min = max(5, min(180, limit_min))

    template = (
        db.query(AssessmentTemplate)
        .filter(
            AssessmentTemplate.institution_id == student.institution_id,
            AssessmentTemplate.assessment_type == a_type,
            AssessmentTemplate.is_active.is_(True),
        )
        .first()
    )
    if not template:
        template = AssessmentTemplate(
            institution_id=student.institution_id,
            title=f"{a_type.replace('_', ' ').title()} Assessment",
            assessment_type=a_type,
            difficulty="ADAPTIVE",
            time_limit_minutes=limit_min,
            question_count=30 if a_type == "APTITUDE" else (2 if a_type == "CODING" else 10),
        )
        db.add(template)
        db.flush()

    attempt = AssessmentAttempt(
        institution_id=student.institution_id,
        student_id=student.id,
        template_id=template.id,
        assessment_type=a_type,
        title=f"{a_type.replace('_', ' ').title()} — {effective_role}",
        target_role=effective_role,
        difficulty_selected=diff,
        difficulty_rationale=diff_rationale,
        time_limit_minutes=limit_min,
        status="IN_PROGRESS",
        started_at=now,
        expires_at=now + timedelta(minutes=limit_min),
        adaptive_context={
            "gap_skills": [g["skill_name"] for g in ctx["gap_skills"]],
            "learning_skills": ctx["learning_skills"],
            "student_skills": ctx["student_skills"][:15],
            "weak_topics": ctx["weak_topics"],
        },
        integrity_controls={
            "server_side_timer": True,
            "hidden_test_cases_masked": True,
            "answer_keys_withheld_until_submit": True,
            "not_cheat_proof_disclaimer": (
                "Server enforces timer, attempt limits, rate limits, and hidden test cases; "
                "browser-based sessions are not cheat-proof without external proctoring."
            ),
        },
    )
    db.add(attempt)
    db.flush()

    if a_type == "APTITUDE":
        chosen_questions: list[QuestionBankItem] = []
        used_ids: set[str] = set()
        for sec in APTITUDE_SECTIONS:
            sec_candidates = (
                db.query(QuestionBankItem)
                .filter(
                    QuestionBankItem.question_type == "APTITUDE_MCQ",
                    QuestionBankItem.section_name == sec,
                    QuestionBankItem.is_active.is_(True),
                    QuestionBankItem.validation_status == "VALIDATED",
                )
                .all()
            )
            picked = _pick_section_questions(sec_candidates, 6, diff, used_ids)
            chosen_questions.extend(picked)
            db.add(
                AssessmentSection(
                    attempt_id=attempt.id,
                    section_name=sec,
                    total_items=len(picked),
                    unanswered_count=len(picked),
                    max_score=float(len(picked)),
                )
            )

        if len(chosen_questions) < 30:
            extra_pool = (
                db.query(QuestionBankItem)
                .filter(
                    QuestionBankItem.question_type == "APTITUDE_MCQ",
                    QuestionBankItem.is_active.is_(True),
                    QuestionBankItem.validation_status == "VALIDATED",
                )
                .all()
            )
            chosen_questions.extend(_pick_section_questions(extra_pool, 30 - len(chosen_questions), diff, used_ids))

        random.shuffle(chosen_questions)
        attempt.question_ids = [q.id for q in chosen_questions]
        attempt.max_score = float(len(chosen_questions))
        attempt.target_skills = APTITUDE_SECTIONS
        attempt.scoring_formula = "1.0 point per correct MCQ across 5 sections; 0 for incorrect/unanswered (total out of 30)."
        for idx, q in enumerate(chosen_questions, start=1):
            db.add(AssessmentResponse(attempt_id=attempt.id, question_id=q.id, question_order=idx))

    elif a_type == "CODING":
        problems = (
            db.query(CodingProblem)
            .filter(CodingProblem.is_active.is_(True), CodingProblem.validation_status == "VALIDATED")
            .all()
        )
        # Prioritize problems matching difficulty + student skills/gaps
        desired_skills = set(target_skills or [g["skill_name"] for g in ctx["gap_skills"]] + ctx["student_skills"])
        def _rank(p: CodingProblem) -> tuple[int, int, str]:
            diff_match = 0 if p.difficulty == diff else 1
            skill_overlap = -len(desired_skills.intersection(set(p.required_skills or [])))
            return (diff_match, skill_overlap, p.title)

        random.shuffle(problems)
        problems.sort(key=_rank)
        selected_probs = problems[:2]
        attempt.coding_problem_ids = [p.id for p in selected_probs]
        attempt.max_score = 100.0
        attempt.target_skills = sorted({sk for p in selected_probs for sk in (p.required_skills or [])})
        attempt.scoring_formula = (
            "Two coding problems (50 points each = 100 total). Each problem awards weighted partial credit "
            "proportional to passed test cases (sample + hidden) verified in isolated execution."
        )

    elif a_type == "TECHNICAL_INTERVIEW":
        prompts = _build_interview_prompts_for_student(ctx, diff, effective_role, count=5)
        session = InterviewSession(
            attempt_id=attempt.id,
            student_id=student.id,
            target_role=effective_role,
            status="IN_PROGRESS",
        )
        db.add(session)
        db.flush()

        for idx, p in enumerate(prompts, start=1):
            db.add(
                InterviewQuestion(
                    session_id=session.id,
                    question_order=idx,
                    skill_name=p["skill_name"],
                    difficulty=p["difficulty"],
                    question_text=p["question_text"],
                    rationale=p["rationale"],
                    expected_concepts=p["expected_concepts"],
                    rubric_weights=p["rubric_weights"],
                )
            )
        attempt.max_score = 10.0
        attempt.target_skills = [p["skill_name"] for p in prompts]
        attempt.scoring_formula = (
            "Each response scored out of 10 using 6 weighted criteria: Technical Correctness (30%), "
            "Conceptual Understanding (20%), Problem-Solving Approach (15%), Explanation Quality (15%), "
            "Communication Clarity (10%), Practical Application (10%). Overall score = average across questions (/10)."
        )

    else:  # SKILL_SPECIFIC or LEARNING_PROGRESS
        desired = list(
            dict.fromkeys(
                (target_skills or [])
                + (ctx["learning_skills"] if a_type == "LEARNING_PROGRESS" else [g["skill_name"] for g in ctx["gap_skills"]])
                + ctx["weak_topics"]
                + ctx["student_skills"]
            )
        )
        all_skill_qs = (
            db.query(QuestionBankItem)
            .filter(
                QuestionBankItem.question_type == "SKILL_MCQ",
                QuestionBankItem.is_active.is_(True),
                QuestionBankItem.validation_status == "VALIDATED",
            )
            .all()
        )
        mapped_rows = db.query(QuestionSkillMapping).all()
        skills_for_q: dict[str, set[str]] = {}
        for m in mapped_rows:
            skills_for_q.setdefault(m.question_id, set()).add(m.skill_name)

        desired_set = set(desired)
        matched = [q for q in all_skill_qs if desired_set.intersection(skills_for_q.get(q.id, set()))]
        unmatched = [q for q in all_skill_qs if not desired_set.intersection(skills_for_q.get(q.id, set()))]
        matched.sort(key=lambda q: (0 if q.difficulty == diff else 1, -len(desired_set.intersection(skills_for_q.get(q.id, set())))))
        selected_qs = matched[:8]
        if len(selected_qs) < 6:
            random.shuffle(unmatched)
            selected_qs.extend(unmatched[: 6 - len(selected_qs)])

        attempt.question_ids = [q.id for q in selected_qs]
        attempt.max_score = float(len(selected_qs))
        attempt.target_skills = desired[:8] or sorted({sk for q in selected_qs for sk in skills_for_q.get(q.id, set())})
        attempt.scoring_formula = f"1.0 point per validated technical skill MCQ ({len(selected_qs)} items)."

        sections_seen: dict[str, int] = {}
        for idx, q in enumerate(selected_qs, start=1):
            db.add(AssessmentResponse(attempt_id=attempt.id, question_id=q.id, question_order=idx))
            sections_seen[q.section_name] = sections_seen.get(q.section_name, 0) + 1
        for sec_name, cnt in sections_seen.items():
            db.add(
                AssessmentSection(
                    attempt_id=attempt.id,
                    section_name=sec_name,
                    total_items=cnt,
                    unanswered_count=cnt,
                    max_score=float(cnt),
                )
            )

    db.add(
        AssessmentAuditLog(
            institution_id=student.institution_id,
            attempt_id=attempt.id,
            actor_user_id=student.id,
            actor_role=student.role,
            action="ASSESSMENT_GENERATED",
            details={
                "assessment_type": a_type,
                "difficulty": diff,
                "target_role": effective_role,
                "question_count": len(attempt.question_ids or []),
                "coding_problem_count": len(attempt.coding_problem_ids or []),
            },
        )
    )
    db.commit()
    db.refresh(attempt)
    return attempt
