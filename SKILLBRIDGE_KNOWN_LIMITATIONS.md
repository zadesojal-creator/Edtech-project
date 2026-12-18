# SkillBridge AI – Honest Known Limitations & Operational Boundaries

1. **C++ Execution Environment on Free Cloud Hosts**:
   - Local development runs C++17 solutions in an isolated child subprocess when `g++` is installed.
   - Cloud Python hosts (e.g., Render Free Tier) without a C++ compiler or an external sandbox endpoint (`CODE_EXECUTION_API_URL`) will transparently report `RUNNER_UNAVAILABLE` rather than mocking code pass/fail results. Multi-language support beyond C++ requires adding language runners behind the `code_runner.py` adapter.
2. **Restricted External Platforms (`LeetCode`, `LinkedIn`, `CodeChef`, `HackerRank`)**:
   - SkillBridge AI intentionally does NOT scrape login-walled profiles, use unofficial private GraphQL endpoints, or bypass anti-bot controls. Where official public APIs are unavailable, profiles use student-authorized exports or T&P manual review (`NEEDS_REVIEW` / `INSUFFICIENT_EVIDENCE`).
3. **Optional API Credentials**:
   - Unauthenticated GitHub requests are rate-limited (`60 req/hr`); `GITHUB_TOKEN` is recommended for multi-student demos.
   - Live `Adzuna` and `Kaggle` adapters remain honestly unconfigured until `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` and `KAGGLE_USERNAME`/`KAGGLE_KEY` are supplied.
   - Optional `GEMINI_API_KEY` enhances summaries when provided; all core extraction and scoring engines operate deterministically without it.
4. **Numeric Compensation Metrics in Accreditation Reports**:
   - `PlacementOffer` stores flexible compensation strings (`compensation_details`). Because structured numeric CTC fields are not enforced across offers, accreditation packs (`NAAC-C5`, `NIRF`) explicitly report `median_ctc: "NOT_MEASURABLE"` rather than fabricating salary medians.
5. **Sensitive Demographic Attributes in Fairness Monitoring**:
   - Sensitive attributes (gender, caste, religion, disability) are never inferred from names/photos and are not collected by default; demographic fairness checks honestly report `NOT_MEASURABLE` unless lawful, explicitly consented data is provided.
6. **In-App Notifications & Background Jobs**:
   - Notifications persist in PostgreSQL/SQLite (`notifications` table) without paid SMTP/SMS providers. Verification/extraction runs synchronously or via FastAPI async tasks with DB status tracking rather than requiring an external Redis/Celery worker (avoiding free-tier worker sleep dependencies).
7. **Frontend Unit Test Harness**:
   - Frontend quality is currently enforced via strict TypeScript compilation (`tsc -b`), Vite production bundling, API route parity checks, and automated browser E2E walkthroughs; a dedicated Vitest/RTL suite has not yet been added.
8. **Cloud Deployment Execution**:
   - Render/Cloudflare/Supabase blueprints and startup guards are implemented and verified locally, but live external deployment to your own Render/Cloudflare/Supabase accounts has not been executed from this workspace.
