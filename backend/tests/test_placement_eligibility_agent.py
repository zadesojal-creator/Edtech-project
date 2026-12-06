from datetime import datetime, timedelta, timezone

from app.models.assessment_models import AssessmentAttempt, AssessmentResult
from app.models.eligibility_models import EligibilityEvaluation
from tests.conftest import auth_headers_for


def _register_student(client, email: str, full_name: str, inst: str = "NIT-DEMO", dept: str = "CSE", grad: int = 2026):
    r = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "DemoPass123!",
            "full_name": full_name,
            "role": "student",
            "institution_code": inst,
            "department": dept,
            "graduation_year": grad,
        },
    )
    assert r.status_code == 201
    return auth_headers_for(client, email), r.json()["user"]["id"]


def test_all_10_placement_eligibility_scenarios_and_security(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")

    # Security check: unsafe SQL/Python expression inside rule MUST be rejected (400)
    unsafe_rule_resp = client.post(
        "/api/eligibility/drives",
        headers=admin_headers,
        json={
            "title": "Unsafe Probe",
            "company_name": "EvilCorp",
            "role_title": "SDE",
            "rules": [{"field_key": "cgpa", "operator": "EQUALS", "target_value": "7.0; DROP TABLE users; --"}],
        },
    )
    assert unsafe_rule_resp.status_code == 400

    # Prepare Aarav's full academic record (CGPA 8.74, 0 active backlogs, preserving seeded skills)
    aarav_prof = client.get("/api/skills/profile", headers=aarav_headers).json()["profile"]
    up_aarav = client.post(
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
    assert up_aarav.status_code == 200

    # Create distinct students for scenarios 2, 3, 4, 5
    # S2: Fails CGPA (6.1 < 7.5)
    s2_headers, s2_id = _register_student(client, "fail.cgpa@nitdemo.edu", "S2 FailCgpa")
    client.post(
        "/api/skills/profile",
        headers=s2_headers,
        json={
            "manual_skills": {"programming_languages": ["Python"], "databases": ["SQL"]},
            "academic_details": {"department": "CSE", "graduation_year": 2026, "cgpa": 6.1, "active_backlogs": 0},
        },
    )
    client.post("/api/skills/extract", headers=s2_headers, json={})

    # S3: Missing CGPA (active_backlogs=0 provided, cgpa=None!)
    s3_headers, s3_id = _register_student(client, "missing.cgpa@nitdemo.edu", "S3 MissingCgpa")
    client.post(
        "/api/skills/profile",
        headers=s3_headers,
        json={
            "manual_skills": {"programming_languages": ["Python"], "databases": ["SQL"]},
            "academic_details": {"department": "CSE", "graduation_year": 2026, "cgpa": None, "active_backlogs": 0},
        },
    )
    client.post("/api/skills/extract", headers=s3_headers, json={})

    # S4: Unavailable backlog info (cgpa=8.5 provided, active_backlogs=None!)
    s4_headers, s4_id = _register_student(client, "missing.backlog@nitdemo.edu", "S4 MissingBacklog")
    client.post(
        "/api/skills/profile",
        headers=s4_headers,
        json={
            "manual_skills": {"programming_languages": ["Python"], "databases": ["SQL"]},
            "academic_details": {"department": "CSE", "graduation_year": 2026, "cgpa": 8.5},
        },
    )
    client.post("/api/skills/extract", headers=s4_headers, json={})

    # S5: Unverified skill evidence (has Python & SQL manually/student-provided, NOT verified)
    s5_headers, s5_id = _register_student(client, "unverified.skill@nitdemo.edu", "S5 UnverifiedSkill")
    client.post(
        "/api/skills/profile",
        headers=s5_headers,
        json={
            "manual_skills": {"programming_languages": ["Python"], "databases": ["SQL"]},
            "academic_details": {"department": "CSE", "graduation_year": 2026, "cgpa": 8.8, "active_backlogs": 0},
        },
    )
    client.post("/api/skills/extract", headers=s5_headers, json={})

    # Create Drive A (Open, configurable criteria requiring verified skills)
    future_deadline = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    drive_resp = client.post(
        "/api/eligibility/drives",
        headers=admin_headers,
        json={
            "title": "Acme Backend Drive 2026",
            "company_name": "Acme Cloud",
            "role_title": "Backend SDE",
            "application_deadline": future_deadline,
            "rules": [
                {"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 7.5, "is_mandatory": True},
                {"field_key": "active_backlogs", "operator": "LESS_THAN_OR_EQUAL", "target_value": 0, "is_mandatory": True},
                {"field_key": "branch", "operator": "IN", "target_value": ["CSE", "Computer Science & Engineering"], "is_mandatory": True},
                {"field_key": "graduation_year", "operator": "EQUALS", "target_value": 2026, "is_mandatory": True},
                {"field_key": "required_skills", "operator": "IN", "target_value": ["Python", "SQL"], "is_mandatory": True, "requires_verified": True},
            ],
        },
    )
    assert drive_resp.status_code == 201
    drive_id = drive_resp.json()["drive"]["id"]

    # Scenario 1: Aarav satisfies ALL mandatory rules -> ELIGIBLE
    ev1 = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=aarav_headers, json={}).json()
    assert ev1["effective_status"] == "ELIGIBLE"
    assert ev1["counts"]["passed"] == 5

    # Scenario 2: S2 fails mandatory CGPA rule -> NOT_ELIGIBLE
    ev2 = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=s2_headers, json={}).json()
    assert ev2["effective_status"] == "NOT_ELIGIBLE"
    assert any(r["criterion"] == "CGPA" and r["result"] == "FAIL" for r in ev2["failed_rules"])

    # Scenario 3: S3 has missing CGPA -> INSUFFICIENT_DATA (NOT failed!)
    ev3 = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=s3_headers, json={}).json()
    assert ev3["effective_status"] == "INSUFFICIENT_DATA"
    assert ev3["counts"]["failed"] == 0
    assert any(r["criterion"] == "CGPA" and r["result"] == "INSUFFICIENT_DATA" for r in ev3["missing_information"])

    # Scenario 4: S4 has unavailable backlog info -> INSUFFICIENT_DATA (NOT failed!)
    ev4 = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=s4_headers, json={}).json()
    assert ev4["effective_status"] == "INSUFFICIENT_DATA"
    assert any(r["criterion"] == "Active Backlogs" and r["result"] == "INSUFFICIENT_DATA" for r in ev4["missing_information"])

    # Scenario 5: S5 has unverified skill evidence -> PENDING_REVIEW (NOT failed!)
    ev5 = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=s5_headers, json={}).json()
    assert ev5["effective_status"] == "PENDING_REVIEW"
    assert len(ev5["unverified_requirements"]) >= 1

    # Scenario 6: Expired application deadline -> APPLICATION_CLOSED
    past_deadline = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    closed_drive = client.post(
        "/api/eligibility/drives",
        headers=admin_headers,
        json={
            "title": "Closed Drive",
            "company_name": "PastCorp",
            "role_title": "Analyst",
            "application_deadline": past_deadline,
            "rules": [{"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 6.0}],
        },
    ).json()["drive"]
    ev6 = client.post(f"/api/eligibility/drives/{closed_drive['id']}/evaluate", headers=aarav_headers, json={}).json()
    assert ev6["effective_status"] == "APPLICATION_CLOSED"

    # Scenario 7: Changed rule version (v1 -> v2 raises min CGPA to 9.0 -> Aarav 8.74 becomes NOT_ELIGIBLE while v1 history kept)
    v2_resp = client.post(
        f"/api/eligibility/drives/{drive_id}/rules",
        headers=admin_headers,
        json={
            "change_reason": "Raised CGPA cutoff to 9.0",
            "activate_immediately": True,
            "re_evaluate_existing": True,
            "rules": [
                {"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 9.0, "is_mandatory": True},
                {"field_key": "active_backlogs", "operator": "LESS_THAN_OR_EQUAL", "target_value": 0, "is_mandatory": True},
            ],
        },
    )
    assert v2_resp.status_code == 201
    assert v2_resp.json()["version_number"] == 2

    versions_data = client.get(f"/api/eligibility/drives/{drive_id}/versions", headers=admin_headers).json()
    assert len(versions_data["versions"]) == 2
    aarav_hist = client.get("/api/eligibility/student/history", headers=aarav_headers).json()["history"]
    drive_hist = [h for h in aarav_hist if h["drive_id"] == drive_id]
    assert len(drive_hist) >= 2
    assert {h["rule_set_version"] for h in drive_hist}.issuperset({1, 2})
    latest_aarav = next(h for h in drive_hist if h["rule_set_version"] == 2)
    assert latest_aarav["effective_status"] == "NOT_ELIGIBLE"

    # Scenario 8: Non-destructive approved override on S2's latest (v2) evaluation
    s2_latest = next(
        c for c in client.get(f"/api/eligibility/drives/{drive_id}/summary", headers=admin_headers).json()["candidates"]
        if c["student_name"] == "S2 FailCgpa"
    )
    ov_resp = client.post(
        f"/api/eligibility/evaluations/{s2_latest['evaluation_id']}/override",
        headers=admin_headers,
        json={"new_status": "ELIGIBLE", "reason": "Dean special academic waiver verified."},
    )
    assert ov_resp.status_code == 200
    ov_data = ov_resp.json()
    assert ov_data["original_status"] == "NOT_ELIGIBLE"
    assert ov_data["effective_status"] == "ELIGIBLE"
    assert ov_data["has_admin_override"] is True

    # Scenario 9: Student Appeal + Review Request workflow
    doc_req = client.post(
        "/api/eligibility/reviews/document-request",
        headers=admin_headers,
        json={
            "evaluation_id": ev3["evaluation_id"],
            "requested_items": ["Official Semester Grade Sheet"],
            "notes": "Please upload verified transcript for CGPA calculation.",
        },
    )
    assert doc_req.status_code == 201
    doc_resp = client.post(
        f"/api/eligibility/reviews/{doc_req.json()['id']}/respond",
        headers=s3_headers,
        json={"response_note": "Uploaded official semester transcript", "document_name": "Official Semester Grade Sheet"},
    )
    assert doc_resp.status_code == 200

    appeal_sub = client.post(
        "/api/eligibility/appeals",
        headers=aarav_headers,
        json={
            "evaluation_id": latest_aarav["evaluation_id"],
            "reason": "CGPA is 8.74 plus verified AWS cert and hackathon winner status.",
        },
    )
    assert appeal_sub.status_code == 201
    appeal_rev = client.post(
        f"/api/eligibility/appeals/{appeal_sub.json()['id']}/review",
        headers=admin_headers,
        json={
            "decision": "APPROVED",
            "decision_reason": "Approved placement cell exception.",
            "override_status": "ELIGIBLE",
        },
    )
    assert appeal_rev.status_code == 200
    assert appeal_rev.json()["status"] == "APPROVED"

    # Scenario 10: Unauthorized Recruiter & Cross-Tenant Isolation + CSV Export
    assert client.get(f"/api/eligibility/drives/{drive_id}/summary", headers=recruiter_headers).status_code == 403
    assert client.get(f"/api/eligibility/evaluations/{ev2['evaluation_id']}", headers=recruiter_headers).status_code == 403
    assert client.get(f"/api/eligibility/evaluations/{ev2['evaluation_id']}", headers=priya_headers).status_code == 403
    assert client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=priya_headers, json={}).status_code == 403

    # Recruiter eligible endpoint returns ONLY cleared candidates (never ineligible/missing/private CGPA)
    rec_eligible = client.get(f"/api/recruiter/drives/{drive_id}/eligible-candidates", headers=recruiter_headers)
    assert rec_eligible.status_code == 200
    rec_names = {c["full_name"] for c in rec_eligible.json()["eligible_candidates"]}
    assert "S2 FailCgpa" in rec_names  # cleared via non-destructive override
    assert "S3 MissingCgpa" not in rec_names  # withheld!
    assert "S4 MissingBacklog" not in rec_names  # withheld!
    assert all("cgpa" not in c and "active_backlogs" not in c for c in rec_eligible.json()["eligible_candidates"])

    # Admin Cohort Summary & CSV Export
    summary = client.get(f"/api/eligibility/drives/{drive_id}/summary?status=ELIGIBLE", headers=admin_headers)
    assert summary.status_code == 200
    assert len(summary.json()["candidates"]) >= 2

    csv_resp = client.get(f"/api/eligibility/drives/{drive_id}/export.csv", headers=admin_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]


def test_and_or_rule_groups_and_assessment_integration(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")

    # Seed an actual coding AssessmentResult for Aarav (78/100)
    db = TestingSessionLocal()
    try:
        att = AssessmentAttempt(
            institution_id="inst-demo-1",
            student_id="user-student-1",
            assessment_type="CODING",
            title="Coding Test",
            difficulty_selected="MEDIUM",
            difficulty_rationale="Test",
            time_limit_minutes=60,
            status="SUBMITTED",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            total_score=78.0,
            max_score=100.0,
            percentage=78.0,
        )
        db.add(att)
        db.flush()
        db.add(
            AssessmentResult(
                attempt_id=att.id,
                institution_id="inst-demo-1",
                student_id="user-student-1",
                assessment_type="CODING",
                score=78.0,
                max_score=100.0,
                percentage=78.0,
                feedback_summary="Coding verified",
            )
        )
        db.commit()
    finally:
        db.close()

    # Drive with OR group (either coding_score >= 75 OR internship_count >= 2)
    dr = client.post(
        "/api/eligibility/drives",
        headers=admin_headers,
        json={
            "title": "OR-Group Assessment Drive",
            "company_name": "FlexiTech",
            "role_title": "SDE-1",
            "groups": [{"group_key": "PRACTICAL_ALT", "label": "Coding OR 2+ Internships", "logic_operator": "OR"}],
            "rules": [
                {"field_key": "coding_score", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 75, "group_key": "PRACTICAL_ALT", "is_mandatory": True},
                {"field_key": "internship_count", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 2, "group_key": "PRACTICAL_ALT", "is_mandatory": True},
            ],
        },
    )
    assert dr.status_code == 201
    drive_id = dr.json()["drive"]["id"]
    ev = client.post(f"/api/eligibility/drives/{drive_id}/evaluate", headers=aarav_headers, json={}).json()
    assert ev["effective_status"] == "ELIGIBLE"
