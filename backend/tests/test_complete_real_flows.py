"""Tests verifying all newly implemented real auth, storage, seeding, coding, and Gemini JD flows."""
from __future__ import annotations

import re
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.models.assessment_models import CodingProblem
from app.models.entities import PlatformIntegration
from app.services.adapters.registry import ensure_platform_integrations_seeded
from app.services.assessment.question_bank import ensure_question_bank_seeded
from app.services.gap.jd_parser import extract_requirements_from_jd


def test_logout_revocation_and_change_password(client: TestClient):
    # Login
    r_in = client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "DemoPass123!"},
    )
    assert r_in.status_code == 200
    tok1 = r_in.json()["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 200

    # Wrong current password rejected
    r_bad = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"current_password": "WrongPassword!", "new_password": "NewPassword123!"},
    )
    assert r_bad.status_code == 400

    # Valid change password revokes tok1 and returns fresh tok2
    with patch("app.api.routes.auth.is_smtp_configured", return_value=False):
        r_chg = client.post(
            "/api/auth/change-password",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"current_password": "DemoPass123!", "new_password": "NewPassword123!"},
        )
    assert r_chg.status_code == 200
    tok2 = r_chg.json()["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 200

    # Logout revokes tok2 server-side
    r_out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok2}"})
    assert r_out.status_code == 200 and r_out.json()["revoked"] is True
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401


def test_student_email_verification_flow(client: TestClient):
    sent: list[dict] = []

    def fake_send(*, to_email: str, subject: str, body_text: str):
        sent.append({"to": to_email, "subject": subject, "body": body_text})
        return True, "Delivered"

    with (
        patch("app.api.routes.auth.is_smtp_configured", return_value=True),
        patch("app.api.routes.auth.send_smtp_email", side_effect=fake_send),
    ):
        r_reg = client.post(
            "/api/auth/register",
            json={
                "email": "new.student@realcampus.edu",
                "full_name": "New Student",
                "password": "StrongPassword1!",
                "role": "student",
                "institution_code": "REAL-CAMPUS",
            },
        )
    assert r_reg.status_code == 201, r_reg.text
    data = r_reg.json()
    assert data["email_verification_sent"] == "DELIVERED"
    assert data["user"]["email_verified"] is False
    tok = data["access_token"]

    # Extract signed verification token from emailed link
    assert len(sent) == 1 and "verify_email_token=" in sent[0]["body"]
    m = re.search(r"([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", sent[0]["body"])
    assert m is not None
    verify_tok = m.group(1)

    # Verification token CANNOT be abused as API Bearer auth token
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {verify_tok}"}).status_code == 401

    # Confirm email
    r_ver = client.post("/api/auth/verify-email", json={"token": verify_tok})
    assert r_ver.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    assert me["email_verified"] is True


def test_recruiter_invite_sends_setup_link_email(client: TestClient):
    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "tnp.admin@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {adm_tok}"}

    c_resp = client.post(
        "/api/placement/companies",
        headers=headers,
        json={"name": "RealInviteTech", "industry": "Cloud"},
    )
    assert c_resp.status_code == 201, c_resp.text
    company_id = c_resp.json()["company"]["id"]

    sent: list[dict] = []

    def fake_send(*, to_email: str, subject: str, body_text: str):
        sent.append({"to": to_email, "subject": subject, "body": body_text})
        return True, "Delivered"

    with (
        patch("app.services.placement.company_service.is_smtp_configured", return_value=True),
        patch("app.services.placement.company_service.send_smtp_email", side_effect=fake_send),
    ):
        inv = client.post(
            "/api/placement/recruiters/invite",
            headers=headers,
            json={
                "email": "hr@realinvitetech.example",
                "full_name": "HR Lead",
                "company_id": company_id,
            },
        )
    assert inv.status_code == 201, inv.text
    assert inv.json()["recruiter"]["invitation_email_status"] == "DELIVERED"
    assert len(sent) == 1 and "reset_token=" in sent[0]["body"]


def test_drive_document_supabase_storage_upload_download_delete(client: TestClient, monkeypatch):
    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "tnp.admin@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {adm_tok}"}

    c_resp = client.post(
        "/api/placement/companies",
        headers=headers,
        json={"name": "StorageTestCorp", "industry": "Cloud"},
    )
    assert c_resp.status_code == 201, c_resp.text
    company_id = c_resp.json()["company"]["id"]

    d_resp = client.post(
        "/api/placement/drives",
        headers=headers,
        json={
            "company_id": company_id,
            "title": "Cloud Engineer Storage Test Drive",
            "role_title": "Cloud Engineer",
            "required_skills": ["Python", "SQL", "Docker"],
            "raw_jd_text": "Required Skills: Strong proficiency in Python, SQL, and Docker for cloud systems.",
        },
    )
    assert d_resp.status_code == 201, d_resp.text
    drive_id = d_resp.json()["drive"]["id"]

    monkeypatch.setenv("SUPABASE_URL", "https://demo-proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "sb_secret_test")
    monkeypatch.setenv("SUPABASE_RESUME_BUCKET", "private-resumes")
    get_settings.cache_clear()

    store: dict[str, bytes] = {}

    async def fake_post(self, url, content=None, headers=None):
        store[url] = content
        return httpx.Response(200, json={"Key": url})

    async def fake_get(self, url, headers=None):
        return httpx.Response(200, content=store[url]) if url in store else httpx.Response(404)

    async def fake_delete(self, url, headers=None):
        store.pop(url, None)
        return httpx.Response(200)

    pdf_bytes = b"%PDF-1.4\n%Drive JD\n%%EOF\n"
    with (
        patch.object(httpx.AsyncClient, "post", new=fake_post),
        patch.object(httpx.AsyncClient, "get", new=fake_get),
        patch.object(httpx.AsyncClient, "delete", new=fake_delete),
    ):
        up = client.post(
            f"/api/placement/drives/{drive_id}/documents",
            headers=headers,
            files={"file": ("jd.pdf", pdf_bytes, "application/pdf")},
        )
        assert up.status_code == 201, up.text
        doc = up.json()["document"]
        assert doc["storage_backend"] == "supabase"

        dl = client.get(f"/api/placement/drives/{drive_id}/documents/{doc['id']}/download", headers=headers)
        assert dl.status_code == 200 and dl.content == pdf_bytes

        rm = client.delete(f"/api/placement/drives/{drive_id}/documents/{doc['id']}", headers=headers)
        assert rm.status_code == 200
        assert len(store) == 0

    get_settings.cache_clear()


def test_core_reference_seeding_and_multilanguage_starters(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    try:
        ensure_platform_integrations_seeded(db)
        ensure_question_bank_seeded(db)

        platforms = {p.platform for p in db.query(PlatformIntegration).all()}
        assert {"github", "codeforces", "leetcode", "kaggle", "linkedin"} <= platforms

        problems = db.query(CodingProblem).all()
        assert len(problems) >= 5
        for cp in problems:
            assert set(cp.supported_languages) == {"cpp", "python", "javascript"}
            assert cp.starter_code.get("cpp")
            assert cp.starter_code.get("python")
            assert cp.starter_code.get("javascript")
    finally:
        db.close()


def test_hybrid_gemini_jd_parser_merges_unseen_skills():
    mock_ai = [
        {
            "canonical_name": "GraphQL Federation",
            "category_slug": "backend-apis",
            "original_term": "federated GraphQL",
            "requirement_type": "MANDATORY",
            "minimum_proficiency_level": 3,
            "minimum_proficiency_label": "ADVANCED",
            "extraction_rationale": "Strong experience with federated GraphQL required.",
        }
    ]
    with patch("app.services.gap.jd_parser._optional_gemini_jd_skills", return_value=mock_ai):
        res = extract_requirements_from_jd(
            "Required Skills: Strong proficiency in Python and SQL. Experience building federated GraphQL APIs."
        )
    names = {s["canonical_name"] for s in res["required_skills"]}
    assert "Python" in names
    assert "SQL" in names
    assert "GraphQL Federation" in names
    assert res["extraction_mode"].startswith("HYBRID_GEMINI")
