from datetime import datetime, timedelta, timezone

from app.models.tnp_models import TnpAdminActivityLog
from tests.conftest import auth_headers_for


def test_tnp_dashboard_security_outcomes_mock_isolation_announcements_and_reports(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # 1. Auth & RBAC enforcement: unauthenticated (401), student (403), recruiter (403)
    assert client.get("/api/tnp/dashboard").status_code == 401
    assert client.get("/api/tnp/dashboard", headers=aarav_headers).status_code == 403
    assert client.get("/api/tnp/dashboard", headers=recruiter_headers).status_code == 403
    assert client.get("/api/tnp/reports", headers=recruiter_headers).status_code == 403

    # 2. Tenant isolation: NIT-DEMO T&P admin cannot read PEC-DEMO student (403)
    assert client.get("/api/tnp/students/user-student-2", headers=admin_headers).status_code == 403

    # Seed second student in NIT-DEMO + update Aarav academics
    r2 = client.post(
        "/api/auth/register",
        json={
            "email": "divya.cse@nitdemo.edu",
            "password": "DemoPass123!",
            "full_name": "Divya Verma",
            "role": "student",
            "institution_code": "NIT-DEMO",
            "department": "CSE",
            "graduation_year": 2026,
        },
    )
    assert r2.status_code == 201
    divya_headers = auth_headers_for(client, "divya.cse@nitdemo.edu")
    divya_id = r2.json()["user"]["id"]
    client.post(
        "/api/skills/profile",
        headers=divya_headers,
        json={
            "target_roles": ["Software Development Engineer"],
            "academic_details": {
                "college_name": "NIT Demo",
                "department": "CSE",
                "graduation_year": 2026,
                "cgpa": 8.2,
                "cgpa_scale": 10.0,
                "degree": "B.Tech",
                "active_backlogs": 0,
            },
        },
    )

    # 3. Create 2 companies & 2 drives; Aarav receives offers from BOTH drives to test anti-double-counting!
    c1_id = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "Alpha Systems", "industry": "Cloud"},
    ).json()["company"]["id"]
    client.patch(f"/api/placement/companies/{c1_id}/verify", headers=admin_headers, json={"verification_status": "VERIFIED", "is_active": True})

    c2_id = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "Beta FinTech", "industry": "FinTech"},
    ).json()["company"]["id"]
    client.patch(f"/api/placement/companies/{c2_id}/verify", headers=admin_headers, json={"verification_status": "VERIFIED", "is_active": True})

    now = datetime.now(timezone.utc)
    d1 = client.post(
        "/api/tnp/drives",
        headers=admin_headers,
        json={
            "company_id": c1_id,
            "title": "Alpha Campus 2026",
            "role_title": "SDE-1",
            "compensation_range": "15 LPA",
            "application_deadline": (now + timedelta(days=10)).isoformat(),
            "rules": [{"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 7.0, "is_mandatory": True}],
        },
    ).json()["drive"]["id"]
    assert client.post(f"/api/tnp/drives/{d1}/approve?publish=true", headers=admin_headers).status_code == 200

    d2 = client.post(
        "/api/tnp/drives",
        headers=admin_headers,
        json={
            "company_id": c2_id,
            "title": "Beta Campus 2026",
            "role_title": "Backend SDE",
            "compensation_range": "18 LPA",
            "application_deadline": (now + timedelta(days=12)).isoformat(),
            "rules": [{"field_key": "cgpa", "operator": "GREATER_THAN_OR_EQUAL", "target_value": 7.0, "is_mandatory": True}],
        },
    ).json()["drive"]["id"]
    assert client.post(f"/api/tnp/drives/{d2}/approve?publish=true", headers=admin_headers).status_code == 200

    # Aarav applies to both D1 & D2; Divya applies to D1 (marked SELECTED ONLY, NOT offer-accepted!)
    app_a1 = client.post(f"/api/placement/drives/{d1}/apply", headers=aarav_headers, json={}).json()["application"]["id"]
    app_a2 = client.post(f"/api/placement/drives/{d2}/apply", headers=aarav_headers, json={}).json()["application"]["id"]
    app_d1 = client.post(f"/api/placement/drives/{d1}/apply", headers=divya_headers, json={}).json()["application"]["id"]

    # Divya is SELECTED only -> must NOT count as officially placed
    client.patch(f"/api/placement/applications/{app_d1}/stage", headers=admin_headers, json={"new_status": "SELECTED"})

    # Aarav gets TWO offers & accepts BOTH -> must count as 1 officially placed unique student, 2 accepted offers, multiple_offer_students=1!
    for app_id, drv_id, comp_txt in [(app_a1, d1, "15 LPA"), (app_a2, d2, "18 LPA")]:
        client.patch(f"/api/placement/applications/{app_id}/stage", headers=admin_headers, json={"new_status": "SELECTED"})
        off_id = client.post(
            f"/api/placement/drives/{drv_id}/offers",
            headers=admin_headers,
            json={"application_id": app_id, "compensation_details": comp_txt, "release_immediately": True},
        ).json()["offer"]["id"]
        client.post(f"/api/placement/offers/{off_id}/respond", headers=aarav_headers, json={"decision": "ACCEPT"})

    # 4. Create isolated Mock Placement Drive -> must NEVER affect official placement outcomes!
    mock_resp = client.post(
        "/api/tnp/mock-drives",
        headers=admin_headers,
        json={
            "title": "Pre-Placement Mock Bootcamp",
            "target_role": "Backend Engineer",
            "company_simulation_label": "MockCo",
            "required_skills": ["Python", "SQL"],
            "include_aptitude": True,
            "include_coding": False,
            "include_interview": False,
            "scheduled_at": (now + timedelta(days=2)).isoformat(),
            "student_ids": ["user-student-1", divya_id],
        },
    )
    assert mock_resp.status_code == 201
    assert mock_resp.json()["mock_drive"]["is_mock"] is True
    assert mock_resp.json()["mock_drive"]["assigned_participants"] == 2

    # 5. Verify T&P Dashboard & Official Outcomes anti-double-counting + mock isolation
    dash = client.get("/api/tnp/dashboard", headers=admin_headers).json()
    assert dash["placement_overview"]["total_students"] >= 2
    assert dash["placement_overview"]["selected_unique_students"] == 2
    assert dash["placement_overview"]["placed_accepted_unique_students"] == 1  # Aarav once only!

    outcomes = client.get("/api/tnp/placement/outcomes", headers=admin_headers).json()
    assert outcomes["mock_drives_excluded"] is True
    assert outcomes["summary"]["selected_unique_students"] == 2
    assert outcomes["summary"]["offers_accepted_total"] == 2
    assert outcomes["summary"]["officially_placed_unique_students"] == 1
    assert outcomes["summary"]["multiple_offer_students"] == 1
    assert outcomes["salary_statistics"]["min_compensation"] == 15.0
    assert outcomes["salary_statistics"]["max_compensation"] == 18.0

    # 6. Student Directory, Dossier & Remarks
    stu_list_batch = client.get("/api/tnp/students?batch=2026&page=1&page_size=10", headers=admin_headers).json()
    assert stu_list_batch["total"] >= 2
    stu_list_cse = client.get("/api/tnp/students?branch=CSE&page=1&page_size=10", headers=admin_headers).json()
    assert stu_list_cse["total"] >= 1
    assert client.post(
        f"/api/tnp/students/{divya_id}/remarks",
        headers=admin_headers,
        json={"remark_type": "MISSING_INFO_REQUEST", "visibility": "TNP_ONLY", "content": "Upload GitHub verification"},
    ).status_code == 201
    dossier = client.get(f"/api/tnp/students/{divya_id}", headers=admin_headers).json()
    assert len(dossier["admin_remarks"]) == 1

    # 7. Bulk Announcements (confirmation gate + preview + honest delivery logs)
    prev = client.post("/api/tnp/announcements/preview", headers=admin_headers, json={"target_type": "BATCH", "target_criteria": {"graduation_year": 2026}}).json()
    assert prev["recipient_count"] >= 2
    assert client.post(
        "/api/tnp/announcements",
        headers=admin_headers,
        json={"title": "Placement Briefing", "message": "Join auditorium", "target_type": "ALL_STUDENTS", "confirmed": False},
    ).status_code == 400
    ann = client.post(
        "/api/tnp/announcements",
        headers=admin_headers,
        json={"title": "Placement Briefing", "message": "Join auditorium", "target_type": "ALL_STUDENTS", "confirmed": True},
    )
    assert ann.status_code == 201
    ann_data = ann.json()["announcement"]
    assert ann_data["delivered_in_app_count"] == ann_data["recipient_count"]
    assert ann_data["email_status_summary"] == "SKIPPED_NO_PROVIDER"

    # 8. Centralized Calendar (deadlines + mock drive)
    cal = client.get("/api/tnp/calendar", headers=admin_headers).json()
    assert any(e["event_type"] == "APPLICATION_DEADLINE" for e in cal["events"])
    assert any(e["event_type"] == "MOCK_DRIVE" and e["is_mock"] is True for e in cal["events"])

    # 9. Institutional Reports & CSV/PDF Export + Audit Trail
    rep_resp = client.post(
        "/api/tnp/reports/generate",
        headers=admin_headers,
        json={"report_type": "PLACEMENT_SUMMARY", "graduation_year": 2026},
    )
    assert rep_resp.status_code == 201
    rep_id = rep_resp.json()["report"]["id"]
    csv_dl = client.get(f"/api/tnp/reports/{rep_id}/export?format=csv", headers=admin_headers)
    assert csv_dl.status_code == 200
    assert "officially_placed_unique_students" in csv_dl.text
    pdf_dl = client.get(f"/api/tnp/reports/{rep_id}/export?format=pdf", headers=admin_headers)
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")
    assert client.get(f"/api/tnp/reports/{rep_id}/export?format=csv", headers=recruiter_headers).status_code == 403

    # Verify T&P Audit Logs persisted
    with TestingSessionLocal() as db:
        assert db.query(TnpAdminActivityLog).filter(TnpAdminActivityLog.institution_id == "inst-demo-1").count() >= 5
