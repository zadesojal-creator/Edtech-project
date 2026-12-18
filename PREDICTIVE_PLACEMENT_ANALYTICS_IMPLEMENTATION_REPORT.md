# Predictive Placement Analytics Agent — Implementation Report

**Module:** Predictive Placement Analytics Agent (`SkillBridge AI – Agentic Placement Intelligence Platform`)  
**Status:** Verified & Operational (`PASS`) — Real database & Scikit-learn pipeline with strict `INSUFFICIENT_DATA` guards  

---

## 1. Architecture & Integration Overview
The Predictive Placement Analytics Agent provides institution-scoped (T&P Admin only) descriptive EDA, data-quality auditing, point-in-time dataset snapshots, cross-validated Scikit-learn readiness modeling, cohort/demand forecasting, fairness screening, drift monitoring, and neutral student intervention recommendations. It reads directly from persisted ORM tables across Student Management, Student Skill Profiling, Multi-Platform Verification, Industry Skill Gap Analysis, Personalized Learning Path, Assessment & Mock Interview, Placement Eligibility, Placement Drive Management, and T&P Administration (`TnpAdminActivityLog`).

## 2. Database Schema & Migration
- **Models File:** [analytics_models.py](file:///d:/hackthon_edtech/backend/app/models/analytics_models.py)
- **Alembic Migration:** `5d5645529e57` ([5d5645529e57_add_predictive_placement_analytics_.py](file:///d:/hackthon_edtech/backend/alembic/versions/5d5645529e57_add_predictive_placement_analytics_.py)) applied via `alembic upgrade head` (`7c1d20ca04ba -> 5d5645529e57`).
- **Tables Created (9):**
  1. `analytics_dataset_snapshots`
  2. `predictive_model_registry`
  3. `predictive_model_versions` (stores serialized `joblib` bytes in PostgreSQL/SQLite `LargeBinary` column `artifact_bytes`)
  4. `predictive_training_runs`
  5. `student_placement_predictions`
  6. `cohort_placement_forecasts`
  7. `placement_demand_forecasts`
  8. `student_intervention_recommendations`
  9. `model_monitoring_runs`

## 3. Data Quality, Anti-Leakage & Reproducible Snapshots
- Implemented in [data_prep.py](file:///d:/hackthon_edtech/backend/app/services/analytics/data_prep.py):
  - Excludes `User.is_synthetic_demo == True` by default (explicit toggle `include_synthetic_demo` supported for demo inspection).
  - Excludes `MockDriveCampaign` records from all outcome metrics, snapshots, and forecasts.
  - Excludes `WITHDRAWN` student applications and deduplicates multiple offers per student so placed-student counts never inflate.
  - Censors students with active/open applications (`DRAFT`, `PENDING_APPROVAL`, `APPROVED`, `PUBLISHED`, `APPLICATION_OPEN`, `OPEN`, `IN_PROGRESS`) rather than mislabeling unfinished cycles as unplaced.
  - Enforces strict `<= observation_cutoff` filtering when extracting features (`_extract_pre_cutoff_features_for_student`).
  - Preserves missing values as `None` / `np.nan` in snapshots; median + missing-indicator imputation runs solely inside each Scikit-learn `Pipeline`.

## 4. Exploratory Data Analysis (Pandas & NumPy)
- Implemented in [eda_service.py](file:///d:/hackthon_edtech/backend/app/services/analytics/eda_service.py):
  - Computes recruitment funnel counts, conversion rates, cohort placement rates (with explicit total and participating denominators), numeric distribution summaries, monthly trends, and company/role demand.
  - Computes skill-to-outcome associations across settled student records (`>= 5` settled outcomes required; otherwise returns `INSUFFICIENT_DATA`) with an explicit observational correlation caveat (`Correlation does not imply causation`).

## 5. Predictive Modeling, Validation & Governance Gate
- Implemented in [modeling_service.py](file:///d:/hackthon_edtech/backend/app/services/analytics/modeling_service.py):
  - Minimum training floor: `MIN_TRAINING_SAMPLES = 20` with `>= 5` positive and `>= 5` negative settled outcomes; refuses to train (`status="INSUFFICIENT_DATA"`) and never emits synthetic metrics when thresholds are unmet.
  - Benchmarks `DummyClassifier(strategy="most_frequent")` baseline against `LogisticRegression`, `DecisionTreeClassifier`, and `RandomForestClassifier` via `StratifiedKFold` out-of-fold evaluation (Accuracy, Precision, Recall, F1, ROC-AUC, Brier Score).
  - Computes cohort parity & four-fifths (`0.80`) disparate-impact screening across department and graduation-year subgroups (`branch` and `institution_id`, along with `gender`, `caste`, `religion`, `disability`, `health_information`, `political_affiliation`, are excluded from individual training features).
  - Human approval workflow: newly trained versions enter `CANDIDATE` status; `POST /api/analytics/predictions/generate` rejects unapproved or retired models (`HTTP 400`) until a T&P Admin invokes `POST /api/analytics/models/{model_id}/approve`.

## 6. Explainable Predictions, Forecasts, Interventions & Drift Monitoring
- **Student Predictions:** Assigns neutral tiers (`HIGHER_ESTIMATED_READINESS`, `MODERATE_ESTIMATED_READINESS`, `ADDITIONAL_SUPPORT_RECOMMENDED`, or `INSUFFICIENT_DATA` when feature coverage `< 30%`, withholding probabilities rather than guessing), top contributing factors, missing signal lists, and limitations notices.
- **Demand Forecasting:** Evaluates `drives_count`, `applications_count`, `offers_count`, or `accepted_offers_count` with `LinearRegression` vs naive baseline MAE; returns `INSUFFICIENT_DATA` whenever `< 6` monthly historical observations exist.
- **Deterministic Interventions:** Evaluates profile completeness, external verification status, assessment scores `< 50%`, learning roadmap progress `< 40%`, and mandatory role skill coverage `< 50%`, with T&P review actions (`APPROVED_FOR_OUTREACH`, `DISMISSED`, `COMPLETED`).
- **Drift Monitoring:** `POST /api/analytics/models/{model_id}/monitor` checks emitted predictions against newly settled drive outcomes and flags `BRIER_CALIBRATION_DRIFT` when live Brier diverges `> 0.12`.

## 7. API Routes & Frontend Workspace
- **Backend Router:** [analytics.py](file:///d:/hackthon_edtech/backend/app/api/routes/analytics.py) registered in [main.py](file:///d:/hackthon_edtech/backend/app/main.py) under `/api/analytics/*` (`require_roles("tnp_admin")` + `enforce_tenant_isolation`).
- **Schemas:** [analytics.py](file:///d:/hackthon_edtech/backend/app/schemas/analytics.py).
- **Frontend UI:** [PredictiveAnalyticsPanel.tsx](file:///d:/hackthon_edtech/frontend/src/components/analytics/PredictiveAnalyticsPanel.tsx) & [analytics.ts](file:///d:/hackthon_edtech/frontend/src/types/analytics.ts) integrated into [Layout.tsx](file:///d:/hackthon_edtech/frontend/src/components/Layout.tsx) and [AdminDashboardPage.tsx](file:///d:/hackthon_edtech/frontend/src/pages/AdminDashboardPage.tsx) (`tnp-predictive`).

## 8. Verification Summary

| Check | Scope & Method | Result |
|---|---|---|
| Alembic Migration | `alembic upgrade head` -> `5d5645529e57` | `PASS` |
| Predictive ML, Leakage, Fairness & Security Test | `pytest tests/test_predictive_analytics_agent.py -v` (RBAC, `INSUFFICIENT_DATA` guards, 29-student multi-cycle seed, point-in-time cutoff anti-leakage, 4 sklearn pipelines + CV + fairness, approval gate, demand forecast, interventions, drift monitor, retirement, audit logs) | `PASS` |
| Full Platform Regression Suite | `pytest -v` (48 tests across all agents) | `PASS` (`48 passed`) |
| Frontend Build | `npm run build` (`tsc -b && vite build`) | `PASS` (`0` errors) |
| Anti-Hardcoding Audit | `Select-String` across `analytics/*.py`, `routes/analytics.py`, `components/analytics/*.tsx` | `PASS` (`0` matches) |
| Live Browser Walkthrough | T&P Admin UI on `http://localhost:5174/` (host-verified origin & screenshot `final_step_26.png`, console errors: `0`, honest `INSUFFICIENT_DATA` confirmed on sparse demo DB & synthetic-demo toggle verified) | `PASS` |
