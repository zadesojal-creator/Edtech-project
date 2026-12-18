# Industry Skill Demand Intelligence Agent — Implementation Report

**Module:** Industry Skill Demand Intelligence Agent (`SkillBridge AI – Agentic Placement Intelligence Platform`)  
**Overall Status:** `PASS` (External Commercial Job Board API without credentials reported honestly as `BLOCKED`)  

---

## 1. Existing Architecture Inspected
- **Backend Core & Security:** Reused [config.py](file:///d:/hackthon_edtech/backend/app/core/config.py), [security.py](file:///d:/hackthon_edtech/backend/app/core/security.py) (`require_roles`, `enforce_tenant_isolation`, `get_current_user`), [ssrf.py](file:///d:/hackthon_edtech/backend/app/core/ssrf.py) (`validate_and_normalize_url`, `safe_http_get`, `UnsafeURLError`), and [resilience.py](file:///d:/hackthon_edtech/backend/app/core/resilience.py) (`request_with_retry`).
- **Existing Domain Modules Reused:** `Company`, `JobRole`, `JobDescription`, `JobRequirementVersion`, `JobRequiredSkill`, `SkillTaxonomyMapping`, `StudentRoleTarget`, and `IndustrySkillDemandSnapshot` in [gap_models.py](file:///d:/hackthon_edtech/backend/app/models/gap_models.py); `PlacementDrive` in [eligibility_models.py](file:///d:/hackthon_edtech/backend/app/models/eligibility_models.py); `LearningResource` in [learning_models.py](file:///d:/hackthon_edtech/backend/app/models/learning_models.py); `assert_recruiter_company_access` in [company_service.py](file:///d:/hackthon_edtech/backend/app/services/placement/company_service.py); `log_tnp_activity` in [dashboard_service.py](file:///d:/hackthon_edtech/backend/app/services/tnp/dashboard_service.py).

## 2. Existing Taxonomy Reused
- Reused `Skill`, `SkillCategory`, `CANONICAL_SKILLS`, `SKILL_CATEGORIES`, `normalize_skill_name`, `extract_skills_from_text`, `get_or_create_skill`, and `slugify` in [dictionaries.py](file:///d:/hackthon_edtech/backend/app/services/skills/dictionaries.py) (adding bounded `"node"` alias to `Node.js`) plus `ESTABLISHED_TAXONOMY_MAPPINGS` and `OCCUPATIONAL_STANDARDS` in [taxonomy.py](file:///d:/hackthon_edtech/backend/app/services/gap/taxonomy.py).

## 3. Data Sources Configured
Implemented via `BaseIndustrySourceAdapter` registry in [adapters.py](file:///d:/hackthon_edtech/backend/app/services/industry/adapters.py):
- `PLACEMENT_DRIVE_SYNC` (`PlacementDriveAdapter`): Synchronizes non-cancelled campus placement drives and recruiter-submitted `JobDescription` records.
- `PUBLIC_DATASET` (`PublicDatasetAdapter`): Synchronizes maintained O*NET / ESCO occupational baseline standards.
- `COMPANY_CAREER_PAGE` (`CompanyCareerPageAdapter`): SSRF-validated HTML + JSON-LD `JobPosting` ingestion.
- `AUTHORIZED_JOB_API` (`AuthorizedJobAPIAdapter`): Configured for Adzuna (`ADZUNA_APP_ID` / `ADZUNA_APP_KEY` environment variables).
- `MANUAL_UPLOAD` (`ManualJobDescriptionAdapter`): Handles PDF, DOCX, TXT, and structured text / URL submissions.

## 4. Source Permission Status

| Source | Adapter Type | Status | Notes |
|---|---|---|---|
| Institution Placement Drives & Partner JDs | `PLACEMENT_DRIVE_SYNC` | `PASS` (`HEALTHY`) | Authorized internal placement & recruiter JDs collected cleanly. |
| O*NET & ESCO Public Occupational Standards | `PUBLIC_DATASET` | `PASS` (`HEALTHY`) | Maintained public baseline standards ingested cleanly. |
| Adzuna Authorized Job Board API | `AUTHORIZED_JOB_API` | `BLOCKED` | `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are not configured in `.env`; adapter cleanly reports `BLOCKED` without fabricating postings. |
| Company Career Page URLs | `COMPANY_CAREER_PAGE` | `PASS` (guarded) | Enforces SSRF IP/DNS checks, HTTP 401/403/429 handling, response size limits, and bounded retries. |

## 5. Real Postings Processed
- **Automated Real-Data Validation:** Processed real campus placement drive JDs, O*NET standards, generated PDF (ReportLab) & DOCX (`python-docx`) JD uploads, and manual JD submissions with full deduplication (`content_hash`), prompt-injection neutralization, and expired posting exclusion.
- **Live Server Browser Walkthrough:** Collected 6 deduplicated postings from internal placement drives & O*NET baselines (`6 new, 6 duplicates skipped`) plus submitted `Platform Infrastructure Engineer` (`Nimbus Compute`, `Pune`) cleanly (`N=7 distinct postings`).

## 6. Extraction Methodology
Implemented in [extractor.py](file:///d:/hackthon_edtech/backend/app/services/industry/extractor.py):
- Reuses `sanitize_untrusted_jd_text` to strip `<script>`/`<style>` tags and neutralize prompt-injection directives.
- Validates uploaded PDF, DOCX, and TXT files (`validate_and_extract_jd_document` using `pdfplumber` and `python-docx`).
- Segments section headers and clauses into `MANDATORY`, `PREFERRED`, `OPTIONAL`, or `INFERRED`, extracts experience levels (`FRESHER`, `EARLY_CAREER`, `MID`, `SENIOR`, `UNSPECIFIED`) and education strings, detects language (`en`/`other`), and extracts explicit proficiencies **only** when directly stated in context (leaving unstated proficiencies `None`).

## 7. Normalization & Mapping Methodology
- Normalizes aliases (e.g., `CPP -> C++`, `JS -> JavaScript`, `Node -> Node.js`, `ML -> Machine Learning`) and recognized soft skills (`Problem Solving`, `Analytical Thinking`, `Adaptability`, `Technical Communication`, `Team Leadership`, `Teamwork & Collaboration`).
- Scans explicit skill lists for unmapped technical terms (`Kafka`, `Terraform`) and queues them as `skill_id=None`, `review_status=PENDING_REVIEW` (`reason=UNKNOWN_SKILL`) in `industry_skill_review_queue` so human approval creates permanent institutional `IndustrySkillAlias` mappings.

## 8. Demand Calculation Definitions
Implemented in [analytics_service.py](file:///d:/hackthon_edtech/backend/app/services/industry/analytics_service.py):
- Counts **distinct valid active non-expired postings** (`demand_pct = (distinct_postings_with_skill / total_distinct_valid_postings) * 100`).
- Tracks `mandatory_count`, `preferred_count`, `optional_count`, `inferred_count`, `companies_count`, `roles_count`, `location_breakdown`, `experience_breakdown`, date range, source composition, and emits explicit `SMALL_SAMPLE_CAUTION` (`< 5` postings) or `INSUFFICIENT_DATA` (`0` postings) disclosures.

## 9. Historical Trend Availability
- Window-over-window analysis (`compute_and_store_skill_trends`) compares prior vs current `window_days` periods requiring `>= 2` distinct postings in **both** windows and `>= 2` skill mentions (`EMERGING`, `INCREASING`, `STABLE`, `DECLINING`, `INSUFFICIENT_DATA`).
- **Live Demo DB Status:** `INSUFFICIENT_DATA` (0 prior postings vs 7 current postings in `30`-day window).
- **Controlled Multi-Window Test Status:** `PASS` (verified `Rust` classified `EMERGING` cleanly across 45-day prior vs current test postings).

## 10. Database Changes
- **Models:** [industry_models.py](file:///d:/hackthon_edtech/backend/app/models/industry_models.py) (12 tables: `industry_data_sources`, `industry_collection_jobs`, `industry_collection_logs`, `industry_job_postings`, `industry_job_posting_versions`, `industry_job_skills`, `industry_skill_aliases`, `industry_skill_review_queue`, `industry_role_requirement_profiles`, `industry_role_requirement_versions`, `industry_skill_trends`, `industry_learning_recommendations`).
- **Migration:** [e84b418d08e9_add_industry_skill_demand_intelligence_.py](file:///d:/hackthon_edtech/backend/alembic/versions/e84b418d08e9_add_industry_skill_demand_intelligence_.py) applied (`5d5645529e57 -> e84b418d08e9`).

## 11. Backend APIs
Implemented in [industry.py](file:///d:/hackthon_edtech/backend/app/api/routes/industry.py) (`/api/industry/*`), registered in [main.py](file:///d:/hackthon_edtech/backend/app/main.py), validated with [industry.py](file:///d:/hackthon_edtech/backend/app/schemas/industry.py):
- Sources & Health: `GET /sources`, `POST /sources`, `PATCH /sources/{source_id}`, `GET /sources/health`
- Collection: `POST /collection/run`, `GET /collection/jobs`, `GET /collection/jobs/{job_id}`
- Postings & Processing: `GET /jobs`, `GET /jobs/{job_id}`, `POST /jobs/upload`, `POST /jobs/submit`, `POST /jobs/{job_id}/extract-skills`, `GET /jobs/{job_id}/requirements`
- Demand, Trends, Roles & Companies: `GET /skills/demand`, `GET /skills/trends`, `GET /skills/{skill_id}`, `GET /roles`, `GET /roles/{role_id}`, `POST /roles/{role_id}/approve`, `GET /companies/{company_id}/requirements`
- Reviews & Mappings: `GET /reviews`, `POST /reviews/{review_id}/approve`, `POST /reviews/{review_id}/reject`, `PATCH /skills/{job_skill_id}/mapping`
- Dashboard & Learning Sync: `GET /dashboard`, `GET /analytics`, `GET /data-quality`, `GET /learning-recommendations`, `POST /learning-recommendations/refresh`, `POST /learning-recommendations/{rec_id}/review`

## 12. Frontend Pages
- [IndustryIntelligencePanel.tsx](file:///d:/hackthon_edtech/frontend/src/components/industry/IndustryIntelligencePanel.tsx) and [industry.ts](file:///d:/hackthon_edtech/frontend/src/types/industry.ts) integrated into [Layout.tsx](file:///d:/hackthon_edtech/frontend/src/components/Layout.tsx) and [AdminDashboardPage.tsx](file:///d:/hackthon_edtech/frontend/src/pages/AdminDashboardPage.tsx) (`tnp-industry`).

## 13. Skill Gap Integration
- Approved role requirement profiles (`POST /api/industry/roles/{role_id}/approve`) generate dedicated versioned `JobDescription(source_type="INDUSTRY_DEMAND_APPROVED")` records via [integration_service.py](file:///d:/hackthon_edtech/backend/app/services/industry/integration_service.py), preserving separate recruiter drive JDs and verifying student gap analysis runs cleanly against the synced feed.

## 14. Learning Path Integration
- `refresh_learning_recommendations` links high/emerging demanded skills and target student roles (`StudentRoleTarget`) to verified accessible resources (`LearningResource.is_verified_accessible == True`), preserving actual `cost_status` (`FREE`/`PAID`) and requiring T&P Admin review (`PENDING_REVIEW -> APPROVED | DISMISSED`).

## 15. Security Findings
- SSRF blocks verified for `localhost`, `127.0.0.1`, `169.254.169.254`, and `10.0.0.5` on both source registration and career URL submission.
- Verified `PermissionError` translation into `HTTP 403` when recruiters query unauthorized companies (`_enforce_recruiter_company`).
- Concurrency race on initial default source creation fixed with `_DEFAULT_SOURCES_LOCK` in [adapters.py](file:///d:/hackthon_edtech/backend/app/services/industry/adapters.py) and live database deduplicated (`Remaining sources: 3`).
- Unknown skill tokenization refined in [extractor.py](file:///d:/hackthon_edtech/backend/app/services/industry/extractor.py) to split `and`/`or`/`&` delimited terms so `Terraform` in `"Experience with Terraform and Kubernetes preferred."` is captured cleanly for review.

## 16. Automated Test Results
- **Industry Intelligence Test Suite (`pytest tests/test_industry_skill_demand_agent.py -v`):** `PASS` (after final edit, including RBAC, SSRF, PDF/DOCX uploads, unknown `Kafka` & `Terraform` capture, alias creation, duplicate/expired filtering, multi-window `EMERGING` trend check, Skill Gap sync, Learning Path verification, and tenant isolation).
- **Full Platform Regression Suite (`pytest -v`):** `PASS` — `49 passed, 1 warning in 206.94s (0:03:26)` run after final edits.
- **Frontend Production Build (`npm run build`):** `PASS` (`tsc -b && vite build` exited `0`).

## 17. Real-Data Validation Results
- Live walkthrough on `http://localhost:5174/` verified real ingestion (`6` postings collected + `1` manual JD submitted = `7` valid postings), `BLOCKED` credential check on Adzuna, Recharts demand chart (`Python`, `Docker`, `FastAPI`, `SQL`, `C++`, `PostgreSQL`, `Kubernetes`, `CI/CD`, `Git`, `Automated Testing`, `Java`), honest `INSUFFICIENT_DATA` trend reporting on 0 prior-window postings, role sync to Skill Gap Agent, and learning path recommendations generation (`11` items) with `0` console/HTTP errors.

## 18. Anti-Hardcoding Audit Findings
- `Select-String` audit across `backend/app/services/industry/*.py`, `backend/app/api/routes/industry.py`, and `frontend/src/components/industry/*.tsx`: `PASS` (`0` matches). All analytics, trend, and review outputs originate strictly from persisted records.

## 19. Deployment Configuration
- Uses existing FastAPI + SQLAlchemy (`DATABASE_URL` / Alembic migrations), Recharts/Vite/TypeScript frontend, and optional environment credentials (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_COUNTRY`) in [config.py](file:///d:/hackthon_edtech/backend/app/core/config.py). No paid scraping, GPU, Ollama, or background scheduler daemon dependency.

## 20. Remaining Limitations
- Multi-window historical trend analysis on the clean demo database initially reports `INSUFFICIENT_DATA` until postings span two comparable collection windows (`>= 2` postings each).
- Optional HTML parsing uses Python stdlib `html.parser` cleanly (since `bs4` is not installed in the backend `.venv`), which works for static/JSON-LD HTML pages while dynamic JS-rendered SPAs require authorized API feeds or direct JD uploads.

## 21. BLOCKED Dependencies
- `ADZUNA_APP_ID` / `ADZUNA_APP_KEY`: `BLOCKED` until valid Adzuna API credentials are configured in `.env`; safely disabled/isolated in code so all other adapters operate normally.
