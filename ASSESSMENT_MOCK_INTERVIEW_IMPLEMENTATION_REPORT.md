# SkillBridge AI – Assessment & Mock Interview Agent Implementation Report

## 1. Existing Modules Reused & Preserved

- **Authentication, RBAC & Tenant Isolation**: `get_current_user`, `require_roles`, `enforce_tenant_isolation` ([security.py](file:///d:/hackthon_edtech/backend/app/core/security.py)).
- **Student Skill Profiling Agent**: `Skill`, `StudentProfile`, `StudentSkill`, `ensure_skill_catalog_seeded`, `get_or_create_skill`, and `run_skill_extraction_pipeline` ([extractor.py](file:///d:/hackthon_edtech/backend/app/services/skills/extractor.py)). Updated `extractor.py` so internal `assessment_inputs` default to `PARTIALLY_SUPPORTED` (`is_externally_proctored: False`), ensuring skills are never falsely marked independently `VERIFIED` solely for completing an internal assessment.
- **Industry Skill Gap Analysis Agent**: Consumes `SkillGapAnalysis` and `SkillGapResult` to select gap-targeted questions and prompts, and re-runs `run_gap_analysis_for_student` when technical assessments add skill evidence ([analyzer.py](file:///d:/hackthon_edtech/backend/app/services/gap/analyzer.py)).
- **Personalized Learning Path Agent**: Integrates `LearningPath`, `LearningObjective`, and `LearningAssessment` for `LEARNING_PROGRESS` assessments ([learning_models.py](file:///d:/hackthon_edtech/backend/app/models/learning_models.py)).

---

## 2. Database Migrations & Architecture Changes

- Added [assessment_models.py](file:///d:/hackthon_edtech/backend/app/models/assessment_models.py) and generated Alembic migration `44d5f2463659_add_assessment_mock_interview_tables.py` creating 18 assessment tables:
  - `question_bank`, `question_versions`, `question_options`, `question_skill_mappings`
  - `coding_problems`, `coding_test_cases`, `coding_submissions`, `coding_execution_results`
  - `assessment_templates`, `assessment_attempts`, `assessment_sections`, `assessment_responses`
  - `interview_sessions`, `interview_questions`, `interview_responses`, `interview_evaluations`
  - `assessment_results`, `assessment_audit_logs`
- Registered in [env.py](file:///d:/hackthon_edtech/backend/alembic/env.py) and [main.py](file:///d:/hackthon_edtech/backend/app/main.py).

---

## 3. Question Generation & Validated Question Bank

- Implemented [question_bank.py](file:///d:/hackthon_edtech/backend/app/services/assessment/question_bank.py):
  - **64 validated bank items** + **5 C++17 Coding Problems** (each with 2 sample test cases and 2–3 hidden test cases).
  - **Aptitude coverage**: 45 unique MCQs balanced across 5 sections (`Quantitative Aptitude`, `Logical Reasoning`, `Verbal Ability`, `Analytical Reasoning`, `Problem Solving`, spanning `EASY`/`MEDIUM`/`HARD`); dynamically draws **30 non-repeating questions (6 per section)**.
  - **Validation & Deduplication**: `validate_question_payload` and `compute_content_hash` reject malformed options, out-of-range answer indices, missing explanations, and duplicate questions (`HTTP 400`).
  - **Versioning**: T&P Admin edits create immutable `question_versions` snapshots.
- Implemented [generator.py](file:///d:/hackthon_edtech/backend/app/services/assessment/generator.py):
  - Dynamically evaluates `select_adaptive_difficulty` (`EASY`/`MEDIUM`/`HARD`) from prior `AssessmentResult` averages (`>= 82% -> HARD`, `< 50% -> EASY`, else `MEDIUM`) and persists `difficulty_rationale`.
  - Dynamically generates personalized `TECHNICAL_INTERVIEW`, `SKILL_SPECIFIC`, and `LEARNING_PROGRESS` assessments from each student's persisted `StudentSkill`s, `SkillGapResult`s, `LearningObjective`s, and `weak_topics`.

---

## 4. Isolated C++17 Code Execution Engine

- Implemented behind an extensible execution adapter in [code_runner.py](file:///d:/hackthon_edtech/backend/app/services/assessment/code_runner.py) and configured in [config.py](file:///d:/hackthon_edtech/backend/app/core/config.py):
  - **Modes supported**: `EXTERNAL_SANDBOX_API` (Piston/Judge0 HTTP API via `CODE_EXECUTION_API_URL`) and `ISOLATED_SUBPROCESS_CPP17` (`C:\MinGW\bin\g++.EXE -std=c++17 -O2` OS child-process runner).
  - **Security & Isolation**: Arbitrary code is never executed inside the FastAPI process. Pre-compilation scanner (`validate_cpp_source_safety`) blocks shell/process execution (`system`, `popen`, `CreateProcess`, `fork`, `execv`, `<windows.h>`, sockets, filesystem deletion) before compilation; execution runs in an isolated `TemporaryDirectory` with stripped environment variables, wall-clock timeouts (`2000ms`), output truncation (`64 KB`), and POSIX `RLIMIT_AS`/`RLIMIT_CPU` limits on Linux hosts.
  - **Operational Limitation**: On Windows hosts without kernel cgroups/seccomp, strict OS container/memory cgroup isolation requires configuring an external sandbox endpoint (`CODE_EXECUTION_API_URL`) for untrusted multi-tenant cloud workloads. When neither `g++` nor `CODE_EXECUTION_API_URL` exists, the runner returns `RUNNER_UNAVAILABLE` honestly instead of mocking success.

---

## 5. Scoring Formulas & Evaluation Engines ([evaluator.py](file:///d:/hackthon_edtech/backend/app/services/assessment/evaluator.py))

1. **Aptitude (/30)**: 1.0 point per correct MCQ across 5 sections (0 for wrong/unanswered), plus section-wise counts, accuracy %, elapsed time, weak topics (`< 60%`), and post-submit explanations.
2. **Coding (/100)**: Two problems (`50.0` points each), weighted proportionally by passed sample + hidden test cases verified in isolated execution. Captures `PASSED`, `PARTIAL`, `FAILED`, `COMPILE_ERROR`, `RUNTIME_ERROR`, `TLE`, and `REJECTED_UNSAFE`.
3. **Technical Interview (/10)**: Evaluates actual student text answers across 6 weighted rubric criteria:
   - Technical Correctness (`30%`), Conceptual Understanding (`20%`), Problem-Solving Approach (`15%`), Explanation Quality (`15%`), Communication Clarity (`10%`), Practical Application (`10%`).
   - Supports optional validated Gemini rubric scoring when `GEMINI_API_KEY` is configured and falls back cleanly to content-sensitive deterministic evaluation (`_score_interview_response_deterministic`).
4. **Separated Track Scores + Optional Composite**: Track metrics (`aptitude_summary`, `coding_summary`, `interview_summary`) are kept strictly separate; optional `combined_readiness_index` uses explicit `30% Aptitude / 35% Coding / 35% Interview` weighting across completed tracks only.

---

## 6. REST APIs & Security Controls ([assessment.py](file:///d:/hackthon_edtech/backend/app/api/routes/assessment.py))

- `GET /api/assessments/available`, `POST /api/assessments/generate`, `GET /api/assessments/attempts/{id}`
- `PUT /api/assessments/attempts/{id}/responses` (autosave + mark for review), `POST /api/assessments/attempts/{id}/submit`
- `GET /api/assessments/attempts/{id}/coding`, `POST /api/assessments/attempts/{id}/coding/submit`, `GET /api/assessments/coding/submissions/{id}`
- `POST /api/assessments/attempts/{id}/interview/respond`, `POST /api/assessments/attempts/{id}/interview/evaluate`
- `GET /api/assessments/attempts/{id}/results`, `GET /api/assessments/history`, `GET /api/assessments/analytics`, `POST /api/assessments/attempts/{id}/reassess`
- Admin-only: `GET /api/assessments/question-bank`, `POST /api/assessments/question-bank`, `PUT /api/assessments/question-bank/{id}`, `GET /api/assessments/analytics/cohort`
- **Security verified**:
  - Pre-submit MCQ payloads omit `correct_option_index` and `explanation`.
  - Hidden coding test cases (`is_sample == False`) never expose `input_data`, `expected_output`, or `actual_output_excerpt` via student APIs.
  - Server-side `expires_at` enforcement rejects expired submissions (`HTTP 400`).
  - Rate limiting caps coding submissions at `10 runs / 60s` (`HTTP 429`).
  - Browser assessments enforce integrity controls (timers, rate limits, hidden cases, audit logs) and are explicitly documented as **not cheat-proof** without external proctoring.

---

## 7. Verification Matrix & Results

| Check | Outcome | Evidence |
| --- | --- | --- |
| Alembic Migration (`44d5f2463659`) | **PASS** | Created and upgraded all 18 assessment & interview tables cleanly. |
| Frontend Build (`tsc -b && vite build`) | **PASS** | Exit code `0` (`dist/assets/index-CX_MfMgg.js` built in 1.04s). |
| Anti-Hardcoding Audit (`Select-String`) | **PASS** | Zero fixed scores, mocked execution outputs, fake charts, or placeholder interview evaluations. |
| Backend Test Suite (`pytest -v`) | **PASS** | **42 passed in 135.71s (0 failures)** including [test_assessment_mock_interview_agent.py](file:///d:/hackthon_edtech/backend/tests/test_assessment_mock_interview_agent.py): 30 unique Aptitude MCQs, no answer leakage, timer expiry, real `g++` compile/run (`PASSED`, `COMPILE_ERROR`, `REJECTED_UNSAFE`), two-student interview differentiation & rubric sensitivity, Question Bank validation, and `403` RBAC/tenant isolation. |
| Live Browser Verification (`http://127.0.0.1:5174/`) | **PASS** | Verified Student Assessment Hub (`ISOLATED_SUBPROCESS_CPP17` operational), 30Q Aptitude with live countdown + autosave + submit + 5-section results (`EASY` adaptation triggered), Technical Interview Q1 evaluation (`7.14/10` across 6 criteria -> `1.43/10` overall across `1/5`), live C++17 compile & run on Problem 1 (`PASSED 2/2` samples), and T&P Admin `Question Bank & Assessments` (`64` items, `0` console/network errors). |
| Cloud Free-Tier Code Runner Note | **PARTIAL (Operational Scope)** | Local `MinGW g++` isolated child-process execution is operational on host; for production Render deployment (where host lacks local `g++` / cgroups), configure `CODE_EXECUTION_API_URL` for external Piston/Judge0 sandboxing. |
