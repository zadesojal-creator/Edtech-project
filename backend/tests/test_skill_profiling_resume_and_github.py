from io import BytesIO
import base64
import json
import docx
import httpx
import pytest
from reportlab.pdfgen import canvas

from app.models.entities import User
from app.services.skills.github_analyzer import analyze_github_profile_for_skills
from app.services.skills.resume_parser import (
    ResumeValidationError,
    parse_resume_document,
)
from tests.conftest import auth_headers_for, build_mock_client


def _make_sample_pdf_bytes(lines: list[str]) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf)
    y = 780
    for line in lines:
        c.drawString(50, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


def _make_sample_docx_bytes(lines: list[str]) -> bytes:
    d = docx.Document()
    for line in lines:
        d.add_paragraph(line)
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_1_student_profile_creation_and_17_completeness(client):
    headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    resp = client.post(
        "/api/skills/profile",
        headers=headers,
        json={
            "professional_summary": "Backend developer specializing in Python and SQL systems.",
            "target_roles": ["Backend Engineer"],
            "areas_of_specialization": ["Distributed APIs"],
            "manual_skills": {
                "programming_languages": ["Python", "SQL"],
                "frameworks": ["FastAPI"],
                "databases": ["PostgreSQL"],
                "development_tools": ["Git"],
                "core_cs_subjects": ["DBMS", "Data Structures and Algorithms"],
            },
            "certifications": [{"name": "PostgreSQL Fundamentals"}],
            "academic_details": {
                "college_name": "Partner Engineering College",
                "department": "Information Technology",
                "current_academic_year": 4,
                "graduation_year": 2026,
                "cgpa": 8.9,
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["academic_details"]["cgpa"] == 8.9
    comp = client.get("/api/skills/completeness", headers=headers).json()
    # Basic (15) + Academic (15) + Skills (15) + Certs (10) + Targets (5) = 60% (missing Resume 15, Projects 15, External 10)
    assert comp["completeness_percentage"] == 60.0
    missing_keys = {m["key"] for m in comp["missing_sections"]}
    assert "resume" in missing_keys
    assert "projects" in missing_keys


def test_2_3_4_5_6_resume_upload_validation_pdf_and_docx_parsing(client):
    headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # 3. Invalid extension & forged PDF magic bytes rejected
    bad_ext = client.post(
        "/api/skills/resume/upload",
        headers=headers,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    forged_pdf = client.post(
        "/api/skills/resume/upload",
        headers=headers,
        files={"file": ("fake.pdf", b"NOT A REAL PDF HEADER", "application/pdf")},
    )
    assert forged_pdf.status_code == 400

    # 4. Real PDF parsing + 6. Resume skill extraction
    pdf_bytes = _make_sample_pdf_bytes(
        [
            "Priya Nair",
            "Education",
            "B.Tech Information Technology, CGPA: 8.9/10, 2026",
            "Technical Skills",
            "Python, JS, CPP, FastAPI, PostgreSQL DB, DSA",
            "Projects",
            "Inventory Tracker | Built with React, Flask and MySQL",
        ]
    )
    pdf_resp = client.post(
        "/api/skills/resume/upload",
        headers=headers,
        files={"file": ("priya_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_resp.status_code == 201
    pdf_data = pdf_resp.json()["parsed_payload"]
    extracted_names = {s["skill"] for s in pdf_data["skills"]}
    assert {"Python", "JavaScript", "C++", "FastAPI", "PostgreSQL", "Data Structures and Algorithms"}.issubset(
        extracted_names
    )
    # Resume skills MUST be STUDENT_PROVIDED (never VERIFIED)
    assert all(s["evidence_status"] == "STUDENT_PROVIDED" for s in pdf_data["skills"])
    assert pdf_data["student_info"]["cgpa"] == 8.9
    assert len(pdf_data["projects"]) >= 1

    # 5. Real DOCX parsing
    docx_bytes = _make_sample_docx_bytes(
        [
            "Priya Nair",
            "Skills",
            "TypeScript, Docker, Machine Learning, Pandas",
            "Certifications",
            "AWS Cloud Practitioner",
        ]
    )
    docx_parsed = parse_resume_document(
        "priya.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        docx_bytes,
    )
    docx_skills = {s["skill"] for s in docx_parsed["skills"]}
    assert {"TypeScript", "Docker", "Machine Learning", "Pandas"}.issubset(docx_skills)


@pytest.mark.asyncio
async def test_7_8_9_github_integration_languages_and_project_classification(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    student = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()

    def _gh_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/repos"):
            return httpx.Response(
                200,
                json=[
                    {
                        "name": "ml-churn-predictor",
                        "fork": False,
                        "private": False,
                        "language": "Python",
                        "topics": ["machine-learning", "fastapi"],
                        "description": "Customer churn ML pipeline using Scikit-learn and FastAPI",
                        "html_url": "https://github.com/priya-dev/ml-churn-predictor",
                        "stargazers_count": 3,
                        "forks_count": 1,
                        "license": {"spdx_id": "MIT"},
                        "created_at": "2026-01-01T00:00:00Z",
                        "pushed_at": "2026-11-20T00:00:00Z",
                    }
                ],
            )
        if path.endswith("/languages"):
            return httpx.Response(200, json={"Python": 42000, "TypeScript": 12000})
        if path.endswith("/contents"):
            return httpx.Response(
                200,
                json=[{"name": "README.md"}, {"name": "requirements.txt"}, {"name": "tests"}],
            )
        if path.endswith("/contents/requirements.txt"):
            reqs = "fastapi==0.115.0\nscikit-learn==1.5.2\npandas==2.2.2\n"
            return httpx.Response(200, json={"content": base64.b64encode(reqs.encode()).decode()})
        if path.endswith("/readme"):
            rm = "# ML Churn Predictor\nBuilt with FastAPI, Scikit-learn, and Pandas."
            return httpx.Response(200, json={"content": base64.b64encode(rm.encode()).decode()})
        return httpx.Response(404)

    mock_client = build_mock_client(_gh_handler)
    async with mock_client:
        res = await analyze_github_profile_for_skills(db, student, "priya-dev", mock_client)

    assert res["repositories_analyzed"] == 1
    assert res["aggregate_languages_bytes"]["Python"] == 42000
    assert res["aggregate_languages_bytes"]["TypeScript"] == 12000
    repo = res["repositories"][0]
    assert repo["project_category"] == "Machine Learning"
    assert {"Python", "TypeScript", "FastAPI", "Scikit-learn", "Pandas"}.issubset(
        set(repo["detected_technologies"])
    )
    db.close()


@pytest.mark.asyncio
async def test_21_22_github_api_error_and_timeout_handling(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    student = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()

    def _timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated timeout", request=request)

    async with build_mock_client(_timeout_handler) as c_timeout:
        with pytest.raises(RuntimeError):
            await analyze_github_profile_for_skills(db, student, "timeout-gh", c_timeout)

    def _err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal GitHub error")

    async with build_mock_client(_err_handler) as c_err:
        with pytest.raises(RuntimeError):
            await analyze_github_profile_for_skills(db, student, "err-gh", c_err)

    db.close()
