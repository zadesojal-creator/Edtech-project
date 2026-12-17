from datetime import datetime, timedelta, timezone

from tests.conftest import auth_headers_for


def _setup_student(
    client,
    email: str,
    full_name: str,
    *,
    inst: str = "NIT-DEMO",
    dept: str = "CSE",
    grad: int = 2026,
    cgpa: float = 8.5,
):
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
    headers = auth_headers_for(client, email)
    up = client.post(
        "/api/skills/profile",
        headers=headers,
        json={
            "target_roles": ["Backend Engineer"],
            "academic_details": {
                "college_name": inst,
                "department": dept,
                "graduation_year": grad,
                "cgpa": cgpa,
                "cgpa_scale": 10.0,
                "degree": "B.Tech",
                "active_backlogs": 0,
                "historical_backlogs": 0,
            },
        },
    )
    assert up.status_code == 200
    return headers, r.json()["user"]["id"]


def test_full_placement_drive_lifecycle_and_security(client, test_db):
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # Seed Aarav's academic CGPA (8.74) cleanly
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

    # Create ineligible student (CGPA 6.2) in same institution
    low_cgpa_headers, _ = _setup_student(client, "rohan.low@nitdemo.edu", "Rohan Kumar", cgpa=6.2)

    # 1. Admin registers & verifies two companies; verifies duplicate company is blocked
    comp_a_resp = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={
            "name": "CloudScale Labs",
            "industry": "Cloud Infrastructure",
            "website_url": "https://cloudscale.example.com",
            "location": "Bengaluru",
            "contact_email": "campus@cloudscale.example.com",
            "description": "Distributed cloud systems company",
        },
    )
    assert comp_a_resp.status_code == 201
    comp_a_id = comp_a_resp.json()["company"]["id"]

    dup_comp = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "CloudScale Labs"},
    )
    assert dup_comp.status_code == 400

    ver_resp = client.patch(
        f"/api/placement/companies/{comp_a_id}/verify",
        headers=admin_headers,
        json={"verification_status": "VERIFIED", "is_active": True},
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["company"]["verification_status"] == "VERIFIED"

    comp_b_id = client.post(
        "/api/placement/companies",
        headers=admin_headers,
        json={"name": "OtherCorp Systems", "industry": "FinTech"},
    ).json()["company"]["id"]

    # 2. Admin invites recruiters for Company A and Company B
    rec_a_resp = client.post(
        "/api/placement/recruiters/invite",
        headers=admin_headers,
        json={
            "email": "hr.cloudscale@example.com",
            "full_name": "Neha CloudScale",
            "password": "RecruiterPass123!",
            "company_id": comp_a_id,
            "title": "Lead Campus Recruiter",
        },
    )
    assert rec_a_resp.status_code == 201
    rec_a_headers = auth_headers_for(client, "hr.cloudscale@example.com", "RecruiterPass123!")

    rec_b_resp = client.post(
        "/api/placement/recruiters/invite",
        headers=admin_headers,
        json={
            "email": "hr.othercorp@example.com",
            "full_name": "Vikram OtherCorp",
            "password": "RecruiterPass123!",
            "company_id": comp_b_id,
        },
    )
    assert rec_b_resp.status_code == 201
    rec_b_headers = auth_headers_for(client, "hr.othercorp@example.com", "RecruiterPass123!")

    # 3. Recruiter A creates draft drive + real JD + Eligibility CGPA >= 8.0 rule
    now = datetime.now(timezone.utc)
    drv_resp = client.post(
        "/api/placement/drives",
        headers=rec_a_headers,
        json={
            "company_id": comp_a_id,
            "title": "Campus 2026 Backend Hiring",
            "role_title": "Backend Engineer",
            "job_location": "Bengaluru",
            "work_mode": "HYBRID",
            "compensation_range": "18 LPA",
            "openings_count": 5,
            "application_open_at": (now - timedelta(hours=1)).isoformat(),
            "application_deadline": (now + timedelta(days=10)).isoformat(),
            "raw_jd_text": "Looking for Python, FastAPI, PostgreSQL, Docker and Data Structures engineers.",
            "rules": [
                {
                    "rule_code": "MIN_CGPA_8",
                    "category": "ACADEMIC",
                    "criterion_label": "Minimum CGPA >= 8.0",
                    "field_key": "cgpa",
                    "operator": "GREATER_THAN_OR_EQUAL",
                    "target_value": 8.0,
                    "is_mandatory": True,
                }
            ],
            "submit_for_approval": False,
        },
    )
    assert drv_resp.status_code == 201
    drive_id = drv_resp.json()["drive"]["id"]
    assert drv_resp.json()["drive"]["drive_status"] == "DRAFT"

    # Cross-company isolation check: Recruiter B cannot access/edit Company A's drive (403)
    assert (
        client.get(f"/api/placement/drives/{drive_id}/applications", headers=rec_b_headers).status_code == 403
    )

    # Recruiter A submits for approval, but CANNOT self-approve or self-publish (403)
    sub_resp = client.post(
        f"/api/placement/drives/{drive_id}/transition",
        headers=rec_a_headers,
        json={"target_status": "PENDING_APPROVAL"},
    )
    assert sub_resp.status_code == 200
    assert (
        client.post(
            f"/api/placement/drives/{drive_id}/transition",
            headers=rec_a_headers,
            json={"target_status": "APPROVED"},
        ).status_code
        == 403
    )

    # 4. Admin approves -> Recruiter still cannot self-publish (403) -> Admin publishes drive
    app_resp = client.post(
        f"/api/placement/drives/{drive_id}/transition",
        headers=admin_headers,
        json={"target_status": "APPROVED"},
    )
    assert app_resp.status_code == 200
    assert (
        client.post(
            f"/api/placement/drives/{drive_id}/transition",
            headers=rec_a_headers,
            json={"target_status": "PUBLISHED"},
        ).status_code
        == 403
    )
    pub_resp = client.post(
        f"/api/placement/drives/{drive_id}/transition",
        headers=admin_headers,
        json={"target_status": "PUBLISHED"},
    )
    assert pub_resp.status_code == 200
    assert pub_resp.json()["drive"]["drive_status"] == "PUBLISHED"

    # Cross-tenant student (Priya in PEC-DEMO) cannot see NIT-DEMO drive or apply
    priya_drives = client.get("/api/placement/drives", headers=priya_headers).json()["drives"]
    assert all(d["id"] != drive_id for d in priya_drives)
    assert client.post(f"/api/placement/drives/{drive_id}/apply", headers=priya_headers, json={}).status_code == 403

    # 5. Ineligible student (CGPA 6.2) is blocked from applying by Eligibility Agent (400)
    bad_apply = client.post(
        f"/api/placement/drives/{drive_id}/apply",
        headers=low_cgpa_headers,
        json={"cover_note": "Trying to apply"},
    )
    assert bad_apply.status_code == 400
    assert "eligibility" in bad_apply.json()["detail"].lower()

    # Eligible student (Aarav) applies cleanly
    good_apply = client.post(
        f"/api/placement/drives/{drive_id}/apply",
        headers=aarav_headers,
        json={"cover_note": "Strong Python & FastAPI background", "document_url": "https://portfolio.example.com/aarav.pdf"},
    )
    assert good_apply.status_code == 201
    app_id = good_apply.json()["application"]["id"]

    # Duplicate application blocked (400)
    assert (
        client.post(f"/api/placement/drives/{drive_id}/apply", headers=aarav_headers, json={}).status_code == 400
    )

    # Another student cannot withdraw Aarav's application (403)
    assert (
        client.post(f"/api/placement/applications/{app_id}/withdraw", headers=low_cgpa_headers, json={}).status_code == 403
    )

    # 6. Recruiter reviews applicants, shortlists, and schedules interview with conflict check
    apps_list = client.get(f"/api/placement/drives/{drive_id}/applications", headers=rec_a_headers)
    assert apps_list.status_code == 200
    assert len(apps_list.json()["applications"]) == 1
    assert apps_list.json()["applications"][0]["eligibility_status"] == "ELIGIBLE"

    sl_resp = client.patch(
        f"/api/placement/applications/{app_id}/stage",
        headers=rec_a_headers,
        json={"new_status": "SHORTLISTED", "stage_name": "Resume Shortlist", "feedback": "Solid FastAPI projects"},
    )
    assert sl_resp.status_code == 200
    assert sl_resp.json()["application"]["status"] == "SHORTLISTED"

    t_start = now + timedelta(days=2, hours=10)
    t_end = t_start + timedelta(minutes=45)
    sch_resp = client.post(
        f"/api/placement/drives/{drive_id}/schedules",
        headers=rec_a_headers,
        json={
            "application_id": app_id,
            "round_name": "Technical Round 1",
            "interview_type": "TECHNICAL",
            "start_datetime": t_start.isoformat(),
            "end_datetime": t_end.isoformat(),
            "interviewer_name": "Ananya TechLead",
            "interviewer_email": "ananya@cloudscale.example.com",
            "location_or_link": "https://meet.example.com/tech1",
        },
    )
    assert sch_resp.status_code == 201

    # Overlapping interview for same student must be rejected (400)
    overlap_resp = client.post(
        f"/api/placement/drives/{drive_id}/schedules",
        headers=rec_a_headers,
        json={
            "application_id": app_id,
            "round_name": "HR Round Overlapping",
            "interview_type": "HR",
            "start_datetime": (t_start + timedelta(minutes=15)).isoformat(),
            "end_datetime": (t_end + timedelta(minutes=15)).isoformat(),
        },
    )
    assert overlap_resp.status_code == 400
    assert "conflict" in overlap_resp.json()["detail"].lower()

    # 7. Recruiter marks SELECTED & releases offer; student accepts offer
    sel_resp = client.patch(
        f"/api/placement/applications/{app_id}/stage",
        headers=rec_a_headers,
        json={"new_status": "SELECTED", "stage_name": "Final Selection"},
    )
    assert sel_resp.status_code == 200

    off_resp = client.post(
        f"/api/placement/drives/{drive_id}/offers",
        headers=rec_a_headers,
        json={
            "application_id": app_id,
            "compensation_details": "18 LPA + ESOPs",
            "expiration_date": (now + timedelta(days=7)).isoformat(),
            "release_immediately": True,
        },
    )
    assert off_resp.status_code == 201
    offer_id = off_resp.json()["offer"]["id"]
    assert off_resp.json()["offer"]["offer_status"] == "RELEASED"

    acc_resp = client.post(
        f"/api/placement/offers/{offer_id}/respond",
        headers=aarav_headers,
        json={"decision": "ACCEPT", "note": "Delighted to accept!"},
    )
    assert acc_resp.status_code == 200
    assert acc_resp.json()["offer"]["offer_status"] == "ACCEPTED"

    # Verify student applications list, offers list, offer history, drive history, and my_eligibility work cleanly
    stu_apps_resp = client.get("/api/placement/student/applications", headers=aarav_headers)
    assert stu_apps_resp.status_code == 200
    assert len(stu_apps_resp.json()["applications"]) == 1
    assert len(stu_apps_resp.json()["applications"][0]["history"]) >= 4

    stu_offers_resp = client.get("/api/placement/offers", headers=aarav_headers)
    assert stu_offers_resp.status_code == 200
    assert stu_offers_resp.json()["offers"][0]["offer_status"] == "ACCEPTED"

    off_hist_resp = client.get(f"/api/placement/offers/{offer_id}/history", headers=aarav_headers)
    assert off_hist_resp.status_code == 200
    assert len(off_hist_resp.json()["history"]) >= 1

    drv_hist_resp = client.get(f"/api/placement/drives/{drive_id}/history", headers=rec_a_headers)
    assert drv_hist_resp.status_code == 200

    aarav_drives_resp = client.get("/api/placement/drives", headers=aarav_headers)
    assert aarav_drives_resp.status_code == 200
    matched_d = [d for d in aarav_drives_resp.json()["drives"] if d["id"] == drive_id][0]
    assert matched_d["my_eligibility"]["effective_status"] == "ELIGIBLE"

    # 8. Verify Notifications delivery logs (honest SKIPPED_NO_PROVIDER for SMTP) and Statistics
    notif_resp = client.get("/api/placement/notifications", headers=aarav_headers)
    assert notif_resp.status_code == 200
    notifs = notif_resp.json()["notifications"]
    assert any(n["event_type"] == "OFFER_RELEASED" for n in notifs)
    assert any(dl["channel"] == "IN_APP" and dl["status"] == "DELIVERED" for n in notifs for dl in n["delivery_logs"])
    assert any(dl["channel"] == "EMAIL" and dl["status"] == "SKIPPED_NO_PROVIDER" for n in notifs for dl in n["delivery_logs"])

    stats_resp = client.get(f"/api/placement/stats?drive_id={drive_id}", headers=admin_headers)
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["total_applications"] == 1
    assert stats["offers_accepted_count"] == 1
    assert stats["unique_placed_students"] == 1
    assert len(stats["recent_audit_logs"]) >= 5
