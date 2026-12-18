# SkillBridge AI – Hackathon Demonstration Guide

Complete reproducible walkthrough across **Student**, **Recruiter**, **T&P Admin**, and **Public Credential Verification** using the isolated `NIT-DEMO` synthetic demo tenant.

---

## 1. Starting the Platform Locally

**Terminal 1 — Backend (FastAPI + SQLite/Postgres)**:
```powershell
cd d:\hackthon_edtech\backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

**Terminal 2 — Frontend (React + Vite)**:
```powershell
cd d:\hackthon_edtech\frontend
npm run dev -- --host 127.0.0.1 --port 5174
```

Open **`http://127.0.0.1:5174`**. *(Backend seeds `NIT-DEMO` and `PEC-DEMO` automatically on startup when `ENABLE_DEMO_SEED=true`.)*

---

## 2. Demo Accounts (`NIT-DEMO` Tenant)

| Role | Email | Password | Intended Workspace |
|---|---|---|---|
| **Student** | `aarav.student@nitdemo.edu` | `DemoPass123!` | Full student journey |
| **Recruiter (`Acme Cloud Corp`)** | `talent.recruiter@acmecorp.example` | `DemoPass123!` | Company drives, candidate discovery, shortlisting, offers |
| **T&P Admin (`NIT Demo`)** | `tnp.admin@nitdemo.edu` | `DemoPass123!` | College dashboard, eligibility, analytics, governance, NAAC & VC issuance |
| **Peer Tenant Isolation Test** | `priya.student@pecdemo.edu` | `DemoPass123!` | Demonstrates strict institutional tenant separation |

---

## 3. Reproducible Demo Script

### Act A — Student Journey (`aarav.student@nitdemo.edu`)
1. Sign in via **Demo Quick Sign-In** or manual login.
2. **Verification Overview** (`GET /api/profiles`): Show multi-platform verification statuses (`GitHub`, `Codeforces`, `LeetCode`) + evidence logs.
3. **Skill Profile Overview** (`GET /api/skills/profile`): Point out verified vs `STUDENT_PROVIDED` resume skills and `85%` profile completeness.
4. **Skill Gap Analysis** (`POST /api/gap/analyze/{jd_id}`): Select a target role JD and trigger live gap comparison (`Skills Meeting Requirements` vs `Missing Skills` vs `Insufficient Evidence`).
5. **Learning Path** (`POST /api/gap/analyses/{id}/learning-path`): Show prioritized stages generated from actual gaps.
6. **Assessments & Interview**: Open Aptitude Assessment (30 randomized MCQs, no answers leaked in network payload prior to submission).
7. **Placement Eligibility & Drives**: View `ELIGIBLE` checklist with exact CGPA/branch/backlog criteria and offer acceptance state.
8. **Reports & Credentials**: View issued Open Badges 3.0 Ed25519 credential (`did:key:z...`), toggle **Shared with Recruiters**, and generate/download a multi-sheet `.xlsx` or `.pdf` **Student Readiness Report**.

### Act B — Recruiter Journey (`talent.recruiter@acmecorp.example`)
1. Sign in as Recruiter.
2. Show **Recruiter Overview & Companies**: Scoped strictly to `Acme Cloud Corp (Demo)`.
3. **Candidate Discovery**: Filter real candidates by normalized skill taxonomy IDs, verified GitHub/coding status, and eligibility.
4. **Drives, Interviews & Offers**: Show drive applicant stages, feedback rubric, and conflict-checked interview scheduling.

### Act C — T&P Admin Governance, Analytics & Accreditation (`tnp.admin@nitdemo.edu`)
1. **T&P Overview**: Live database metrics separating unique placed students (`Placed (Unique)`) from total application counts, excluding mock drives.
2. **Industry Intelligence**: Show normalized job market demand (`Active Valid Postings`, `Normalized Skills Seen`, `Pending Human Reviews`).
3. **Predictive Analytics**: Show honest `INSUFFICIENT HISTORICAL DATA` guard on sparse cohorts (no fabricated predictions).
4. **Trust & Governance**: Click **Verify Hash Chain** (`Audit Integrity Status: PASSED`) and show Explainability + Fairness monitors (`NOT_MEASURABLE` on uncollected demographic fields).
5. **Accreditation & Badges**: Generate a `NAAC` Evidence Pack (confirm `NAAC-C5` reports `median ctc: NOT_MEASURABLE`), click **Approve for Filing** (`APPROVED_FOR_FILING`), issue an Open Badges 3.0 credential, and run **Verify ID** (`Verification Result: VALID`, `signature_valid=true`).

---

## 4. Recovery Instructions if Any Demo Step Fails
- Reset/re-seed clean database locally by checking Alembic revision (`.\.venv\Scripts\alembic.exe upgrade head`) and ensuring backend port `8010` + frontend `5174` are both listening.
- Verify health endpoint: `http://127.0.0.1:8010/api/health` returns `{"status":"ok","database":"connected"}`.
