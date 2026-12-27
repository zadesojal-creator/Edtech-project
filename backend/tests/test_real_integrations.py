"""Tests for real integrations replacing hardcoded stubs/defaults."""
from __future__ import annotations

import asyncio
import shutil
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.models.drive_management_models import (
    NotificationDeliveryLog,
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import PlacementDrive
from app.models.entities import Institution, User
from app.services.assessment.code_runner import (
    detect_execution_capability,
    execute_code_submission,
    validate_source_safety,
)
from app.services.credentials.report_service import generate_accreditation_pack
from app.services.placement.notifications import dispatch_notification
from app.services.skills.storage import (
    delete_resume_bytes,
    fetch_resume_bytes,
    store_resume_bytes,
)


def _login(client: TestClient, email: str, password: str = "DemoPass123!") -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_institutions_endpoint_and_live_integration_status(client: TestClient):
    resp = client.get("/api/auth/institutions")
    assert resp.status_code == 200
    insts = resp.json()["institutions"]
    assert isinstance(insts, list) and len(insts) >= 1
    assert all({"id", "code", "name"} <= set(i.keys()) for i in insts)

    stu_tok = _login(client, "aarav.student@nitdemo.edu")
    forbidden = client.get(
        "/api/admin/verification/integrations/live-status",
        headers={"Authorization": f"Bearer {stu_tok}"},
    )
    assert forbidden.status_code == 403

    adm_tok = _login(client, "tnp.admin@nitdemo.edu")
    live = client.get(
        "/api/admin/verification/integrations/live-status",
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert live.status_code == 200
    services = {s["key"]: s for s in live.json()["services"]}
    expected_keys = {
        "database",
        "github",
        "smtp",
        "supabase_storage",
        "code_execution",
        "gemini",
        "adzuna",
        "kaggle",
    }
    assert expected_keys <= set(services.keys())
    assert services["database"]["connected"] is True
    # Ensure no secret token values are leaked in response
    body_text = live.text.lower()
    assert "github_pat_" not in body_text
    assert "smtp_password" not in body_text


def test_smtp_notification_delivery_and_fallback(test_db, monkeypatch):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    try:
        student = db.query(User).filter(User.email == "aarav.student@nitdemo.edu").first()
        assert student is not None

        # 1. Unconfigured SMTP logs honest SKIPPED_NO_PROVIDER
        monkeypatch.setenv("SMTP_HOST", "")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "")
        get_settings.cache_clear()
        n1 = dispatch_notification(
            db,
            institution_id=student.institution_id,
            recipient_user_id=student.id,
            event_type="TEST_NO_SMTP",
            title="No SMTP Test",
            message="Body",
            dedup_key="test:no-smtp:1",
        )
        db.commit()
        email_log1 = (
            db.query(NotificationDeliveryLog)
            .filter(NotificationDeliveryLog.notification_id == n1.id, NotificationDeliveryLog.channel == "EMAIL")
            .first()
        )
        assert email_log1 is not None and email_log1.status == "SKIPPED_NO_PROVIDER"

        # 2. Configured SMTP actually calls smtplib.SMTP and logs DELIVERED
        monkeypatch.setenv("SMTP_HOST", "smtp.example.org")
        monkeypatch.setenv("SMTP_PORT", "587")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@example.org")
        monkeypatch.setenv("SMTP_USERNAME", "user")
        monkeypatch.setenv("SMTP_PASSWORD", "pass")
        monkeypatch.setenv("SMTP_USE_TLS", "true")
        monkeypatch.setenv("SMTP_USE_SSL", "false")
        get_settings.cache_clear()

        mock_server = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_server
        mock_ctx.__exit__.return_value = False

        with patch("app.services.placement.notifications.smtplib.SMTP", return_value=mock_ctx):
            n2 = dispatch_notification(
                db,
                institution_id=student.institution_id,
                recipient_user_id=student.id,
                event_type="TEST_REAL_SMTP",
                title="Real SMTP Test",
                message="Hello from real SMTP",
                dedup_key="test:real-smtp:1",
            )
            db.commit()

        assert mock_server.send_message.called
        email_log2 = (
            db.query(NotificationDeliveryLog)
            .filter(NotificationDeliveryLog.notification_id == n2.id, NotificationDeliveryLog.channel == "EMAIL")
            .first()
        )
        assert email_log2 is not None and email_log2.status == "DELIVERED"
    finally:
        get_settings.cache_clear()
        db.close()


def test_supabase_storage_adapter_and_fallback(monkeypatch):
    payload = b"%PDF-1.4 fake resume content"

    # Unconfigured -> database fallback
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "")
    get_settings.cache_clear()
    backend, obj_key, db_bytes = asyncio.run(
        store_resume_bytes(
            institution_id="inst-1",
            student_id="stu-1",
            file_extension=".pdf",
            mime_type="application/pdf",
            file_bytes=payload,
        )
    )
    assert backend == "database"
    assert obj_key is None
    assert db_bytes == payload

    # Configured -> calls Supabase Storage REST API
    monkeypatch.setenv("SUPABASE_URL", "https://demo-proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service-key-test")
    monkeypatch.setenv("SUPABASE_RESUME_BUCKET", "private-resumes")
    get_settings.cache_clear()

    saved_objects: dict[str, bytes] = {}

    async def fake_post(self, url, content=None, headers=None):
        saved_objects[url] = content
        return httpx.Response(200, json={"Key": url})

    async def fake_get(self, url, headers=None):
        if url in saved_objects:
            return httpx.Response(200, content=saved_objects[url])
        return httpx.Response(404)

    async def fake_delete(self, url, headers=None):
        saved_objects.pop(url, None)
        return httpx.Response(200, json={"message": "Deleted"})

    with (
        patch.object(httpx.AsyncClient, "post", new=fake_post),
        patch.object(httpx.AsyncClient, "get", new=fake_get),
        patch.object(httpx.AsyncClient, "delete", new=fake_delete),
    ):
        backend2, obj_key2, db_bytes2 = asyncio.run(
            store_resume_bytes(
                institution_id="inst-1",
                student_id="stu-1",
                file_extension=".pdf",
                mime_type="application/pdf",
                file_bytes=payload,
            )
        )
        assert backend2 == "supabase"
        assert obj_key2 is not None
        assert db_bytes2 is None

        fetched = asyncio.run(
            fetch_resume_bytes(
                storage_backend="supabase",
                storage_object_key=obj_key2,
                db_file_bytes=None,
            )
        )
        assert fetched == payload

        deleted = asyncio.run(
            delete_resume_bytes(storage_backend="supabase", storage_object_key=obj_key2)
        )
        assert deleted is True
        assert len(saved_objects) == 0

    get_settings.cache_clear()


def test_accreditation_pack_computes_real_ctc(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    try:
        inst = db.query(Institution).filter(Institution.code == "NIT-DEMO").first()
        admin = db.query(User).filter(User.email == "tnp.admin@nitdemo.edu").first()
        student = db.query(User).filter(User.email == "aarav.student@nitdemo.edu").first()
        assert inst and admin and student

        drive = PlacementDrive(
            institution_id=inst.id,
            title="Real CTC Test Drive",
            company_name="Acme Real CTC",
            role_title="Backend Engineer",
            drive_status="OPEN",
            created_by_user_id=admin.id,
        )
        db.add(drive)
        db.flush()
        app_row = StudentApplication(
            institution_id=inst.id,
            drive_id=drive.id,
            student_id=student.id,
            status="OFFER_ACCEPTED",
        )
        db.add(app_row)
        db.flush()
        offer = PlacementOffer(
            institution_id=inst.id,
            application_id=app_row.id,
            drive_id=drive.id,
            student_id=student.id,
            company_name="Acme Real CTC",
            role_title="Backend Engineer",
            compensation_details="18.5 LPA",
            offer_status="ACCEPTED",
        )
        db.add(offer)
        db.commit()

        pack = generate_accreditation_pack(
            db,
            admin=admin,
            framework="NAAC",
            academic_year="2026-27",
            include_synthetic_demo=True,
        )
        c5 = next(c for c in pack.criteria_json if c["code"] == "NAAC-C5")
        assert c5["metrics"]["ctc_sample_size"] >= 1
        assert isinstance(c5["metrics"]["median_ctc"], (int, float))
        assert c5["metrics"]["highest_ctc"] >= 18.5
        assert pack.summary_metrics_json["ctc_sample_size"] >= 1
    finally:
        db.close()


def test_multilanguage_code_runner_and_safety():
    cap = detect_execution_capability()
    assert cap["operational"] is True
    assert "python" in cap["languages"]

    # Safety filters block dangerous Python & JS code
    assert validate_source_safety("import os\nprint(os.listdir())", "python") is not None
    assert validate_source_safety("const cp = require('child_process');", "javascript") is not None

    cases = [
        {"id": "tc1", "is_sample": True, "input_data": "3 4\n", "expected_output": "7\n"},
        {"id": "tc2", "is_sample": False, "input_data": "10 25\n", "expected_output": "35\n"},
    ]

    py_res = asyncio.run(
        execute_code_submission(
            source_code="import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n",
            language="python",
            test_cases=cases,
        )
    )
    assert py_res.status == "PASSED"
    assert py_res.passed_count == 2
    assert py_res.execution_environment == "ISOLATED_SUBPROCESS_PYTHON3"

    if shutil.which("node"):
        js_res = asyncio.run(
            execute_code_submission(
                source_code=(
                    "process.stdin.setEncoding('utf8');"
                    "let b='';"
                    "process.stdin.on('data', c => b += c);"
                    "process.stdin.on('end', () => {"
                    "  const [x, y] = b.trim().split(/\\s+/).map(Number);"
                    "  console.log(x + y);"
                    "});"
                ),
                language="javascript",
                test_cases=cases,
            )
        )
        assert js_res.status == "PASSED"
        assert js_res.passed_count == 2
        assert js_res.execution_environment == "ISOLATED_SUBPROCESS_NODEJS"
