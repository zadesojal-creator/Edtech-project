from tests.conftest import auth_headers_for


def test_17_recruiter_access_restrictions_enforced_in_backend(client):
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")

    # Student 1 has 5 profiles: GitHub (VERIFIED), Codeforces (VERIFIED),
    # LeetCode (PARTIALLY_VERIFIED -> restricted), Kaggle (UNVERIFIED -> restricted), LinkedIn (NEEDS_REVIEW -> restricted)
    resp = client.get("/api/recruiter/students/user-student-1/profiles", headers=recruiter_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    returned_platforms = {p["platform"] for p in data["profiles"]}
    assert returned_platforms == {"github", "codeforces"}

    # Direct API lookup for a restricted profile MUST return 403 Forbidden
    for restricted_id in ("prof-demo-lc", "prof-demo-kg", "prof-demo-li"):
        direct = client.get(f"/api/recruiter/profiles/{restricted_id}", headers=recruiter_headers)
        assert direct.status_code == 403

    # Direct API lookup for a permitted verified profile succeeds
    allowed = client.get("/api/recruiter/profiles/prof-demo-gh", headers=recruiter_headers)
    assert allowed.status_code == 200
    assert allowed.json()["showcase_as_verified"] is True

    # Cross-tenant student (inst-demo-2) MUST be blocked (403)
    cross_tenant = client.get("/api/recruiter/students/user-student-2/profiles", headers=recruiter_headers)
    assert cross_tenant.status_code == 403


def test_18_student_data_and_tenant_isolation(client):
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    # Priya trying to read Aarav's individual profile report -> 403
    r1 = client.get("/api/verification/profiles/prof-demo-gh/report", headers=priya_headers)
    assert r1.status_code == 403

    # Priya trying to submit an appeal on Aarav's profile -> 403
    r2 = client.post(
        "/api/verification/profiles/prof-demo-gh/appeal",
        headers=priya_headers,
        json={"reason": "Trying unauthorized appeal"},
    )
    assert r2.status_code == 403

    # T&P Admin from NIT-DEMO trying to view PEC-DEMO student's report -> 403
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    r3 = client.get("/api/admin/verification/students/user-student-2/report", headers=admin_headers)
    assert r3.status_code == 403


def test_19_tnp_manual_review_override_and_audit_log(client):
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")

    # Approve LinkedIn profile that was NEEDS_REVIEW and allow showcase
    rev_resp = client.post(
        "/api/admin/verification/profiles/prof-demo-li/review",
        headers=admin_headers,
        json={
            "decision": "APPROVED",
            "new_status": "VERIFIED",
            "reason": "Verified dual-degree transcript with registrar.",
            "override_showcase": True,
            "verify_ownership": True,
        },
    )
    assert rev_resp.status_code == 200
    body = rev_resp.json()
    assert body["previous_status"] == "NEEDS_REVIEW"
    assert body["new_status"] == "VERIFIED"
    assert body["can_showcase_to_recruiter"] is True

    # Recruiter can now view the newly approved profile
    rec_resp = client.get("/api/recruiter/students/user-student-1/profiles", headers=recruiter_headers)
    assert rec_resp.status_code == 200
    assert "linkedin" in {p["platform"] for p in rec_resp.json()["profiles"]}

    # Audit log must capture the manual decision
    logs_resp = client.get("/api/admin/verification/audit-logs", headers=admin_headers)
    assert logs_resp.status_code == 200
    actions = [l["action"] for l in logs_resp.json()["logs"]]
    assert "MANUAL_REVIEW_DECISION" in actions
