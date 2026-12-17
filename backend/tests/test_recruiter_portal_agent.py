from datetime import datetime, timedelta, timezone

from app.models.recruiter_portal_models import (
    CandidateComparisonSession,
    RecruiterCandidateView,
    RecruiterFeedbackVersion,
)
from tests.conftest import auth_headers_for


def _create_student(client, email: str, full_name: str, *, cgpa: float | None = 8.4, branch: str = "CSE"):
    r = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "DemoPass123!",
            "full_name": full_name,
            "role": "student",
            "institution_code": "NIT-DEMO",
            "department": branch,
            "graduation_year": 2026,
        },
    )
    assert r.status_code == 201
    headers = auth_headers_for(client, email)
    if cgpa is not None:
        client.post(
            "/api/skills/profile",
            headers=headers,
            json={
                "target_roles": ["Backend Engineer"],
                "manual_skills": {"programming_languages": ["Python"], "frameworks": ["FastAPI"], "databases": ["PostgreSQL"], "development_tools": [], "core_cs_subjects": []},
                "academic_details": {
                    "college_name": "NIT Demo",
                    "department": branch,
                    "graduation_year": 2026,
                    "cgpa": cgpa,
                    "cgpa_scale": 10.0,
                    "degree": "B.Tech",
                    "active_backlogs": 0,
                },
            },
        )
        client.post("/api/skills/extract", headers=headers, json={})
    return headers, r.json()["user"]["id"]


def test_recruiter_portal_e2e_security_discovery_compare_feedback_analytics(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # Ensure Aarav has academic CGPA 8.74
    aarav_prof = client.get("/api/skills/profile", headers=aarav_headers).json()["profile"]
    client.post(
        "/api/skills/profile",
        headers=aarav_headers,
        json={
            "target_roles": aarav_prof["target_roles"],
            "internships": aarav_prof["internships"],
            "certifications": aarav_prof["certifications"],
            "academic_details": {
                "college_name": "NIT Demo",
                "department": "CSE",
                "graduation_year": 2026,
                "cgpa": 8.74,
                "cgpa_scale": 10.0,
                "degree": "B.Tech",
                "active_backlogs": 0,
                "historical_backlogs": 0,
            },
        },
    )

    # Create 2nd candidate with CGPA 8.1 and 3rd candidate with missing CGPA
    cand2_headers, cand2_id = _setup = _create_student(client, "meera.dev@nitdemo.edu", "Meera Nair", cgpa=8.1)
    _, cand3_id = _create_student(client, "nocgpa.stu@nitdemo.edu", "Kabir MissingCGPA", cgpa=None)

    # Unauthenticated & student role rejection
    assert client.get("/api/recruiter/dashboard").status_code == 401
    assert client.get("/api/recruiter/dashboard", headers=aarav_headers).status_code == 403

    # Register two companies & invite recruiters
    comp_a = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "Vertex AI Systems", "industry": "AI Cloud", "location": "Bengaluru"},
    ).json()["company"]["id"]
    client.patch(
        f"/api/placement/companies/{comp_a}/verify",
        headers=admin_headers,
        json={"verification_status": "VERIFIED", "is_active": True},
    )
    comp_b = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "SilentEmpty Corp", "industry": "FinTech"},
    ).json()["company"]["id"]

    client.post(
        "/api/placement/recruiters/invite",
        headers=admin_headers,
        json={
            "email": "lead@vertex.example.com",
            "full_name": "Arjun Vertex",
            "password": "RecruiterPass123!",
            "company_id": comp_a,
        },
    )
    rec_a_headers = auth_headers_for(client, "lead@vertex.example.com", "RecruiterPass123!")

    # Restricted recruiter in Comp A (cannot release offers)
    client.post(
        "/api/placement/recruiters/invite",
        headers=admin_headers,
        json={
            "email": "junior@vertex.example.com",
            "full_name": "Junior Vertex",
            "password": "RecruiterPass123!",
            "company_id": comp_a,
            "can_release_offers": False,
        },
    )
    rec_junior_headers = auth_headers_for(client, "junior@vertex.example.com", "RecruiterPass123!")

    # Empty Company B recruiter
    client.post(
        "/api/placement/recruiters/invite",
        headers=admin_headers,
        json={
            "email": "empty@silent.example.com",
            "full_name": "Empty Recruiter",
            "password": "RecruiterPass123!",
            "company_id": comp_b,
        },
    )
    rec_b_headers = auth_headers_for(client, "empty@silent.example.com", "RecruiterPass123!")

    # Empty dashboard check -> zero fabricated metrics
    empty_dash = client.get("/api/recruiter/dashboard", headers=rec_b_headers)
    assert empty_dash.status_code == 200
    assert empty_dash.json()["metrics"]["total_applications"] == 0
    assert empty_dash.json()["metrics"]["active_drives"] == 0

    # Recruiter A updates permitted company fields
    assert client.patch(
        f"/api/recruiter/companies/{comp_a}",
        headers=rec_a_headers,
        json={"location": "Hyderabad", "description": "Enterprise AI Infrastructure"},
    ).status_code == 200

    # Recruiter A creates drive via /api/recruiter/drives + JD
    now = datetime.now(timezone.utc)
    drv = client.post(
        "/api/recruiter/drives",
        headers=rec_a_headers,
        json={
            "company_id": comp_a,
            "title": "Vertex 2026 Platform Hiring",
            "role_title": "Platform Engineer",
            "compensation_range": "20 LPA",
            "raw_jd_text": "Requires Python, FastAPI, SQL, Docker and Git.",
            "application_deadline": (now + timedelta(days=10)).isoformat(),
            "rules": [{"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 7.5, "is_mandatory": True}],
            "submit_for_approval": True,
        },
    )
    assert drv.status_code == 201
    drive_id = drv.json()["drive"]["id"]

    # Admin approves & publishes drive
    assert client.post(f"/api/placement/drives/{drive_id}/transition", headers=admin_headers, json={"target_status": "APPROVED"}).status_code == 200
    assert client.post(f"/api/placement/drives/{drive_id}/transition", headers=admin_headers, json={"target_status": "PUBLISHED"}).status_code == 200

    # Aarav and Meera apply
    app_a = client.post(f"/api/placement/drives/{drive_id}/apply", headers=aarav_headers, json={"cover_note": "Aarav"}).json()["application"]["id"]
    app_m = client.post(f"/api/placement/drives/{drive_id}/apply", headers=cand2_headers, json={"cover_note": "Meera"}).json()["application"]["id"]

    # Recruiter B IDOR isolation checks across company, drive, application, feedback
    assert client.get(f"/api/recruiter/companies/{comp_a}", headers=rec_b_headers).status_code == 403
    assert client.get(f"/api/recruiter/drives/{drive_id}", headers=rec_b_headers).status_code == 403
    assert client.get(f"/api/recruiter/applications/{app_a}", headers=rec_b_headers).status_code == 403
    assert client.patch(
        f"/api/recruiter/applications/{app_a}/status",
        headers=rec_b_headers,
        json={"new_status": "SHORTLISTED", "confirmed": True},
    ).status_code == 403
    assert client.get("/api/recruiter/candidates/user-student-2", headers=rec_a_headers).status_code == 403  # Cross-tenant PEC-DEMO student!
    assert client.get("/api/recruiter/applications/non-existent-id", headers=rec_a_headers).status_code == 404

    # Candidate discovery: normalized skill filter + min_cgpa excludes missing CGPA + pagination + saved search
    skills_cat = client.get("/api/recruiter/skills-catalog", headers=rec_a_headers).json()["skills"]
    python_skill_id = next(s["id"] for s in skills_cat if s["canonical_name"] == "Python")

    disc = client.get(
        f"/api/recruiter/candidates?skill_ids={python_skill_id}&min_cgpa=7.5&page=1&page_size=2",
        headers=rec_a_headers,
    )
    assert disc.status_code == 200
    disc_data = disc.json()
    found_ids = [c["student_id"] for c in disc_data["candidates"]]
    assert cand3_id not in found_ids  # Missing CGPA must NOT match min_cgpa filter

    assert client.post(
        "/api/recruiter/saved-searches",
        headers=rec_a_headers,
        json={"name": "Python 7.5+ Pool", "filters_json": {"skill_id": python_skill_id, "min_cgpa": 7.5}},
    ).status_code == 201
    assert len(client.get("/api/recruiter/saved-searches", headers=rec_a_headers).json()["saved_searches"]) == 1

    # Candidate profile review: showcase policy + learning consent gating + view audit log
    prof_before = client.get(f"/api/recruiter/candidates/user-student-1?drive_id={drive_id}", headers=rec_a_headers)
    assert prof_before.status_code == 200
    pb = prof_before.json()
    assert pb["basic"]["authorized_email"] == "aarav.student@nitdemo.edu"
    assert all(p["platform"] in {"github", "codeforces"} for p in pb["external_profiles"])  # Restricted LC/KG hidden
    assert pb["eligibility"]["effective_status"] == "ELIGIBLE"
    assert pb["learning_progress"]["authorized_by_student"] is False

    # Student toggles explicit learning consent ON
    client.post(
        "/api/skills/profile",
        headers=aarav_headers,
        json={"target_roles": aarav_prof["target_roles"], "share_learning_with_recruiters": True},
    )
    prof_after = client.get(f"/api/recruiter/candidates/user-student-1?drive_id={drive_id}", headers=rec_a_headers).json()
    assert prof_after["learning_progress"]["authorized_by_student"] is True

    # Candidate Comparison (transparent weights + missing data stays null)
    cmp_resp = client.post(
        "/api/recruiter/candidates/compare",
        headers=rec_a_headers,
        json={"drive_id": drive_id, "student_ids": ["user-student-1", cand2_id]},
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert len(cmp_data["candidates"]) == 2
    meera_row = next(c for c in cmp_data["candidates"] if c["student_id"] == cand2_id)
    assert meera_row["dimensions"]["verified_evidence"]["missing"] is True
    assert meera_row["dimensions"]["verified_evidence"]["value"] is None

    # Shortlisting requires confirmation; invalid status transition rejected; feedback versioned
    assert client.patch(
        f"/api/recruiter/applications/{app_a}/status",
        headers=rec_a_headers,
        json={"new_status": "SHORTLISTED", "confirmed": False},
    ).status_code == 400
    assert client.patch(
        f"/api/recruiter/applications/{app_a}/status",
        headers=rec_a_headers,
        json={"new_status": "SHORTLISTED", "confirmed": True, "feedback": "Strong skills"},
    ).status_code == 200

    # Structured rubric feedback submission & v2 update
    fb1 = client.post(
        f"/api/recruiter/applications/{app_a}/feedback",
        headers=rec_a_headers,
        json={
            "interview_stage": "Technical Round 1",
            "overall_recommendation": "HIRE",
            "scores": {
                "technical_knowledge": 5,
                "problem_solving": 4,
                "coding_ability": 5,
                "communication": 4,
                "project_understanding": 5,
                "role_competencies": 4,
            },
            "strengths": "Solid FastAPI design",
            "interview_notes": "Internal panel notes",
            "visible_to_student": False,
        },
    )
    assert fb1.status_code == 201
    fb_id = fb1.json()["feedback"]["id"]
    fb2 = client.post(
        f"/api/recruiter/applications/{app_a}/feedback",
        headers=rec_a_headers,
        json={
            "interview_stage": "Technical Round 1",
            "overall_recommendation": "STRONG_HIRE",
            "scores": {
                "technical_knowledge": 5,
                "problem_solving": 5,
                "coding_ability": 5,
                "communication": 4,
                "project_understanding": 5,
                "role_competencies": 5,
            },
            "visible_to_student": False,
        },
    )
    assert fb2.status_code == 201
    assert fb2.json()["feedback"]["version"] == 2

    # Schedule interview via /api/recruiter/interviews + conflict rejection
    s_t = now + timedelta(days=3, hours=11)
    e_t = s_t + timedelta(minutes=45)
    assert client.post(
        "/api/recruiter/interviews",
        headers=rec_a_headers,
        json={
            "application_id": app_a,
            "round_name": "System Design Round",
            "interview_type": "TECHNICAL",
            "start_datetime": s_t.isoformat(),
            "end_datetime": e_t.isoformat(),
        },
    ).status_code == 201
    assert client.post(
        "/api/recruiter/interviews",
        headers=rec_a_headers,
        json={
            "application_id": app_a,
            "round_name": "Overlap Round",
            "interview_type": "HR",
            "start_datetime": (s_t + timedelta(minutes=10)).isoformat(),
            "end_datetime": (e_t + timedelta(minutes=10)).isoformat(),
        },
    ).status_code == 400

    # Mark SELECTED -> Junior recruiter (can_release_offers=False) blocked 403 -> Lead releases offer -> Student accepts
    assert client.patch(
        f"/api/recruiter/applications/{app_a}/status",
        headers=rec_a_headers,
        json={"new_status": "SELECTED", "confirmed": True},
    ).status_code == 200

    assert client.post(
        "/api/recruiter/offers",
        headers=rec_junior_headers,
        json={"application_id": app_a, "compensation_details": "20 LPA", "release_immediately": True},
    ).status_code == 403

    off_res = client.post(
        "/api/recruiter/offers",
        headers=rec_a_headers,
        json={"application_id": app_a, "compensation_details": "20 LPA", "release_immediately": True},
    )
    assert off_res.status_code == 201
    offer_id = off_res.json()["offer"]["id"]

    assert client.post(
        f"/api/placement/offers/{offer_id}/respond",
        headers=aarav_headers,
        json={"decision": "ACCEPT", "note": "Accepted!"},
    ).status_code == 200

    # Recruiter notifications received NEW_APPLICATION and OFFER_RESPONSE
    rec_notifs = client.get("/api/recruiter/notifications", headers=rec_a_headers).json()["notifications"]
    ev_types = {n["event_type"] for n in rec_notifs}
    assert "NEW_APPLICATION" in ev_types
    assert "OFFER_RESPONSE" in ev_types

    # Dashboard & Analytics reflect real persisted data
    dash = client.get(f"/api/recruiter/dashboard?drive_id={drive_id}", headers=rec_a_headers).json()
    assert dash["metrics"]["total_applications"] == 2
    assert dash["metrics"]["offers_accepted"] == 1

    analytics = client.get(f"/api/recruiter/analytics?drive_id={drive_id}", headers=rec_a_headers).json()
    assert analytics["sample_size"]["applications"] == 2
    assert analytics["conversions"]["offer_acceptance_rate_pct"] == 100.0
    assert analytics["small_dataset_notice"] is not None

    # Verify DB persistence for views, comparison sessions & feedback versions
    with TestingSessionLocal() as db:
        assert db.query(RecruiterCandidateView).filter(RecruiterCandidateView.student_id == "user-student-1").count() >= 2
        assert db.query(CandidateComparisonSession).filter(CandidateComparisonSession.drive_id == drive_id).count() == 1
        assert db.query(RecruiterFeedbackVersion).filter(RecruiterFeedbackVersion.feedback_id == fb_id).count() == 2
