"""Tests for Forgot/Reset Password flow and Structured Logging / Auth Audit system."""
from __future__ import annotations

import re
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.logging_config import get_recent_runtime_logs, redact_mapping, sanitize_log_text
from app.models.governance_models import GovernanceAuditEvent


def test_log_redaction_and_injection_sanitization():
    dirty = "login\r\nFAKE_LOG_ENTRY\x00user"
    cleaned = sanitize_log_text(dirty)
    assert "\n" not in cleaned and "\r" not in cleaned and "\x00" not in cleaned

    redacted = redact_mapping(
        {
            "email": "a@example.com",
            "password": "SuperSecretPassword!",
            "reset_token": "jwt.secret.token",
            "nested": {"api_key": "k-123", "ok": "visible"},
        }
    )
    assert redacted["email"] == "a@example.com"
    assert redacted["password"] == "[REDACTED]"
    assert redacted["reset_token"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["nested"]["ok"] == "visible"


def test_forgot_reset_password_single_use_and_anti_enumeration(client: TestClient, test_db, monkeypatch):
    # 1. Unknown email gets generic response (no account enumeration)
    sent_emails: list[dict] = []

    def fake_send_email(*, to_email: str, subject: str, body_text: str):
        sent_emails.append({"to": to_email, "subject": subject, "body": body_text})
        return True, "Mock delivered"

    with (
        patch("app.api.routes.auth.is_smtp_configured", return_value=True),
        patch("app.api.routes.auth.send_smtp_email", side_effect=fake_send_email),
    ):
        r_unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@unknown.edu"})
        assert r_unknown.status_code == 200
        assert r_unknown.json()["email_delivery"] == "SUPPRESSED"
        assert len(sent_emails) == 0

        # 2. Real user receives reset link & token
        r_req = client.post("/api/auth/forgot-password", json={"email": "aarav.student@nitdemo.edu"})
        assert r_req.status_code == 200
        assert r_req.json()["message"] == r_unknown.json()["message"]
        assert r_req.json()["email_delivery"] == "DELIVERED"
        assert len(sent_emails) == 1
        assert "reset_token=" in sent_emails[0]["body"]

        # Extract token from email body
        m = re.search(r"([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", sent_emails[0]["body"])
        assert m is not None
        reset_token = m.group(1)

        # 3. Reset token CANNOT be used as an API Bearer access token
        r_abuse = client.get("/api/auth/me", headers={"Authorization": f"Bearer {reset_token}"})
        assert r_abuse.status_code == 401

        # 4. Reset password succeeds with valid token
        r_reset = client.post(
            "/api/auth/reset-password",
            json={"token": reset_token, "new_password": "NewStrongPass2026!"},
        )
        assert r_reset.status_code == 200

        # 5. Reusing the exact same reset token MUST fail (single-use hash binding)
        r_reuse = client.post(
            "/api/auth/reset-password",
            json={"token": reset_token, "new_password": "AnotherPassword99!"},
        )
        assert r_reuse.status_code == 400

    # 6. Old password fails, new password succeeds
    r_old = client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "DemoPass123!"},
    )
    assert r_old.status_code == 401

    r_new = client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "NewStrongPass2026!"},
    )
    assert r_new.status_code == 200

    # 7. Verify tamper-evident governance audit chain recorded all auth events
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    try:
        actions = {
            e.action
            for e in db.query(GovernanceAuditEvent)
            .filter(GovernanceAuditEvent.source_module == "AUTH")
            .all()
        }
        assert "AUTH_PASSWORD_RESET_REQUESTED" in actions
        assert "AUTH_PASSWORD_RESET_COMPLETED" in actions
        assert "AUTH_PASSWORD_RESET_FAILED" in actions
        assert "AUTH_LOGIN_FAILED" in actions
        assert "AUTH_LOGIN_SUCCESS" in actions
    finally:
        db.close()


def test_request_id_header_and_admin_runtime_logs_rbac(client: TestClient):
    # Custom X-Request-ID is propagated cleanly
    r_health = client.get("/api/health", headers={"X-Request-ID": "req-test-12345"})
    assert r_health.status_code == 200
    assert r_health.headers.get("X-Request-ID") == "req-test-12345"

    # Trigger a failed login so WARNING event is guaranteed in ring buffer
    client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "WrongPassword999"},
    )

    # Student cannot read runtime logs (403)
    stu_tok = client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    r_forbid = client.get(
        "/api/admin/verification/logs/runtime",
        headers={"Authorization": f"Bearer {stu_tok}"},
    )
    assert r_forbid.status_code == 403

    # T&P Admin CAN read runtime logs with filters & zero leaked passwords
    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "tnp.admin@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    r_logs = client.get(
        "/api/admin/verification/logs/runtime?level=WARNING&limit=50",
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert r_logs.status_code == 200
    data = r_logs.json()
    assert data["count"] >= 1
    assert any(l.get("event") == "auth_login_failed" for l in data["logs"])
    assert "WrongPassword999" not in r_logs.text
    assert "DemoPass123!" not in r_logs.text
    assert len(get_recent_runtime_logs(limit=10)) >= 1
