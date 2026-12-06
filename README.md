# SkillBridge AI – Profile Verification & Student Skill Profiling Platform

An extensible, evidence-based **Multi-Platform Student Profile Verification Agent** and **Student Skill Profiling Agent** for **SkillBridge AI – Agentic Placement Intelligence Platform**.

An extensible, evidence-based **Multi-Platform Student Profile Verification Agent** module for **SkillBridge AI – Agentic Placement Intelligence Platform**.

## Key Capabilities

- **Unlimited Dynamic URL Submission**: Students can submit any number of external profile URLs (no fixed limit of 5 or 10). One failed or unsupported profile never invalidates a student's verified profiles.
- **SSRF-Safe Platform Detection Engine**: Validates URL schemes, blocks internal/loopback/cloud-metadata IPs, normalizes URLs, and detects platforms by exact/subdomain hostname matching (never naive substring checks).
- **Adapter-Based Verification Architecture**:
  - **GitHub**: Official REST API (user profile, original vs. forked repos, languages, README & test/CI/security indicators, public events). Never clones repositories or executes student code.
  - **Codeforces**: Official Codeforces API (`user.info`, `user.rating`, `user.status`) with caching and rate-limit retries.
  - **LeetCode**: Safe public reachability check + student-authorized export evidence & T&P review (never relies on unofficial private GraphQL or prohibited scraping).
  - **Kaggle**: Official Kaggle API when credentials are configured + public reachability + student-authorized evidence.
  - **CodeChef & HackerRank**: Safe public reachability + student-authorized evidence & ownership token check.
  - **LinkedIn**: Compliance-first verification using student-authorized exports and institution/graduation cross-checks (never bypasses login walls).
  - **Generic Websites**: SSRF-protected reachability check, HTML meta-tag ownership verification, and safe `UNSUPPORTED` / `INSUFFICIENT_EVIDENCE` labeling.
- **Ownership Verification**: Supports temporary public profile/repo challenge tokens, HTML meta tags, student-authorized evidence, and T&P manual approval.
- **Explainable Scoring & Threshold Engine**:
  - Platform-specific configurable weights & versioned rules (`verification_rules`, `verification_thresholds`).
  - Missing metrics are stored as `null` (never `0`) and excluded from the weighted denominator while reducing **evidence coverage (%)**.
  - Level 3 `VERIFIED` requires ALL mandatory gates: account exists, supported platform, ownership verified, minimum evidence coverage met, score >= threshold, and no unresolved anomalies.
- **Backend-Enforced Recruiter Showcase Control**: Recruiter endpoints enforce `showcase_permissions` and institution tenant isolation directly in SQL/FastAPI dependencies—restricted profiles cannot be accessed by changing URLs.
- **Individual & Consolidated Reports + PDF Export**: Downloadable PDF reports rendered via pure-Python ReportLab.
- **T&P Governance**: Review/appeal queue, manual overrides with mandatory audit reasons, rule/threshold versioning, API health monitoring, and immutable verification history.

---

## Project Structure

```text
d:\hackthon_edtech\
├── backend\
│   ├── alembic\                # Database migrations
│   ├── app\
│   │   ├── api\routes\         # auth, profiles, verification, admin, recruiter
│   │   ├── core\               # config, database, security/JWT, SSRF, resilience
│   │   ├── models\             # 15 SQLAlchemy models (users, institutions + 13 verification tables)
│   │   ├── schemas\            # Pydantic v2 request schemas
│   │   ├── seed\               # Clearly labeled synthetic demo dataset
│   │   └── services\           # detector, adapters, orchestrator, scoring, showcase, reports, pdf
│   ├── tests\                  # Automated pytest suite (mocked external APIs)
│   └── requirements.txt
├── frontend\                   # React + Vite + TypeScript + Tailwind CSS + Recharts + Lucide
├── render.yaml                 # Render free-tier deployment blueprint
└── README.md
```

---

## Local Development Setup

### 1. Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

### 3. Synthetic Demo Accounts (Evaluation Only)

When `ENABLE_DEMO_SEED=true`, the backend seeds clearly labeled synthetic demo records (`is_synthetic_demo=true`) with password `DemoPass123!`:
- **Student (NIT-DEMO)**: `aarav.student@nitdemo.edu`
- **Student (PEC-DEMO, for tenant isolation testing)**: `priya.student@pecdemo.edu`
- **T&P Admin (NIT-DEMO)**: `tnp.admin@nitdemo.edu`
- **Recruiter (NIT-DEMO)**: `talent.recruiter@acmecorp.example`

---

## Database Schema & Migrations

The schema includes `institutions`, `users`, and all 13 verification entities:
`student_platform_accounts`, `platform_integrations`, `profile_sync_runs`, `profile_evidence`, `profile_metrics`, `verification_rules`, `verification_thresholds`, `verification_reports`, `profile_anomalies`, `profile_verification_history`, `showcase_permissions`, `verification_reviews`, and `verification_audit_logs`.

Run migrations against SQLite or Supabase PostgreSQL:

```powershell
cd backend
alembic upgrade head
```

---

## Key REST API Endpoints

| Method | Endpoint | Role | Purpose |
|---|---|---|---|
| `POST` | `/api/auth/register` / `/api/auth/login` | Public | Register or authenticate user (JWT) |
| `POST` | `/api/profiles/detect` | Student, Admin | Preview platform detection & duplicate check |
| `POST` | `/api/profiles/submit` | Student | Submit any number of profile URLs |
| `GET` | `/api/profiles` | Student | Fetch authenticated student's profiles |
| `POST` | `/api/profiles/{id}/ownership-challenge` | Student | Generate public ownership challenge token |
| `POST` | `/api/profiles/{id}/authorized-evidence` | Student | Upload authorized platform export JSON |
| `POST` | `/api/verification/run` | Student | Launch bounded-concurrency verification run |
| `GET` | `/api/verification/status/{run_id}` | Student, Admin | Poll per-profile stage progress |
| `GET` | `/api/verification/profiles/{id}/report` | Student, Admin | Fetch individual profile report (+ `/pdf`) |
| `GET` | `/api/verification/student/report` | Student | Fetch consolidated student report (+ `/pdf`) |
| `POST` | `/api/verification/profiles/{id}/recheck` | Student, Admin | Trigger profile re-verification |
| `POST` | `/api/verification/profiles/{id}/appeal` | Student | Submit appeal for T&P review |
| `GET` | `/api/admin/verification/records` | T&P Admin | Search/filter campus verification records |
| `GET` | `/api/admin/verification/reviews` | T&P Admin | List pending review & appeal queue |
| `POST` | `/api/admin/verification/profiles/{id}/review` | T&P Admin | Approve/reject/override with audit log |
| `GET` / `PUT` | `/api/admin/verification/thresholds` | T&P Admin | View/update versioned thresholds & weights |
| `GET` | `/api/admin/verification/audit-logs` | T&P Admin | Inspect immutable audit trail |
| `GET` | `/api/recruiter/students` | Recruiter | List campus students with showcased count |
| `GET` | `/api/recruiter/students/{id}/profiles` | Recruiter | Fetch ONLY showcase-permitted profiles |
| `GET` / `POST` | `/api/skills/profile` | Student | Fetch or update student profile & academic details |
| `POST` | `/api/skills/resume/upload` | Student | Upload & parse PDF/DOCX resume (max 5 MB) |
| `POST` | `/api/skills/github/analyze` | Student | Analyze GitHub repos, languages, manifests & categories |
| `GET` / `POST` / `PUT` / `DELETE` | `/api/skills/projects` | Student | Manage projects & technology-to-skill mappings |
| `POST` | `/api/skills/extract` | Student | Run central multi-source skill extraction pipeline |
| `GET` | `/api/skills/{id}/evidence` | Student, Admin | Inspect skill evidence trail & proficiency history |
| `POST` | `/api/skills/{id}/confirm` / `reject` | Student | Confirm, edit proficiency, or reject detected skills |
| `GET` | `/api/skills/completeness` | Student | Compute separate 8-section profile completeness |
| `GET` | `/api/skills/report` (+ `/pdf`) | Student | Structured skill profile report & PDF export |
| `GET` / `POST` | `/api/skills/integration/*` | Student, Admin | Skill Gap, Learning Path, Assessment & Eligibility payloads |

---

## Automated Testing

All automated tests run against mocked HTTPX platform API responses and isolated temporary SQLite databases (no external API keys required):

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```

Frontend typecheck & production build:

```powershell
cd frontend
npm run build
```

---

## Free-Tier Cloud Deployment Guide (Cloudflare Pages + Render + Supabase)

### 1. Supabase (PostgreSQL)
1. Create a free Supabase project and copy the **Transaction Pooler** connection string.
2. Format `DATABASE_URL` as:
   `postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres`
3. Note free-tier constraints: Supabase free tier has a 500 MB database storage limit and pauses inactive projects after 7 days of inactivity.

### 2. Render (FastAPI Backend)
1. Connect your repository to Render using `render.yaml` (Free web service plan).
2. Set environment secrets in Render Dashboard: `DATABASE_URL`, `CORS_ORIGINS` (your Cloudflare Pages URL), and optional `GITHUB_TOKEN` (increases GitHub REST API quota from 60 req/hr to 5,000 req/hr).
3. Note free-tier constraints: Render free instances spin down after 15 minutes of inactivity (cold starts take ~30–50 seconds) and provide 512 MB RAM—hence verification concurrency is bounded (`MAX_CONCURRENT_VERIFICATIONS=4`) and no local LLM/GPU is used.

### 3. Cloudflare Pages (React Frontend)
1. Connect `frontend/` in Cloudflare Pages.
2. Build command: `npm run build` | Output directory: `dist`.
3. Set build environment variable `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`.
