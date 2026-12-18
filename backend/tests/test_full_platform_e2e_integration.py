from datetime import datetime, timedelta, timezone
from io import BytesIO
import uuid
import zipfile

from reportlab.pdfgen import canvas

from app.models.skill_models import Skill, SkillCategory, SkillEvidence, StudentSkill
from tests.conftest import auth_headers_for


def _make_pdf(lines: list[str]) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf)
    y = 780
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


def test_unified_14_agent_platform_e2e_security_and_isolation(client, test_db):
    TestingSessionLocal, _ = test_db

    # ── 0. Health Check (live DB ping), Security Headers, Auth & Privilege Escalation Guards ──
    health = client.get("/api/health")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["status"] == "ok"
    assert hdata["database"] == "connected"
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"

    # Unauthenticated / invalid bearer rejected
    assert client.get("/api/profiles").status_code == 401
    assert client.get("/api/profiles", headers={"Authorization": "Bearer forged.jwt.token"}).status_code == 401

    # Self-registration MUST block privileged roles (privilege escalation prevention)
    for bad_role in ("tnp_admin", "recruiter"):
        esc = client.post(
            "/api/auth/register",
            json={
                "email": f"attacker_{bad_role}@nitdemo.edu",
                "password": "Password123!",
                "full_name": "Unauthorized Escalation",
                "role": bad_role,
                "institution_code": "NIT-DEMO",
            },
        )
        assert esc.status_code == 403

    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # ── 1. Unified Student Registration, Profile, Bounded Resume Upload & SSRF Guard ──
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "ananya.e2e@nitdemo.edu",
            "password": "DemoPass123!",
            "full_name": "Ananya Deshmukh",
            "role": "student",
            "institution_code": "NIT-DEMO",
            "department": "CSE",
            "graduation_year": 2026,
        },
    )
    assert reg.status_code == 201, reg.text
    ananya_id = reg.json()["user"]["id"]
    stu_headers = auth_headers_for(client, "ananya.e2e@nitdemo.edu")

    # SSRF profile URL blocked cleanly
    ssrf_resp = client.post(
        "/api/profiles/detect",
        json={"urls": ["http://169.254.169.254/latest/meta-data"]},
        headers=stu_headers,
    )
    assert ssrf_resp.status_code == 200
    assert ssrf_resp.json()["results"][0]["valid"] is False

    # Oversized resume (>5MB) rejected cleanly with 400
    oversize_resp = client.post(
        "/api/skills/resume/upload",
        headers=stu_headers,
        files={"file": ("huge.pdf", b"%PDF-" + (b"A" * 5_243_000), "application/pdf")},
    )
    assert oversize_resp.status_code == 400

    # Complete Student Profile + Academic Record
    prof_up = client.post(
        "/api/skills/profile",
        headers=stu_headers,
        json={
            "professional_summary": "Backend engineer focused on Python, FastAPI, Docker, and Distributed Systems.",
            "target_roles": ["Cloud Backend Engineer"],
            "manual_skills": {
                "programming_languages": ["Python", "SQL"],
                "frameworks": ["FastAPI"],
                "databases": ["PostgreSQL"],
                "development_tools": ["Docker", "Git"],
                "core_cs_subjects": ["DBMS", "Data Structures and Algorithms"],
            },
            "academic_details": {
                "college_name": "NIT Demo",
                "department": "CSE",
                "current_academic_year": 4,
                "graduation_year": 2026,
                "cgpa": 8.85,
                "active_backlogs": 0,
            },
        },
    )
    assert prof_up.status_code == 200, prof_up.text

    # Upload real PDF resume & confirm parsed skills
    resume_pdf = _make_pdf([
        "Ananya Deshmukh",
        "Education: B.Tech CSE, CGPA: 8.85/10, 2026",
        "Technical Skills: Python, FastAPI, Docker, PostgreSQL",
        "Projects: Microservice Gateway using FastAPI and Docker",
    ])
    up_res = client.post(
        "/api/skills/resume/upload",
        headers=stu_headers,
        files={"file": ("ananya_resume.pdf", resume_pdf, "application/pdf")},
    )
    assert up_res.status_code == 201
    resume_id = up_res.json()["resume_id"]
    conf_res = client.post(
        f"/api/skills/resume/{resume_id}/confirm",
        headers=stu_headers,
        json={"confirmed_skills": ["Python", "FastAPI", "Docker", "PostgreSQL"]},
    )
    assert conf_res.status_code == 200

    # ── 2. External Profile Submit -> Verified Skill Extraction -> Verified Skill Grant ──
    sub_prof = client.post(
        "/api/profiles/submit",
        headers=stu_headers,
        json={"urls": ["https://github.com/ananya-e2e"], "run_immediately": False},
    )
    assert sub_prof.status_code == 201

    ext_resp = client.post("/api/skills/extract", headers=stu_headers, json={})
    assert ext_resp.status_code == 200
    assert (ext_resp.json()["skills_detected_count"] + ext_resp.json()["skills_updated_count"]) >= 3

    # Also ensure an explicit independently verified Python skill exists for badge issuance
    with TestingSessionLocal() as db:
        cat = db.query(SkillCategory).first()
        py_sk = db.query(Skill).filter(Skill.canonical_name == "Python").first()
        if py_sk is None:
            py_sk = Skill(
                id=str(uuid.uuid4()),
                canonical_name="Python",
                slug="python",
                category_id=cat.id,
                aliases=[],
            )
            db.add(py_sk)
            db.flush()
        ananya_py = (
            db.query(StudentSkill)
            .filter(StudentSkill.student_id == ananya_id, StudentSkill.skill_id == py_sk.id)
            .first()
        )
        ananya_py.evidence_status = "VERIFIED"
        ananya_py.proficiency_level = "ADVANCED"
        ananya_py.evidence_confidence = 0.91
        ananya_py.confirmation_status = "CONFIRMED"
        db.add(
            SkillEvidence(
                id=str(uuid.uuid4()),
                student_skill_id=ananya_py.id,
                student_id=ananya_id,
                skill_id=py_sk.id,
                evidence_source="GITHUB",
                evidence_description="Verified FastAPI repository evidence",
                verification_status="VERIFIED",
            )
        )
        db.commit()
        verified_py_skill_id = ananya_py.id

    # ── 3. Industry JD -> Skill Gap Analysis -> Learning Path -> Objective Update ──
    jd_resp = client.post(
        "/api/gap/jobs",
        headers=recruiter_headers,
        json={
            "title": "Cloud Backend Engineer E2E",
            "role_category": "Backend Developer",
            "company_name": "Acme Corp (Demo)",
            "raw_description": "Mandatory Skills: Python, FastAPI, Docker, Kubernetes. Preferred: PostgreSQL.",
        },
    )
    assert jd_resp.status_code in (200, 201), jd_resp.text
    jd_id = jd_resp.json()["id"]

    gap_resp = client.post(f"/api/gap/analyze/{jd_id}", headers=stu_headers)
    assert gap_resp.status_code in (200, 201), gap_resp.text
    gap_data = gap_resp.json()
    gap_id = gap_data.get("analysis_id") or (gap_data["analysis"]["id"] if "analysis" in gap_data else gap_data["id"])

    lp_resp = client.post(f"/api/gap/analyses/{gap_id}/learning-path", headers=stu_headers)
    assert lp_resp.status_code in (200, 201), lp_resp.text
    lp_payload = lp_resp.json()
    assert "plan_id" in lp_payload and lp_payload["gap_analysis_id"] == gap_id

    # ── 4. Assessment Agent (30-Q Aptitude) ──
    apt_start = client.post(
        "/api/assessments/generate",
        headers=stu_headers,
        json={"assessment_type": "APTITUDE"},
    )
    assert apt_start.status_code in (200, 201), apt_start.text
    apt_data = apt_start.json()
    attempt_id = apt_data["id"]
    questions = apt_data["questions"]
    assert len(questions) == 30
    assert all("correct_option_index" not in q for q in questions)
    for q in questions[:5]:
        save_r = client.put(
            f"/api/assessments/attempts/{attempt_id}/responses",
            headers=stu_headers,
            json={"question_id": q["question_id"], "selected_option_index": 0},
        )
        assert save_r.status_code == 200
    apt_sub = client.post(
        f"/api/assessments/attempts/{attempt_id}/submit",
        headers=stu_headers,
    )
    assert apt_sub.status_code == 200, apt_sub.text
    assert apt_sub.json()["result"]["score"] >= 0

    # ── 5. Recruiter + T&P Placement Drive -> Eligibility -> Apply -> Shortlist -> Offer -> Outcome ──
    ctx = client.get("/api/recruiter/companies", headers=recruiter_headers)
    assert ctx.status_code == 200
    acme_company_id = ctx.json()["companies"][0]["id"]

    deadline_dt = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    drive_resp = client.post(
        "/api/placement/drives",
        headers=recruiter_headers,
        json={
            "company_id": acme_company_id,
            "title": "Unified E2E Backend Drive",
            "role_title": "Cloud Backend Engineer",
            "description": "E2E hiring drive for Python & FastAPI backend engineers.",
            "eligible_batches": [2026],
            "eligible_branches": ["CSE"],
            "required_skills": ["Python"],
            "application_deadline": deadline_dt,
            "rules": [
                {
                    "field_key": "cgpa",
                    "operator": "GREATER_THAN_OR_EQUAL",
                    "target_value": 8.0,
                    "is_mandatory": True,
                    "criterion_label": "Minimum CGPA 8.0",
                }
            ],
        },
    )
    assert drive_resp.status_code == 201, drive_resp.text
    drive_id = drive_resp.json()["drive"]["id"]

    # T&P Admin approves and publishes drive cleanly
    tr_app = client.post(
        f"/api/placement/drives/{drive_id}/transition",
        headers=admin_headers,
        json={"target_status": "APPROVED"},
    )
    assert tr_app.status_code == 200
    tr_pub = client.post(
        f"/api/placement/drives/{drive_id}/transition",
        headers=admin_headers,
        json={"target_status": "APPLICATION_OPEN"},
    )
    assert tr_pub.status_code == 200

    # Student checks Eligibility & Applies
    elig_resp = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=stu_headers, json={})
    assert elig_resp.status_code == 200
    assert elig_resp.json()["effective_status"] == "ELIGIBLE"

    app_resp = client.post(
        f"/api/placement/drives/{drive_id}/apply",
        headers=stu_headers,
        json={"cover_note": "Excited to contribute to Acme Cloud team."},
    )
    assert app_resp.status_code == 201
    application_id = app_resp.json()["application"]["id"]

    # Student receives notifications & cross-tenant student Priya CANNOT see Ananya's application
    assert client.post(f"/api/placement/applications/{application_id}/withdraw", headers=priya_headers, json={}).status_code in (403, 404)

    # Recruiter shortlists -> selects -> releases offer -> Ananya accepts
    sl = client.patch(
        f"/api/recruiter/applications/{application_id}/status",
        headers=recruiter_headers,
        json={"new_status": "SHORTLISTED", "feedback": "Strong verified Python & CGPA.", "confirmed": True},
    )
    assert sl.status_code == 200, sl.text

    sel = client.patch(
        f"/api/recruiter/applications/{application_id}/status",
        headers=recruiter_headers,
        json={"new_status": "SELECTED", "feedback": "Cleared E2E evaluation.", "confirmed": True},
    )
    assert sel.status_code == 200, sel.text

    offer_resp = client.post(
        f"/api/placement/drives/{drive_id}/offers",
        headers=recruiter_headers,
        json={
            "application_id": application_id,
            "compensation_details": "CTC per band",
            "release_immediately": True,
        },
    )
    assert offer_resp.status_code == 201, offer_resp.text
    offer_id = offer_resp.json()["offer"]["id"]

    acc_offer = client.post(
        f"/api/placement/offers/{offer_id}/respond",
        headers=stu_headers,
        json={"decision": "ACCEPT"},
    )
    assert acc_offer.status_code == 200

    # ── 6. T&P Dashboard Sync, Governance Chain, Accreditation Pack & Signed Open Badge VC ──
    tnp_dash = client.get("/api/tnp/dashboard", headers=admin_headers)
    assert tnp_dash.status_code == 200
    assert tnp_dash.json()["placement_overview"]["placed_accepted_unique_students"] >= 1

    integrity = client.post("/api/governance/audit/verify-chain", headers=admin_headers)
    assert integrity.status_code == 200
    assert integrity.json()["status"] == "PASSED"

    naac = client.post(
        "/api/accreditation/packs",
        headers=admin_headers,
        json={"framework": "NAAC", "academic_year": "2025-26"},
    )
    assert naac.status_code == 200
    assert next(c for c in naac.json()["criteria"] if c["code"] == "NAAC-C5")["metrics"]["median_ctc"] == "NOT_MEASURABLE"

    badge = client.post(
        "/api/credentials/issue",
        headers=admin_headers,
        json={
            "student_id": ananya_id,
            "achievement_type": "VERIFIED_SKILL",
            "source_entity_id": verified_py_skill_id,
            "is_public_shareable": True,
        },
    )
    assert badge.status_code == 200
    badge_id = badge.json()["id"]

    pub_check = client.get(f"/api/credentials/verify/{badge_id}")
    assert pub_check.status_code == 200
    assert pub_check.json()["verification_status"] == "VALID"
    assert pub_check.json()["signature_valid"] is True

    rep = client.post(f"/api/reports/student/{ananya_id}", headers=stu_headers, json={})
    assert rep.status_code == 200
    rep_id = rep.json()["id"]
    rep_xlsx = client.get(f"/api/reports/student/{ananya_id}/export?report_id={rep_id}&format=xlsx", headers=stu_headers)
    assert rep_xlsx.status_code == 200
    with zipfile.ZipFile(BytesIO(rep_xlsx.content)) as zf:
        assert "xl/workbook.xml" in zf.namelist()
