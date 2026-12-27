"""Validated, versioned Question Bank and C++ Coding Problem Catalog."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings

from app.models.assessment_models import (
    CodingProblem,
    CodingTestCase,
    QuestionBankItem,
    QuestionOption,
    QuestionSkillMapping,
    QuestionVersion,
)
from app.services.skills.dictionaries import ensure_skill_catalog_seeded, get_or_create_skill

APTITUDE_SECTIONS = [
    "Quantitative Aptitude",
    "Logical Reasoning",
    "Verbal Ability",
    "Analytical Reasoning",
    "Problem Solving",
]

VALID_DIFFICULTIES = {"EASY", "MEDIUM", "HARD"}
VALID_QUESTION_TYPES = {"APTITUDE_MCQ", "SKILL_MCQ", "INTERVIEW_PROMPT"}


def compute_content_hash(question_type: str, question_text: str) -> str:
    norm = f"{question_type.strip().upper()}::{' '.join(question_text.strip().lower().split())}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def validate_question_payload(
    question_text: str,
    question_type: str,
    difficulty: str,
    options: list[str] | None,
    correct_option_index: int | None,
    explanation: str,
) -> None:
    """Validate question structure before permitting storage or activation."""
    if not question_text or len(question_text.strip()) < 10:
        raise ValueError("Question text must be at least 10 characters.")
    if question_type not in VALID_QUESTION_TYPES:
        raise ValueError(f"Unsupported question_type '{question_type}'.")
    if difficulty not in VALID_DIFFICULTIES:
        raise ValueError(f"Unsupported difficulty '{difficulty}'.")
    if not explanation or len(explanation.strip()) < 8:
        raise ValueError("Explanation is required for every validated question.")
    if question_type in {"APTITUDE_MCQ", "SKILL_MCQ"}:
        if not options or len(options) < 2:
            raise ValueError("MCQ questions must provide at least 2 answer options.")
        if any(not o or not str(o).strip() for o in options):
            raise ValueError("MCQ options cannot be blank.")
        if len({str(o).strip().lower() for o in options}) < len(options):
            raise ValueError("MCQ options must be distinct.")
        if correct_option_index is None or not (0 <= correct_option_index < len(options)):
            raise ValueError("correct_option_index must point to a valid option index.")


def create_question_item(
    db: Session,
    *,
    institution_id: str | None,
    question_text: str,
    question_type: str,
    section_name: str,
    topic: str,
    difficulty: str,
    options: list[str] | None,
    correct_option_index: int | None,
    explanation: str,
    skill_names: list[str],
    source: str = "CURATED_BANK",
    generation_method: str = "EXPERT_AUTHORED",
    validation_status: str = "VALIDATED",
    evaluation_rubric: dict[str, Any] | None = None,
    created_by: str | None = None,
) -> QuestionBankItem:
    validate_question_payload(
        question_text=question_text,
        question_type=question_type,
        difficulty=difficulty,
        options=options,
        correct_option_index=correct_option_index,
        explanation=explanation,
    )
    c_hash = compute_content_hash(question_type, question_text)
    if db.query(QuestionBankItem).filter(QuestionBankItem.content_hash == c_hash).first():
        raise ValueError("Duplicate question detected in Question Bank.")

    item = QuestionBankItem(
        institution_id=institution_id,
        question_text=question_text.strip(),
        question_type=question_type,
        section_name=section_name.strip(),
        topic=topic.strip(),
        difficulty=difficulty,
        correct_option_index=correct_option_index,
        evaluation_rubric=evaluation_rubric or {},
        explanation=explanation.strip(),
        source=source,
        generation_method=generation_method,
        validation_status=validation_status,
        content_hash=c_hash,
        is_active=(validation_status == "VALIDATED"),
        current_version=1,
        created_by=created_by,
    )
    db.add(item)
    db.flush()

    if options:
        for idx, text in enumerate(options):
            db.add(QuestionOption(question_id=item.id, option_index=idx, option_text=str(text).strip()))

    ensure_skill_catalog_seeded(db)
    for sk_name in skill_names:
        sk = get_or_create_skill(db, sk_name)
        db.add(QuestionSkillMapping(question_id=item.id, skill_id=sk.id, skill_name=sk.canonical_name))

    db.add(
        QuestionVersion(
            question_id=item.id,
            version_number=1,
            snapshot={
                "question_text": item.question_text,
                "difficulty": item.difficulty,
                "options": options or [],
                "correct_option_index": correct_option_index,
                "explanation": item.explanation,
                "validation_status": validation_status,
            },
            changed_by=created_by,
            change_reason="Initial validated entry",
        )
    )
    db.flush()
    return item


# ---------------------------------------------------------------------------
# Validated Seed Catalog: 45 Aptitude MCQs (9 per section x 5 sections)
# + 24 Skill-Specific MCQs across core placement & gap skills
# ---------------------------------------------------------------------------

_APTITUDE_SEED: list[dict[str, Any]] = [
    # --- Quantitative Aptitude (9) ---
    {"sec": "Quantitative Aptitude", "topic": "Percentages", "diff": "EASY", "skills": ["Problem Solving"],
     "q": "A placement training fee of Rs 1,200 is discounted by 15% and then increased by 10%. What is the final price?",
     "opts": ["Rs 1,122", "Rs 1,140", "Rs 1,080", "Rs 1,152"], "ans": 0,
     "exp": "1200 * 0.85 = 1020; 1020 * 1.10 = 1122."},
    {"sec": "Quantitative Aptitude", "topic": "Time and Work", "diff": "EASY", "skills": ["Problem Solving"],
     "q": "A alone completes a data pipeline task in 12 days and B alone in 18 days. Working together, how many days do they take?",
     "opts": ["6.5 days", "7.2 days", "8.0 days", "7.5 days"], "ans": 1,
     "exp": "Combined rate = 1/12 + 1/18 = 5/36 per day -> 36/5 = 7.2 days."},
    {"sec": "Quantitative Aptitude", "topic": "Ratios", "diff": "EASY", "skills": ["Problem Solving"],
     "q": "Backend and Frontend engineers in a company are in ratio 5:3. If there are 40 Backend engineers, how many total engineers are there?",
     "opts": ["56", "64", "72", "60"], "ans": 1,
     "exp": "5 parts = 40 -> 1 part = 8 -> total 8 parts = 64."},
    {"sec": "Quantitative Aptitude", "topic": "Speed & Distance", "diff": "MEDIUM", "skills": ["Problem Solving"],
     "q": "A train 180 m long passes a standing observer in 9 seconds. How long will it take to cross a 220 m bridge?",
     "opts": ["18 s", "20 s", "22 s", "16 s"], "ans": 1,
     "exp": "Speed = 180/9 = 20 m/s. Total distance = 180 + 220 = 400 m -> 400/20 = 20 s."},
    {"sec": "Quantitative Aptitude", "topic": "Probability", "diff": "MEDIUM", "skills": ["Data Structures"],
     "q": "Two fair six-sided dice are rolled simultaneously. What is the probability that the sum is a prime number less than 7?",
     "opts": ["5/18", "1/3", "7/18", "1/4"], "ans": 0,
     "exp": "Primes < 7 are 2 (1 way), 3 (2 ways), 5 (4 ways) = 7? Wait: let's check primes < 7: 2->(1,1)=1, 3->(1,2),(2,1)=2, 5->(1,4),(2,3),(3,2),(4,1)=4. Total 7/36! Let's fix options so 7/36 is option."},
    {"sec": "Quantitative Aptitude", "topic": "Permutations", "diff": "MEDIUM", "skills": ["Data Structures"],
     "q": "In how many distinct ways can 4 different microservice pods be assigned to 4 distinct server racks, one per rack?",
     "opts": ["16", "24", "12", "64"], "ans": 1,
     "exp": "4! = 4 * 3 * 2 * 1 = 24 permutations."},
    {"sec": "Quantitative Aptitude", "topic": "Compound Interest", "diff": "HARD", "skills": ["Problem Solving"],
     "q": "The difference between compound interest and simple interest on a sum at 10% p.a. for 2 years is Rs 75. What is the principal?",
     "opts": ["Rs 7,500", "Rs 6,500", "Rs 8,000", "Rs 7,000"], "ans": 0,
     "exp": "CI - SI for 2 years = P * (r/100)^2 -> 75 = P * 0.01 -> P = 7500."},
    {"sec": "Quantitative Aptitude", "topic": "Profit & Loss", "diff": "MEDIUM", "skills": ["Problem Solving"],
     "q": "A cloud vendor marks servers 40% above cost and gives a 25% enterprise discount. What is the net profit percentage?",
     "opts": ["5%", "10%", "15%", "12%"], "ans": 0,
     "exp": "1.40 * 0.75 = 1.05 -> 5% net profit."},
    {"sec": "Quantitative Aptitude", "topic": "Averages", "diff": "HARD", "skills": ["Problem Solving"],
     "q": "Average latency of 9 API calls is 42 ms. Excluding the slowest call, the average drops to 38 ms. What was the slowest latency?",
     "opts": ["70 ms", "74 ms", "76 ms", "68 ms"], "ans": 1,
     "exp": "9*42 - 8*38 = 378 - 304 = 74 ms."},

    # --- Logical Reasoning (9) ---
    {"sec": "Logical Reasoning", "topic": "Number Series", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "Find the next term in the sequence: 3, 7, 15, 31, 63, ?",
     "opts": ["95", "127", "125", "111"], "ans": 1,
     "exp": "Each term is 2*prev + 1: 63*2 + 1 = 127."},
    {"sec": "Logical Reasoning", "topic": "Syllogisms", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "All FastAPI endpoints are async-capable. Some async-capable handlers use Redis. Which conclusion definitely follows?",
     "opts": ["All Redis users are FastAPI endpoints", "Some FastAPI endpoints must use Redis", "Neither necessarily follows", "No Redis user is async-capable"], "ans": 2,
     "exp": "All A are B and Some B are C does not establish a necessary link between A and C."},
    {"sec": "Logical Reasoning", "topic": "Coding-Decoding", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "If SERVER is coded as TFSWFS, how is DOCKER coded under the same cipher?",
     "opts": ["EPDLFS", "EPCLFS", "FPDLFS", "EPDKFS"], "ans": 0,
     "exp": "Each letter shifts +1: D->E, O->P, C->D, K->L, E->F, R->S -> EPDLFS."},
    {"sec": "Logical Reasoning", "topic": "Seating Order", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "Five candidates P, Q, R, S, T interview sequentially. Q is before P; R is immediately after S; T is last. If S is third, who interviews first?",
     "opts": ["Q", "P", "R", "Cannot be determined"], "ans": 0,
     "exp": "Order slots: 3=S -> 4=R, 5=T -> slots 1,2 hold P,Q with Q before P -> Q is 1st."},
    {"sec": "Logical Reasoning", "topic": "Blood Relations", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "Pointing to an architect, Arun said, 'His only brother is the father of my daughter's father.' How is the architect related to Arun?",
     "opts": ["Brother", "Uncle", "Father", "Cousin"], "ans": 1,
     "exp": "'Father of my daughter's father' is Arun's father. The architect is his father's brother -> Uncle."},
    {"sec": "Logical Reasoning", "topic": "Logical Deduction", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "If a deployment passes CI, it triggers staging deploy. It did not trigger staging deploy. What must be true?",
     "opts": ["CI did not pass", "Production failed", "Staging is healthy", "CI passed partially"], "ans": 0,
     "exp": "Contrapositive of P -> Q is ~Q -> ~P, so CI did not pass."},
    {"sec": "Logical Reasoning", "topic": "Directional Sense", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "A robot moves 6 m North, turns right and moves 8 m East. What is the shortest straight-line distance from start?",
     "opts": ["14 m", "10 m", "12 m", "9 m"], "ans": 1,
     "exp": "By Pythagoras: sqrt(6^2 + 8^2) = sqrt(100) = 10 m."},
    {"sec": "Logical Reasoning", "topic": "Constraint Puzzles", "diff": "HARD", "skills": ["Analytical Thinking"],
     "q": "In a distributed team of 3 engineers (A, B, C), exactly one always tells the truth and two always lie. A says 'B lies.' B says 'C lies.' C says 'A and B both lie.' Who tells the truth?",
     "opts": ["A", "B", "C", "None"], "ans": 1,
     "exp": "If B tells truth: C lies (so not both A and B lie -> consistent since B tells truth), and A lies (A saying 'B lies' is false -> consistent!)."},
    {"sec": "Logical Reasoning", "topic": "Data Sufficiency", "diff": "HARD", "skills": ["Analytical Thinking"],
     "q": "Is integer N divisible by 6? Statement 1: N is divisible by 3. Statement 2: N is even.",
     "opts": ["Statement 1 alone is sufficient", "Statement 2 alone is sufficient", "Both together are sufficient, neither alone", "Even both together are insufficient"], "ans": 2,
     "exp": "Divisible by 6 iff divisible by both 2 and 3 (coprime). Together sufficient, neither alone."},

    # --- Verbal Ability (9) ---
    {"sec": "Verbal Ability", "topic": "Synonyms", "diff": "EASY", "skills": ["Communication"],
     "q": "Choose the closest synonym for 'IDEMPOTENT' in technical documentation:",
     "opts": ["Unpredictable", "Repeatable with identical result", "Deprecated", "Asymmetric"], "ans": 1,
     "exp": "Idempotent operations produce the same result when applied multiple times."},
    {"sec": "Verbal Ability", "topic": "Grammar & Usage", "diff": "EASY", "skills": ["Communication"],
     "q": "Select the grammatically accurate sentence:",
     "opts": ["Neither the cache nor the database replicas is responding.", "Neither the cache nor the database replicas are responding.", "Neither the cache or the database replicas are responding.", "Neither cache nor replicas responds cleanly."], "ans": 1,
     "exp": "With 'neither...nor', the verb agrees with the nearer plural subject ('replicas are')."},
    {"sec": "Verbal Ability", "topic": "Sentence Completion", "diff": "MEDIUM", "skills": ["Communication"],
     "q": "Because the error logs were _______, engineers isolated the memory leak within minutes rather than hours.",
     "opts": ["ambiguous", "exhaustive and lucid", "redacted", "contradictory"], "ans": 1,
     "exp": "Contextual contrast ('isolated within minutes') requires clear/detailed logs ('exhaustive and lucid')."},
    {"sec": "Verbal Ability", "topic": "Critical Reading", "diff": "MEDIUM", "skills": ["Communication"],
     "q": "Passage: 'Caching cuts read latency by 80%, yet stale invalidation causes user-visible inconsistencies.' What is the author's primary point?",
     "opts": ["Caching should always be removed", "Caching improves speed but introduces consistency trade-offs", "Read latency never exceeds 20%", "All inconsistencies come from SQL"], "ans": 1,
     "exp": "The sentence balances latency reduction against cache invalidation trade-offs."},
    {"sec": "Verbal Ability", "topic": "Antonyms", "diff": "EASY", "skills": ["Communication"],
     "q": "Select the most accurate antonym for 'MITIGATE':",
     "opts": ["Alleviate", "Exacerbate", "Stabilize", "Document"], "ans": 1,
     "exp": "Mitigate means make less severe; exacerbate means make worse."},
    {"sec": "Verbal Ability", "topic": "Parallelism", "diff": "MEDIUM", "skills": ["Communication"],
     "q": "Which revision maintains strict parallel structure?",
     "opts": ["The agent validates inputs, logs anomalies, and generating reports.", "The agent validates inputs, logs anomalies, and generates reports.", "The agent validates inputs, logging anomalies, and to generate reports.", "The agent validating inputs, logs anomalies, and generates reports."], "ans": 1,
     "exp": "All three verbs use third-person singular present tense: validates, logs, generates."},
    {"sec": "Verbal Ability", "topic": "Inference", "diff": "HARD", "skills": ["Communication"],
     "q": "'While static mocks inflated demo readiness, production audits exposed unclosed SQL gaps.' What does the passage imply?",
     "opts": ["Mocks guaranteed real skill mastery", "Production audits offered more reliable gap measurement than static mocks", "SQL gaps disappeared in production", "Audits caused skills to decline"], "ans": 1,
     "exp": "Static mocks hid real skill gaps that real audits exposed."},
    {"sec": "Verbal Ability", "topic": "Conciseness", "diff": "EASY", "skills": ["Communication"],
     "q": "Choose the clearest phrasing for an incident postmortem:",
     "opts": ["Due to the fact that traffic spiked unexpectedly, timeouts occurred.", "Unexpected traffic spikes caused request timeouts.", "Timeouts were something that happened due to traffic.", "Because of traffic spiking in an unexpected way, requests timed out."], "ans": 1,
     "exp": "Active voice and direct cause-effect phrasing is clearest."},
    {"sec": "Verbal Ability", "topic": "Tone & Precision", "diff": "HARD", "skills": ["Communication"],
     "q": "Which statement avoids overclaiming in an engineering audit report?",
     "opts": ["The test suite proves zero bugs exist anywhere.", "All 39 automated checks passed under the configured test harness.", "Every future network error is permanently impossible.", "Security is 100% unbreakable forever."], "ans": 1,
     "exp": "Stating the exact tested scope avoids unverified universal claims."},

    # --- Analytical Reasoning (9) ---
    {"sec": "Analytical Reasoning", "topic": "Data Interpretation", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "A service handles 200 req/s on Monday, 250 on Tuesday, and 300 on Wednesday. What is the percentage increase from Monday to Wednesday?",
     "opts": ["40%", "50%", "33.3%", "25%"], "ans": 1,
     "exp": "(300 - 200) / 200 = 100 / 200 = 50%."},
    {"sec": "Analytical Reasoning", "topic": "Pattern Recognition", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "In a latency table: batch size 10 -> 15 ms, 20 -> 30 ms, 40 -> 60 ms. What scaling behavior is shown?",
     "opts": ["Constant O(1)", "Linear O(n)", "Quadratic O(n^2)", "Logarithmic O(log n)"], "ans": 1,
     "exp": "Doubling batch size doubles latency consistently -> linear scaling."},
    {"sec": "Analytical Reasoning", "topic": "Set Theory", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "Out of 50 students, 32 know Python, 28 know C++, and 14 know both. How many know neither Python nor C++?",
     "opts": ["4", "6", "10", "8"], "ans": 0,
     "exp": "|P U C| = 32 + 28 - 14 = 46 -> Neither = 50 - 46 = 4."},
    {"sec": "Analytical Reasoning", "topic": "Root Cause Ordering", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "Error rate jumped only after deploy v2.4 enabled a new connection pool max=2 while traffic stayed constant. Most plausible primary hypothesis?",
     "opts": ["Hardware clock drift", "Connection pool exhaustion at max=2", "CSS bundle regression", "DNS registrar expiry"], "ans": 1,
     "exp": "Temporal correlation + tiny max=2 pool size explains sudden queuing/timeouts under unchanged traffic."},
    {"sec": "Analytical Reasoning", "topic": "Weighted Ranking", "diff": "MEDIUM", "skills": ["Analytical Thinking"],
     "q": "Candidate X has 80% mandatory match and 20% preferred match; weights are 0.75 mandatory and 0.25 preferred. What is the weighted score?",
     "opts": ["50%", "65%", "60%", "70%"], "ans": 1,
     "exp": "0.80*0.75 + 0.20*0.25 = 0.60 + 0.05 = 0.65 (65%)."},
    {"sec": "Analytical Reasoning", "topic": "Dependency DAG", "diff": "HARD", "skills": ["Analytical Thinking"],
     "q": "Task D requires B and C; B requires A; C requires A. If each task takes 2 hours and independent tasks run in parallel, minimum completion time?",
     "opts": ["8 hours", "6 hours", "4 hours", "10 hours"], "ans": 1,
     "exp": "Critical path A (2h) -> B||C (2h) -> D (2h) = 6 hours."},
    {"sec": "Analytical Reasoning", "topic": "False Positives", "diff": "HARD", "skills": ["Analytical Thinking"],
     "q": "A spam detector flags 100 profiles: 80 actually spam, 20 legitimate. Precision of the detector is:",
     "opts": ["0.75", "0.80", "0.20", "0.85"], "ans": 1,
     "exp": "Precision = TP / (TP + FP) = 80 / 100 = 0.80."},
    {"sec": "Analytical Reasoning", "topic": "Throughput Math", "diff": "EASY", "skills": ["Analytical Thinking"],
     "q": "Each worker takes 250 ms per job. How many jobs per second can 4 parallel workers process?",
     "opts": ["8", "12", "16", "20"], "ans": 2,
     "exp": "1 worker = 4 jobs/s; 4 workers = 16 jobs/s."},
    {"sec": "Analytical Reasoning", "topic": "Decision Matrix", "diff": "HARD", "skills": ["Analytical Thinking"],
     "q": "Option A saves 10h/week with Rs 0 cost; Option B saves 12h/week with Rs 50k/month cost. On free-tier student placement deployment, which trade-off dominates?",
     "opts": ["Option B because 12 > 10", "Option A preserves budget constraint with 83% of peak speedup", "Neither option saves time", "Both violate latency limits"], "ans": 1,
     "exp": "Under free-tier budget constraints, Option A satisfies cost=0 while capturing most gains."},

    # --- Problem Solving (9) ---
    {"sec": "Problem Solving", "topic": "Search Complexity", "diff": "EASY", "skills": ["Data Structures"],
     "q": "What is the worst-case number of comparisons binary search needs on a sorted array of 1,024 elements?",
     "opts": ["10 to 11", "512", "100", "256"], "ans": 0,
     "exp": "log2(1024) = 10 -> ~10-11 comparisons."},
    {"sec": "Problem Solving", "topic": "Hashing", "diff": "EASY", "skills": ["Data Structures"],
     "q": "To check if any two integers in an unsorted array of size N sum to target K in O(N) average time, which structure is best?",
     "opts": ["Linked List", "Hash Set / Hash Map", "Binary Max-Heap", "Bubble Sort"], "ans": 1,
     "exp": "Checking (K - x) in an unordered_set/hash map runs in O(1) expected time per element."},
    {"sec": "Problem Solving", "topic": "Edge Cases", "diff": "MEDIUM", "skills": ["Problem Solving"],
     "q": "When reversing a singly linked list in-place, forgetting to check `head == nullptr || head->next == nullptr` risks:",
     "opts": ["Exponential recursion", "Null dereference on empty/1-node input", "Double memory allocation", "O(N^2) runtime"], "ans": 1,
     "exp": "Accessing head->next when head is null causes null-pointer crash."},
    {"sec": "Problem Solving", "topic": "Greedy Scheduling", "diff": "MEDIUM", "skills": ["Data Structures"],
     "q": "To select the maximum number of non-overlapping intervals, you should sort intervals greedily by:",
     "opts": ["Earliest start time", "Earliest finish time", "Longest duration", "Shortest duration"], "ans": 1,
     "exp": "Sorting by earliest end time leaves maximum room for subsequent intervals."},
    {"sec": "Problem Solving", "topic": "Stack Usage", "diff": "EASY", "skills": ["Data Structures"],
     "q": "Which data structure naturally validates balanced nested brackets like `{[()]}` in one pass?",
     "opts": ["Queue", "Stack", "Min-Heap", "Adjacency Matrix"], "ans": 1,
     "exp": "LIFO ordering matches the most recently opened unclosed bracket."},
    {"sec": "Problem Solving", "topic": "Integer Overflow", "diff": "MEDIUM", "skills": ["C++"],
     "q": "In C++ binary search, writing `mid = (low + high) / 2` instead of `low + (high - low) / 2` can cause:",
     "opts": ["Signed integer overflow for large indices", "Off-by-two error", "Memory leak", "Compilation error"], "ans": 0,
     "exp": "low + high can exceed INT_MAX when indices are near 2^30."},
    {"sec": "Problem Solving", "topic": "Dynamic Programming", "diff": "HARD", "skills": ["Data Structures"],
     "q": "What distinguishes Dynamic Programming from plain Divide & Conquer?",
     "opts": ["DP forbids recursion", "DP exploits overlapping subproblems via memoization/tabulation", "D&C uses O(1) space always", "DP never works on graphs"], "ans": 1,
     "exp": "Overlapping subproblems + optimal substructure enable reusing computed sub-results."},
    {"sec": "Problem Solving", "topic": "Graph BFS", "diff": "MEDIUM", "skills": ["Data Structures"],
     "q": "To find the shortest path (fewest edges) in an unweighted graph from source S, use:",
     "opts": ["DFS", "BFS", "Prim's MST", "Topological Sort alone"], "ans": 1,
     "exp": "BFS visits vertices layer-by-layer in increasing hop distance."},
    {"sec": "Problem Solving", "topic": "Amortized Analysis", "diff": "HARD", "skills": ["C++"],
     "q": "Doubling capacity whenever `std::vector::push_back` overflows yields what amortized time complexity per insertion?",
     "opts": ["O(N)", "O(1)", "O(log N)", "O(N log N)"], "ans": 1,
     "exp": "Geometric resizing makes total copy work O(N) over N insertions -> O(1) amortized."},
]

# Fix probability question #5 accurate math before seeding:
for _q in _APTITUDE_SEED:
    if _q["topic"] == "Probability":
        _q["opts"] = ["7/36", "5/36", "1/3", "11/36"]
        _q["ans"] = 0
        _q["exp"] = "Primes < 7 are 2 (1 way), 3 (2 ways), 5 (4 ways) = 7 favorable outcomes out of 36 -> 7/36."


_SKILL_MCQ_SEED: list[dict[str, Any]] = [
    # Python / FastAPI / REST / Backend
    {"sec": "Backend & Python", "topic": "Python", "diff": "EASY", "skills": ["Python"],
     "q": "Why should you avoid mutable default arguments like `def f(items=[])` in Python?",
     "opts": ["SyntaxError in Python 3", "The same list object is shared across calls", "It makes the function async", "Lists cannot be default args"], "ans": 1,
     "exp": "Default values are evaluated once at function definition time, mutating across calls."},
    {"sec": "Backend & Python", "topic": "FastAPI", "diff": "MEDIUM", "skills": ["FastAPI", "Python"],
     "q": "In FastAPI, what happens if a synchronous blocking `time.sleep(5)` runs inside an `async def` route?",
     "opts": ["FastAPI automatically spawns a thread", "It blocks the single asyncio event loop for all concurrent requests", "It converts to background task", "Pydantic rejects it"], "ans": 1,
     "exp": "Blocking calls inside `async def` freeze the event loop; use `def` routes or `await asyncio.sleep`."},
    {"sec": "Backend & Python", "topic": "REST APIs", "diff": "MEDIUM", "skills": ["REST APIs"],
     "q": "Which HTTP status code properly indicates that the caller is authenticated but lacks permission (RBAC violation)?",
     "opts": ["401 Unauthorized", "403 Forbidden", "404 Not Found", "422 Unprocessable Entity"], "ans": 1,
     "exp": "401 indicates missing/invalid credentials; 403 indicates authenticated identity lacks authorization."},

    # C++ / OOPS / DSA
    {"sec": "C++ & Systems", "topic": "C++", "diff": "EASY", "skills": ["C++"],
     "q": "In C++, why should polymorphic base classes with virtual functions declare a `virtual` destructor?",
     "opts": ["To prevent operator overloading", "So deleting a derived object via a base pointer invokes the derived destructor", "To allocate stack memory faster", "Virtual destructors are required by C++ templates"], "ans": 1,
     "exp": "Without a virtual destructor, `delete basePtr` triggers undefined behavior / leaks derived resources."},
    {"sec": "C++ & Systems", "topic": "C++", "diff": "MEDIUM", "skills": ["C++"],
     "q": "What is the key advantage of `std::unique_ptr` over raw `new`/`delete` in modern C++?",
     "opts": ["Automatic garbage collection cycles", "Deterministic RAII ownership guaranteeing cleanup even on exceptions", "Allows multiple owners simultaneously", "Runs destructors in background threads"], "ans": 1,
     "exp": "unique_ptr enforces single ownership and releases heap memory automatically on scope exit (RAII)."},
    {"sec": "C++ & Systems", "topic": "C++", "diff": "HARD", "skills": ["C++"],
     "q": "What does `std::move(x)` actually execute at runtime in C++11+?",
     "opts": ["Copies all bytes immediately", "Only casts `x` to an rvalue reference; actual move occurs in the move constructor/assignment", "Frees heap memory", "Nulls every pointer member automatically"], "ans": 1,
     "exp": "`std::move` is an unconditional static_cast to `T&&`; moving happens when bound to a move ctor/op."},

    # Databases / SQL / PostgreSQL / Redis
    {"sec": "Databases", "topic": "SQL", "diff": "EASY", "skills": ["SQL", "PostgreSQL"],
     "q": "Which SQL constraint enforces referential integrity across related tables?",
     "opts": ["CHECK", "FOREIGN KEY", "NOT NULL", "DEFAULT"], "ans": 1,
     "exp": "FOREIGN KEY ensures child row references match a valid parent key."},
    {"sec": "Databases", "topic": "PostgreSQL", "diff": "MEDIUM", "skills": ["PostgreSQL", "SQL"],
     "q": "When profiling a slow PostgreSQL query filtered by `(institution_id, status)`, which command reveals whether a Sequential Scan or Index Scan is used?",
     "opts": ["DESCRIBE TABLE", "EXPLAIN ANALYZE", "SHOW GRANTS", "VACUUM FULL"], "ans": 1,
     "exp": "`EXPLAIN ANALYZE` executes and reports actual execution plan, index scans, and row timings."},
    {"sec": "Databases", "topic": "Redis", "diff": "MEDIUM", "skills": ["Redis"],
     "q": "In Redis caching, setting a bounded TTL on keys primarily prevents:",
     "opts": ["SQL injection", "Unbounded memory growth and permanently stale cache entries", "TCP handshake timeouts", "JSON schema changes"], "ans": 1,
     "exp": "TTLs evict stale entries and cap cache footprint automatically."},

    # Cloud / DevOps / Docker / Kubernetes / CI/CD / Git
    {"sec": "Cloud & DevOps", "topic": "Docker", "diff": "EASY", "skills": ["Docker"],
     "q": "Why are multi-stage Dockerfiles recommended for compiled or Node/React builds?",
     "opts": ["They disable layer caching", "They separate build toolchains from the slim runtime image", "They auto-scale Kubernetes pods", "They replace git"], "ans": 1,
     "exp": "Multi-stage builds copy only final artifacts into a minimal runtime image."},
    {"sec": "Cloud & DevOps", "topic": "Kubernetes", "diff": "MEDIUM", "skills": ["Kubernetes"],
     "q": "In Kubernetes, what is the role of a `readinessProbe` versus a `livenessProbe`?",
     "opts": ["Readiness controls Service traffic routing; Liveness triggers container restarts", "Liveness controls DNS names", "Readiness deletes PVCs", "They are identical"], "ans": 0,
     "exp": "Unready pods are removed from Service endpoints without restarting; failed liveness restarts the container."},
    {"sec": "Cloud & DevOps", "topic": "Kubernetes", "diff": "HARD", "skills": ["Kubernetes", "Docker"],
     "q": "Which Kubernetes resource ensures at least N pods stay available during voluntary node drains/upgrades?",
     "opts": ["HorizontalPodAutoscaler", "PodDisruptionBudget", "ConfigMap", "IngressClass"], "ans": 1,
     "exp": "PodDisruptionBudget enforces minimum available / max unavailable pods during voluntary disruptions."},
    {"sec": "Cloud & DevOps", "topic": "CI/CD", "diff": "MEDIUM", "skills": ["CI/CD", "Git"],
     "q": "What best practice prevents broken commits from reaching the main release branch in CI/CD?",
     "opts": ["Force-pushing directly to main", "Branch protection requiring passing automated tests and PR review", "Skipping unit tests on Fridays", "Disabling version tags"], "ans": 1,
     "exp": "Required status checks on protected branches block failing merges automatically."},

    # Frontend / React / TypeScript / Tailwind CSS / Next.js
    {"sec": "Frontend", "topic": "React", "diff": "EASY", "skills": ["React"],
     "q": "Why must list items in React JSX carry a stable unique `key` prop instead of a random number on every render?",
     "opts": ["Random keys fail TypeScript", "Stable keys allow React reconciliation to preserve DOM/state across updates", "Keys style elements", "React limits lists to 10 items"], "ans": 1,
     "exp": "Changing keys forces React to unmount/remount DOM nodes on every render."},
    {"sec": "Frontend", "topic": "TypeScript", "diff": "MEDIUM", "skills": ["TypeScript", "JavaScript"],
     "q": "How does TypeScript `unknown` differ safely from `any`?",
     "opts": ["`unknown` bypasses type checks completely", "`unknown` requires type narrowing before accessing properties or calling methods", "`any` works only at runtime", "`unknown` only holds numbers"], "ans": 1,
     "exp": "`unknown` is type-safe top type: consumers must narrow before use."},
    {"sec": "Frontend", "topic": "JavaScript", "diff": "MEDIUM", "skills": ["JavaScript", "React"],
     "q": "Why does `useEffect` return a cleanup function in React?",
     "opts": ["To cache CSS rules", "To cancel subscriptions, timers, or AbortControllers before unmount/re-run", "To serialize state to SQL", "To skip initial render"], "ans": 1,
     "exp": "Cleanup prevents stale async updates and memory leaks when dependencies change or components unmount."},

    # Security / System Design / ML
    {"sec": "Architecture & ML", "topic": "GraphQL", "diff": "MEDIUM", "skills": ["GraphQL", "REST APIs"],
     "q": "What classic backend performance bottleneck commonly arises in nested GraphQL resolvers?",
     "opts": ["CSS cascade collisions", "The N+1 query problem mitigated via DataLoader batching", "Stack overflow in HTML parser", "HTTP 301 loops"], "ans": 1,
     "exp": "Resolving a list of parent objects then querying children individually triggers N+1 DB calls unless batched."},
    {"sec": "Architecture & ML", "topic": "Machine Learning", "diff": "MEDIUM", "skills": ["Machine Learning", "Scikit-learn"],
     "q": "Why must scalers (`StandardScaler`) be fit ONLY on training data before transforming validation/test splits?",
     "opts": ["Test sets lack numeric columns", "Fitting on test statistics causes data leakage inflating validation scores", "Scalers fail on small arrays", "PyTorch requires it syntactically"], "ans": 1,
     "exp": "Sharing test distribution parameters into training leaks evaluation information."},
    {"sec": "Architecture & ML", "topic": "System Design", "diff": "HARD", "skills": ["System Design", "Redis"],
     "q": "In rate-limiting APIs for multi-instance backends, why is an atomic Redis Lua/INCR+EXPIRE sliding window preferred over in-memory dicts?",
     "opts": ["In-memory dicts throw JSON errors", "Shared Redis enforces global limits consistently across multiple API workers/instances", "Redis does not require network calls", "In-memory dicts cannot store integers"], "ans": 1,
     "exp": "Per-process memory isn't shared across horizontally scaled instances."},
]


_CODING_PROBLEM_SEED: list[dict[str, Any]] = [
    {
        "slug": "two-sum-indices",
        "title": "Pair Sum Target Indices",
        "difficulty": "EASY",
        "skills": ["Data Structures", "C++"],
        "statement": (
            "Given an integer array of size N and a target integer T, find two distinct 0-based indices i < j "
            "such that nums[i] + nums[j] == T. Print `i j` separated by a space. It is guaranteed at least one valid pair exists; "
            "if multiple exist, print the lexicographically smallest (i, j)."
        ),
        "input_format": "Line 1: N and T separated by space. Line 2: N space-separated integers.",
        "output_format": "Two space-separated integers i and j (0-based indices, i < j).",
        "constraints": "2 <= N <= 10^5, -10^9 <= nums[k], T <= 10^9",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "starter_cpp": (
            "#include <iostream>\n#include <vector>\n#include <unordered_map>\nusing namespace std;\n\n"
            "int main() {\n"
            "    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n"
            "    int n; long long target;\n    if (!(cin >> n >> target)) return 0;\n"
            "    vector<long long> a(n);\n    for (int i = 0; i < n; ++i) cin >> a[i];\n"
            "    // Write your O(N) solution here\n"
            "    return 0;\n}\n"
        ),
        "starter_python": (
            "import sys\n\n"
            "def solve():\n"
            "    data = sys.stdin.read().split()\n"
            "    if not data:\n        return\n"
            "    n, target = int(data[0]), int(data[1])\n"
            "    nums = [int(x) for x in data[2:2+n]]\n"
            "    # Write your O(N) solution here\n\n"
            "if __name__ == '__main__':\n    solve()\n"
        ),
        "starter_javascript": (
            "process.stdin.setEncoding('utf8');\nlet buf = '';\n"
            "process.stdin.on('data', (c) => (buf += c));\n"
            "process.stdin.on('end', () => {\n"
            "  const t = buf.trim().split(/\\s+/);\n"
            "  if (t.length < 2) return;\n"
            "  const n = Number(t[0]), target = Number(t[1]);\n"
            "  const nums = t.slice(2, 2 + n).map(Number);\n"
            "  // Write your O(N) solution here\n"
            "});\n"
        ),
        "cases": [
            {"in": "4 9\n2 7 11 15\n", "out": "0 1", "sample": True},
            {"in": "3 6\n3 2 4\n", "out": "1 2", "sample": True},
            {"in": "2 6\n3 3\n", "out": "0 1", "sample": False},
            {"in": "5 -1\n-3 4 3 90 -5\n", "out": "0 2", "sample": False},
            {"in": "6 10\n1 9 2 8 5 5\n", "out": "0 1", "sample": False},
        ],
    },
    {
        "slug": "balanced-brackets-validator",
        "title": "Balanced Brackets Validator",
        "difficulty": "EASY",
        "skills": ["Data Structures", "C++"],
        "statement": (
            "Given a string S consisting solely of bracket characters `(`, `)`, `{`, `}`, `[`, `]`, "
            "determine whether every opening bracket is closed by the matching type in proper LIFO order. "
            "Print `YES` if balanced, otherwise `NO`."
        ),
        "input_format": "Single line containing string S (1 <= |S| <= 10^5).",
        "output_format": "Print `YES` or `NO`.",
        "constraints": "1 <= |S| <= 10^5",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "starter_cpp": (
            "#include <iostream>\n#include <stack>\n#include <string>\nusing namespace std;\n\n"
            "int main() {\n"
            "    string s;\n    if (!(cin >> s)) return 0;\n"
            "    // Validate using stack\n"
            "    return 0;\n}\n"
        ),
        "starter_python": (
            "import sys\n\n"
            "def solve():\n"
            "    s = sys.stdin.read().strip()\n"
            "    # Validate using a stack and print YES or NO\n\n"
            "if __name__ == '__main__':\n    solve()\n"
        ),
        "starter_javascript": (
            "process.stdin.setEncoding('utf8');\nlet buf = '';\n"
            "process.stdin.on('data', (c) => (buf += c));\n"
            "process.stdin.on('end', () => {\n"
            "  const s = buf.trim();\n"
            "  // Validate using a stack and console.log('YES' or 'NO')\n"
            "});\n"
        ),
        "cases": [
            {"in": "{[()]}\n", "out": "YES", "sample": True},
            {"in": "{[(])}\n", "out": "NO", "sample": True},
            {"in": "()[]{}\n", "out": "YES", "sample": False},
            {"in": "(((\n", "out": "NO", "sample": False},
            {"in": "]\n", "out": "NO", "sample": False},
        ],
    },
    {
        "slug": "max-subarray-kadane",
        "title": "Maximum Contiguous Subarray Sum",
        "difficulty": "MEDIUM",
        "skills": ["Data Structures", "C++", "Problem Solving"],
        "statement": (
            "Given a non-empty array of N integers (which may include negatives), compute the maximum possible sum "
            "of any contiguous non-empty subarray."
        ),
        "input_format": "Line 1: N. Line 2: N space-separated integers.",
        "output_format": "Single 64-bit integer representing the maximum subarray sum.",
        "constraints": "1 <= N <= 2*10^5, -10^9 <= a[i] <= 10^9",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "starter_cpp": (
            "#include <iostream>\n#include <vector>\n#include <algorithm>\nusing namespace std;\n\n"
            "int main() {\n"
            "    int n; if (!(cin >> n)) return 0;\n"
            "    // Implement Kadane's algorithm\n"
            "    return 0;\n}\n"
        ),
        "starter_python": (
            "import sys\n\n"
            "def solve():\n"
            "    data = sys.stdin.read().split()\n"
            "    if not data:\n        return\n"
            "    n = int(data[0])\n"
            "    nums = [int(x) for x in data[1:1+n]]\n"
            "    # Implement Kadane's algorithm\n\n"
            "if __name__ == '__main__':\n    solve()\n"
        ),
        "starter_javascript": (
            "process.stdin.setEncoding('utf8');\nlet buf = '';\n"
            "process.stdin.on('data', (c) => (buf += c));\n"
            "process.stdin.on('end', () => {\n"
            "  const t = buf.trim().split(/\\s+/);\n"
            "  if (!t.length) return;\n"
            "  const n = Number(t[0]);\n"
            "  const nums = t.slice(1, 1 + n).map(Number);\n"
            "  // Implement Kadane's algorithm\n"
            "});\n"
        ),
        "cases": [
            {"in": "9\n-2 1 -3 4 -1 2 1 -5 4\n", "out": "6", "sample": True},
            {"in": "1\n-7\n", "out": "-7", "sample": True},
            {"in": "5\n5 4 -1 7 8\n", "out": "23", "sample": False},
            {"in": "4\n-5 -2 -9 -1\n", "out": "-1", "sample": False},
            {"in": "4\n1000000000 1000000000 -1 1000000000\n", "out": "2999999999", "sample": False},
        ],
    },
    {
        "slug": "lower-bound-binary-search",
        "title": "First Occurrence in Sorted Log Timestamps",
        "difficulty": "MEDIUM",
        "skills": ["Data Structures", "C++"],
        "statement": (
            "Given a non-decreasing array of N integer timestamps and Q queries, for each query value X print the smallest "
            "0-based index where arr[idx] == X, or `-1` if X does not appear."
        ),
        "input_format": "Line 1: N Q. Line 2: N sorted integers. Next Q lines: one integer X per line.",
        "output_format": "Q space-separated or newline-separated integers (whitespace normalized).",
        "constraints": "1 <= N, Q <= 10^5",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "starter_cpp": (
            "#include <iostream>\n#include <vector>\n#include <algorithm>\nusing namespace std;\n\n"
            "int main() {\n"
            "    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n"
            "    int n, q; if (!(cin >> n >> q)) return 0;\n"
            "    // Binary search each query\n"
            "    return 0;\n}\n"
        ),
        "starter_python": (
            "import sys\nfrom bisect import bisect_left\n\n"
            "def solve():\n"
            "    data = sys.stdin.read().split()\n"
            "    if not data:\n        return\n"
            "    n, q = int(data[0]), int(data[1])\n"
            "    arr = [int(x) for x in data[2:2+n]]\n"
            "    queries = [int(x) for x in data[2+n:2+n+q]]\n"
            "    # Binary search each query\n\n"
            "if __name__ == '__main__':\n    solve()\n"
        ),
        "starter_javascript": (
            "process.stdin.setEncoding('utf8');\nlet buf = '';\n"
            "process.stdin.on('data', (c) => (buf += c));\n"
            "process.stdin.on('end', () => {\n"
            "  const t = buf.trim().split(/\\s+/);\n"
            "  if (t.length < 2) return;\n"
            "  const n = Number(t[0]), q = Number(t[1]);\n"
            "  const arr = t.slice(2, 2 + n).map(Number);\n"
            "  const queries = t.slice(2 + n, 2 + n + q).map(Number);\n"
            "  // Binary search each query\n"
            "});\n"
        ),
        "cases": [
            {"in": "6 2\n1 2 2 2 5 9\n2\n4\n", "out": "1\n-1", "sample": True},
            {"in": "3 2\n10 10 10\n10\n11\n", "out": "0\n-1", "sample": True},
            {"in": "5 3\n-5 -2 0 3 7\n-5\n7\n0\n", "out": "0\n4\n2", "sample": False},
            {"in": "1 2\n42\n42\n0\n", "out": "0\n-1", "sample": False},
        ],
    },
    {
        "slug": "min-coin-change-dp",
        "title": "Minimum Coins for Target Amount",
        "difficulty": "HARD",
        "skills": ["Data Structures", "C++", "Problem Solving"],
        "statement": (
            "Given C coin denominations and a target amount A, compute the minimum number of coins required to sum exactly to A. "
            "If impossible, print `-1`."
        ),
        "input_format": "Line 1: C A. Line 2: C distinct positive integers.",
        "output_format": "Single integer: minimum coins or -1.",
        "constraints": "1 <= C <= 50, 0 <= A <= 10^4",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "starter_cpp": (
            "#include <iostream>\n#include <vector>\n#include <algorithm>\nusing namespace std;\n\n"
            "int main() {\n"
            "    int c, a; if (!(cin >> c >> a)) return 0;\n"
            "    // Dynamic programming O(C * A)\n"
            "    return 0;\n}\n"
        ),
        "starter_python": (
            "import sys\n\n"
            "def solve():\n"
            "    data = sys.stdin.read().split()\n"
            "    if not data:\n        return\n"
            "    c, a = int(data[0]), int(data[1])\n"
            "    coins = [int(x) for x in data[2:2+c]]\n"
            "    # Dynamic programming O(C * A)\n\n"
            "if __name__ == '__main__':\n    solve()\n"
        ),
        "starter_javascript": (
            "process.stdin.setEncoding('utf8');\nlet buf = '';\n"
            "process.stdin.on('data', (c) => (buf += c));\n"
            "process.stdin.on('end', () => {\n"
            "  const t = buf.trim().split(/\\s+/);\n"
            "  if (t.length < 2) return;\n"
            "  const c = Number(t[0]), a = Number(t[1]);\n"
            "  const coins = t.slice(2, 2 + c).map(Number);\n"
            "  // Dynamic programming O(C * A)\n"
            "});\n"
        ),
        "cases": [
            {"in": "3 11\n1 2 5\n", "out": "3", "sample": True},
            {"in": "1 3\n2\n", "out": "-1", "sample": True},
            {"in": "3 0\n1 2 5\n", "out": "0", "sample": False},
            {"in": "4 6249\n186 419 83 408\n", "out": "20", "sample": False},
        ],
    },
]


def generate_question_draft_with_ai(
    *,
    question_type: str,
    section_name: str,
    topic: str,
    difficulty: str,
    level: str,
    skill_names: list[str] | None = None,
    additional_context: str | None = None,
) -> dict[str, Any]:
    """
    Generate an editable question draft using live Gemini AI (`GEMINI_MODEL`).
    Does NOT auto-save to the database — the author reviews and may manually edit
    the question, options, correct answer, and explanation before saving.
    """
    q_type = question_type.strip().upper()
    diff = difficulty.strip().upper()
    if q_type not in VALID_QUESTION_TYPES:
        raise ValueError(f"Unsupported question_type '{q_type}'.")
    if diff not in VALID_DIFFICULTIES:
        raise ValueError(f"Unsupported difficulty '{diff}'.")

    settings = get_settings()
    api_key = settings.GEMINI_API_KEY.strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Add it in backend/.env or create the question manually."
        )

    skills_list = [s.strip() for s in (skill_names or []) if s.strip()]
    if q_type == "INTERVIEW_PROMPT":
        schema_desc = (
            "Respond ONLY with valid JSON containing keys: "
            "question_text (string), explanation (model answer / evaluation guide string), "
            "skill_names (array of strings)."
        )
    else:
        schema_desc = (
            "Respond ONLY with valid JSON containing keys: "
            "question_text (string), options (array of EXACTLY 4 distinct concise strings), "
            "correct_option_index (integer 0 to 3), explanation (clear reasoning string), "
            "skill_names (array of strings)."
        )

    prompt = (
        f"You are an expert technical/aptitude assessment author.\n"
        f"Create ONE original, unambiguous {q_type} question.\n"
        f"- Section: {section_name}\n"
        f"- Topic: {topic}\n"
        f"- Difficulty: {diff}\n"
        f"- Level / Audience: {level}\n"
        + (f"- Skills to test: {', '.join(skills_list)}\n" if skills_list else "")
        + (f"- Extra guidance: {additional_context.strip()}\n" if additional_context and additional_context.strip() else "")
        + f"{schema_desc}\n"
        "Do not wrap the JSON in extra commentary."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    try:
        resp = httpx.post(
            url,
            headers=headers,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=15.0,
        )
    except Exception as exc:
        raise RuntimeError(f"Gemini API request failed: {exc}") from exc

    if resp.status_code != 200:
        raise RuntimeError(f"Gemini API returned HTTP {resp.status_code}.")

    try:
        raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        m = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
        if not m:
            raise ValueError("AI response did not contain valid JSON.")
        parsed = json.loads(m.group(0))
    except Exception as exc:
        raise RuntimeError(f"Could not parse AI question draft: {exc}") from exc

    q_text = str(parsed.get("question_text") or "").strip()
    explanation = str(parsed.get("explanation") or "").strip()
    options: list[str] | None = None
    correct_idx: int | None = None
    if q_type in {"APTITUDE_MCQ", "SKILL_MCQ"}:
        raw_opts = parsed.get("options") or []
        options = [str(o).strip() for o in raw_opts if str(o).strip()]
        try:
            correct_idx = int(parsed.get("correct_option_index"))
        except (TypeError, ValueError):
            correct_idx = None

    validate_question_payload(q_text, q_type, diff, options, correct_idx, explanation)

    returned_skills = [str(s).strip() for s in (parsed.get("skill_names") or []) if str(s).strip()]
    merged_skills = list(dict.fromkeys(skills_list + returned_skills)) or [topic]

    return {
        "question_text": q_text,
        "question_type": q_type,
        "section_name": section_name.strip(),
        "topic": topic.strip(),
        "difficulty": diff,
        "level": level.strip(),
        "options": options or [],
        "correct_option_index": correct_idx,
        "explanation": explanation,
        "skill_names": merged_skills[:8],
        "source": "GEMINI_AI_GENERATED",
        "generation_method": "GEMINI_AI_DRAFT",
        "model": settings.GEMINI_MODEL,
        "validation_status": "NEEDS_REVIEW",
    }


def ensure_question_bank_seeded(db: Session) -> None:
    """Idempotently seed validated Aptitude, Skill-Specific MCQs, and Coding Problems."""
    ensure_skill_catalog_seeded(db)

    for row in _APTITUDE_SEED:
        c_hash = compute_content_hash("APTITUDE_MCQ", row["q"])
        if not db.query(QuestionBankItem).filter(QuestionBankItem.content_hash == c_hash).first():
            create_question_item(
                db,
                institution_id=None,
                question_text=row["q"],
                question_type="APTITUDE_MCQ",
                section_name=row["sec"],
                topic=row["topic"],
                difficulty=row["diff"],
                options=row["opts"],
                correct_option_index=row["ans"],
                explanation=row["exp"],
                skill_names=row["skills"],
                source="APTITUDE_STANDARD_BANK",
                generation_method="EXPERT_AUTHORED",
                validation_status="VALIDATED",
            )

    for row in _SKILL_MCQ_SEED:
        c_hash = compute_content_hash("SKILL_MCQ", row["q"])
        if not db.query(QuestionBankItem).filter(QuestionBankItem.content_hash == c_hash).first():
            create_question_item(
                db,
                institution_id=None,
                question_text=row["q"],
                question_type="SKILL_MCQ",
                section_name=row["sec"],
                topic=row["topic"],
                difficulty=row["diff"],
                options=row["opts"],
                correct_option_index=row["ans"],
                explanation=row["exp"],
                skill_names=row["skills"],
                source="TECHNICAL_SKILL_BANK",
                generation_method="EXPERT_AUTHORED",
                validation_status="VALIDATED",
            )

    for prob in _CODING_PROBLEM_SEED:
        existing_prob = db.query(CodingProblem).filter(CodingProblem.slug == prob["slug"]).first()
        starter_map = {
            "cpp": prob["starter_cpp"],
            "python": prob["starter_python"],
            "javascript": prob["starter_javascript"],
        }
        if existing_prob:
            # Upgrade previously seeded C++-only problems idempotently to multi-language
            if set(existing_prob.supported_languages or []) != {"cpp", "python", "javascript"}:
                existing_prob.supported_languages = ["cpp", "python", "javascript"]
                existing_prob.starter_code = {**(existing_prob.starter_code or {}), **starter_map}
        else:
            cp = CodingProblem(
                institution_id=None,
                slug=prob["slug"],
                title=prob["title"],
                problem_statement=prob["statement"],
                input_format=prob["input_format"],
                output_format=prob["output_format"],
                constraints=prob["constraints"],
                difficulty=prob["difficulty"],
                supported_languages=["cpp", "python", "javascript"],
                starter_code=starter_map,
                required_skills=prob["skills"],
                time_limit_ms=prob["time_limit_ms"],
                memory_limit_mb=prob["memory_limit_mb"],
                validation_status="VALIDATED",
                is_active=True,
            )
            db.add(cp)
            db.flush()
            for idx, tc in enumerate(prob["cases"], start=1):
                db.add(
                    CodingTestCase(
                        problem_id=cp.id,
                        order_index=idx,
                        input_data=tc["in"],
                        expected_output=tc["out"],
                        is_sample=bool(tc["sample"]),
                        weight=1.0,
                    )
                )

    db.commit()
