"""Tests for optional AI Question Bank draft generation + manual review/edit/save."""
from __future__ import annotations

import json
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core.config import get_settings


def test_ai_question_generation_rbac_and_edit_save_flow(client: TestClient, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    get_settings.cache_clear()
    # Student is blocked (403)
    stu_tok = client.post(
        "/api/auth/login",
        json={"email": "aarav.student@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    r_forbid = client.post(
        "/api/assessments/question-bank/generate-ai",
        headers={"Authorization": f"Bearer {stu_tok}"},
        json={"topic": "SQL Joins", "difficulty": "MEDIUM", "level": "Campus Placement"},
    )
    assert r_forbid.status_code == 403

    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "tnp.admin@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    adm_headers = {"Authorization": f"Bearer {adm_tok}"}

    fake_ai_json = json.dumps(
        {
            "question_text": "Which SQL join returns all rows from the left table and matched rows from the right table?",
            "options": ["INNER JOIN", "LEFT OUTER JOIN", "CROSS JOIN", "SELF JOIN"],
            "correct_option_index": 1,
            "explanation": "LEFT OUTER JOIN preserves every row from the left table and pads unmatched right columns with NULL.",
            "skill_names": ["SQL", "Databases"],
        }
    )
    fake_gemini_resp = httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": fake_ai_json}]}}]},
    )

    with patch("app.services.assessment.question_bank.httpx.post", return_value=fake_gemini_resp):
        r_gen = client.post(
            "/api/assessments/question-bank/generate-ai",
            headers=adm_headers,
            json={
                "question_type": "SKILL_MCQ",
                "section_name": "Databases",
                "topic": "SQL Joins",
                "difficulty": "MEDIUM",
                "level": "Campus Placement",
                "skill_names": ["SQL"],
            },
        )
    assert r_gen.status_code == 200, r_gen.text
    draft = r_gen.json()["draft"]
    assert draft["validation_status"] == "NEEDS_REVIEW"
    assert len(draft["options"]) == 4
    assert draft["correct_option_index"] == 1

    # Confirm draft was NOT auto-saved yet
    before = client.get("/api/assessments/question-bank?section_name=Databases", headers=adm_headers).json()["questions"]
    assert not any(q["question_text"] == draft["question_text"] for q in before)

    # Admin manually edits option D and saves
    edited_options = list(draft["options"])
    edited_options[3] = "FULL SELF JOIN"
    r_save = client.post(
        "/api/assessments/question-bank",
        headers=adm_headers,
        json={
            "question_text": draft["question_text"],
            "question_type": draft["question_type"],
            "section_name": draft["section_name"],
            "topic": draft["topic"],
            "difficulty": draft["difficulty"],
            "options": edited_options,
            "correct_option_index": draft["correct_option_index"],
            "explanation": draft["explanation"],
            "skill_names": draft["skill_names"],
        },
    )
    assert r_save.status_code == 201, r_save.text

    after = client.get("/api/assessments/question-bank?section_name=Databases", headers=adm_headers).json()["questions"]
    saved = next(q for q in after if q["question_text"] == draft["question_text"])
    assert saved["options"][3] == "FULL SELF JOIN"


def test_ai_question_generation_honest_error_when_unconfigured(client: TestClient, monkeypatch):
    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "tnp.admin@nitdemo.edu", "password": "DemoPass123!"},
    ).json()["access_token"]
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    try:
        r = client.post(
            "/api/assessments/question-bank/generate-ai",
            headers={"Authorization": f"Bearer {adm_tok}"},
            json={"topic": "Graphs", "difficulty": "HARD", "level": "Advanced"},
        )
        assert r.status_code == 503
        assert "GEMINI_API_KEY" in r.json()["detail"]
    finally:
        get_settings.cache_clear()
