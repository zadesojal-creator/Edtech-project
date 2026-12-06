# Personalized Learning Path Agent — Implementation & Verification Report

## 1. Architecture & Integration Summary

The **Personalized Learning Path Agent** is implemented directly inside the existing **SkillBridge AI** FastAPI + SQLAlchemy + Alembic + React/Vite/TypeScript codebase, integrating end-to-end with:
- **Multi-Platform Profile Verification Agent** (verified external account signals)
- **Student Skill Profiling Agent** (`StudentSkill`, `StudentProject`, `Skill`, `run_skill_extraction_pipeline`, `map_project_technologies_and_skills`)
- **Industry Skill Gap Analysis Agent** (`SkillGapAnalysis`, `SkillGapResult`, `run_gap_analysis_for_student`, `JobRequiredSkill`)
- **Existing Security & Platform Infrastructure** (`get_current_user`, `require_roles`, `enforce_tenant_isolation`, `safe_http_get`, `validate_and_normalize_url`, `VerificationAuditLog`)

### Database Schema (`backend/app/models/learning_models.py` + Alembic `644c89e75d64_add_learning_path_tables.py`)
12 relational tables migrated cleanly:
1. `student_learning_preferences` (`weekly_study_hours`, `preferred_format`, `preferred_languages`, `target_completion_date`, `academic_workload_level`, `learning_goals`)
2. `learning_paths` (`gap_analysis_id`, `target_role`, `current_version`, `overall_progress_pct`, `total_estimated_hours`, `total_actual_hours`, `weekly_schedule`, `status`)
3. `learning_path_versions` (immutable roadmap snapshots & `change_reason` per version)
4. `learning_modules` (only relevant stages selected per student from `Foundation`, `Core concepts`, `Practical implementation`, `Advanced application`, `Project development`, `Assessment and revision`)
5. `learning_objectives` (gap-derived skill objectives with priority score/label/rationale, prerequisites, outcomes, exercises, assessment criteria, completion conditions)
6. `learning_resources` (public docs/guides/courses per skill with `cost_status`, `difficulty`, `is_verified_accessible`, `verification_note`, `last_checked_at`)
7. `learning_resource_verification` (per-check HTTP verification audit records)
8. `student_learning_progress` (`status`, `started_at`, `completed_at`, `actual_study_hours`, `completed_exercises`, `evidence_of_improvement`, `student_confirmed`)
9. `learning_activities` (timestamped event log including `RESOURCE_VIEWED`, `OBJECTIVE_STARTED`, `PROGRESS_UPDATE`, `PROJECT_SUBMITTED`, `ASSESSMENT_COMPLETED`, `OBJECTIVE_COMPLETED`)
10. `learning_assessments` (`score`, `max_score`, `passed`, `status`, `feedback`)
11. `learning_project_recommendations` (multi-skill capstone projects dynamically synthesized from student gap clusters with deliverable milestones & submission tracking)
12. `learning_path_history` (longitudinal adaptation audit log with `trigger_event`, `previous_progress_pct`, `new_progress_pct`)

---

## 2. Backend Engines & REST APIs

- **Prioritizer & Weekly Schedule (`backend/app/services/learning/prioritizer.py`)**:
  - Configurable weighted scoring (`compute_objective_priority`): combines mandatory/preferred requirement weight, proficiency delta (handling `INSUFFICIENT_EVIDENCE` cleanly), live job-demand frequency across stored JDs, prerequisite leverage across target gaps, and prior weak assessment bonuses.
  - Topological prerequisite ordering (`topologically_order_skills` via `SKILL_PREREQUISITES` DAG) ensures prerequisite skills appear before dependent targets.
  - Preference-aware weekly schedule (`build_weekly_schedule`) uses student `weekly_study_hours` when configured (`STUDENT_PREFERENCE`) or clearly labels unset preferences as `DEFAULT_ESTIMATE_UNSET_PREFERENCE`, flagging deadline capacity mismatches honestly.
- **Live Resource Discovery & Verification (`backend/app/services/learning/resource_discovery.py`)**:
  - Maps skills to official public documentation and free educational platforms (`OFFICIAL_RESOURCE_CATALOG` + live-searchable official doc fallbacks) and verifies accessibility via SSRF-protected `safe_http_get`.
  - Records every check result honestly: unreachable, 404, TLS-failing, or SSRF-blocked URLs are marked `is_verified_accessible = False` (`UNAVAILABLE`) with exact error diagnostics — never fabricated as accessible.
- **Adaptive Roadmap & Closed-Loop Engine (`backend/app/services/learning/roadmap_engine.py`, `backend/app/services/learning_path_service.py`)**:
  - Enforces strict progress integrity: viewing/opening a resource (`log_resource_view`) logs `RESOURCE_VIEWED` and **never** marks an objective `COMPLETED`; `complete_objective` rejects requests lacking completed exercises, passing assessment (`>=70%`), submitted project evidence, or documented confirmation (`HTTP 400`).
  - Closed-loop adaptation on project submission (`submit_project_evidence`) and assessments (`record_assessment_result`): writes `StudentProject` / `StudentProjectTechnology` or `assessment_inputs` -> re-runs `run_skill_extraction_pipeline` -> re-runs `run_gap_analysis_for_student` -> produces `v2`/`v3+` `LearningPathVersion` & `LearningPathHistory` while preserving prior progress and resolving closed gaps.
- **API Endpoints (`backend/app/api/routes/learning.py`, `backend/app/api/routes/gap.py`)**:
  - `POST /api/gap/analyses/{analysis_id}/learning-path` (upgraded bridge keeping `SkillGapPage` compatible)
  - `POST /api/learning/generate`, `GET /api/learning/path`, `GET /api/learning/paths/{path_id}/history`
  - `PUT /api/learning/preferences`, `POST /api/learning/objectives/{objective_id}/start`, `POST /api/learning/objectives/{objective_id}/resource-view`
  - `PUT /api/learning/objectives/{objective_id}/progress`, `POST /api/learning/objectives/{objective_id}/complete`, `POST /api/learning/objectives/{objective_id}/assess`
  - `POST /api/learning/projects/{recommendation_id}/submit`, `GET /api/learning/resources`, `POST /api/learning/paths/{path_id}/regenerate`
  - `GET /api/learning/analytics/cohort` (strictly `tnp_admin` + tenant-isolated)

---

## 3. Frontend Dashboards

- **Student Learning Roadmap (`frontend/src/pages/LearningPathPage.tsx`, `frontend/src/types/learning.ts`, sidebar `Learning Path`)**:
  - Displays KPI cards (Target Role, Overall Progress, Study Effort Est vs Actual, High-Priority Gaps, Verified Resources), Study Preferences drawer, prerequisite-ordered staged roadmap, explainable priority rationales, live Verified/Unavailable resource badges, interactive practical exercise checklist, assessment score recorder, multi-skill Capstone Project Evidence submission form, Weekly Study Schedule, and Adaptive Version History timeline.
- **T&P Admin Cohort Learning Analytics (`frontend/src/components/CohortLearningAnalyticsPanel.tsx`, `AdminDashboardPage.tsx` `Cohort Learning` tab)**:
  - Aggregates institution-scoped cohort metrics: Active Learners, Average Progress %, Study Hours (Actual vs Estimated), Submitted Projects, Assessment Pass Rate, Top Unclosed Bottleneck Skills bar chart, and Student Roadmaps Overview table.

---

## 4. Verification Matrix & Honest Results

| Check | Scope | Status | Observed Evidence |
| --- | --- | --- | --- |
| Alembic Migration | `alembic revision --autogenerate` & `upgrade head` | **PASS** | Created `644c89e75d64_add_learning_path_tables.py` and applied all 12 learning path tables cleanly to SQLite DB. |
| Frontend Build | `tsc -b && vite build` in `frontend/` | **PASS** | Exited with code `0` (`dist/assets/index-CKXaLGsy.js` built in 555ms, zero TypeScript errors). |
| Anti-Hardcoding Audit | `Select-String` across `backend/app/services/learning/`, `LearningPathPage.tsx`, `CohortLearningAnalyticsPanel.tsx` | **PASS** | Zero hardcoded student names, company mocks, fake percentages, `TODO`, or `FIXME` entries. |
| Backend Automated Test Suite | `pytest -v` (39 tests including `test_personalized_learning_path_agent.py`) | **PASS** | `39 passed in 55.18s` covering live/mocked resource HTTP checks + 404 fallback, distinct multi-student/multi-role path generation, preference adaptation, strict completion blocking (HTTP 400 on resource-only attempt), exercise logging, project submission + assessment closed-loop adaptation (`v1 -> v2 -> v3 -> v4` with version history), RBAC (`403`), cross-institution isolation (`403`), and T&P Cohort Learning Analytics. |
| Live Browser Workflow (`http://127.0.0.1:5174/`) | Browser walkthrough across Student & T&P Admin sessions | **PASS** | Verified `/api/learning/generate` (`v1`), `/api/learning/preferences` (`v2`, 9 weeks → 7 weeks at 8h/wk), `/api/learning/objectives/{id}/start`, `/api/learning/paths/{id}/regenerate` (`v3` + live HTTP 200 verification on MDN docs), `Adaptive Version History` real-time updates, and `T&P Admin Cohort Learning` analytics tab (`GET /api/learning/analytics/cohort` HTTP 200). Host NAT64/local-CA failures on external sites (`kubernetes.io`, `redis.io`, `docs.docker.com`, etc.) were honestly surfaced as `Unavailable` with exact error notes rather than fabricated. |
