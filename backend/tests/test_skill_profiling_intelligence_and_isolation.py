from app.models.entities import User
from app.models.enums import ProficiencyLevel, SkillEvidenceStatus
from app.models.skill_models import SkillEvidence, StudentSkill
from app.services.skills.dictionaries import normalize_skill_name
from app.services.skills.proficiency import estimate_skill_proficiency
from tests.conftest import auth_headers_for


def test_10_skill_normalization():
    assert normalize_skill_name("JS")[0] == "JavaScript"
    assert normalize_skill_name("CPP")[0] == "C++"
    assert normalize_skill_name("PostgreSQL DB")[0] == "PostgreSQL"
    assert normalize_skill_name("ML")[0] == "Machine Learning"
    assert normalize_skill_name("DSA")[0] == "Data Structures and Algorithms"


def test_13_14_proficiency_estimation_and_insufficient_evidence():
    # Resume keyword alone MUST return INSUFFICIENT_EVIDENCE & STUDENT_PROVIDED
    resume_only = estimate_skill_proficiency(
        "programming-languages",
        [
            {
                "evidence_source": "resume",
                "source_reliability": "LOW",
                "extraction_confidence": 0.9,
                "verification_status": SkillEvidenceStatus.STUDENT_PROVIDED.value,
                "raw_metadata": {},
            }
        ],
    )
    assert resume_only.proficiency_level == ProficiencyLevel.INSUFFICIENT_EVIDENCE.value
    assert resume_only.evidence_status == SkillEvidenceStatus.STUDENT_PROVIDED.value

    # Verified GitHub + documented project + assessment -> EXPERT / VERIFIED
    multi_source = estimate_skill_proficiency(
        "programming-languages",
        [
            {
                "evidence_source": "github",
                "source_reliability": "HIGH",
                "extraction_confidence": 0.92,
                "verification_status": SkillEvidenceStatus.VERIFIED.value,
                "raw_metadata": {"has_documentation": True, "has_tests": True},
            },
            {
                "evidence_source": "project",
                "source_reliability": "MEDIUM",
                "extraction_confidence": 0.85,
                "verification_status": SkillEvidenceStatus.PARTIALLY_SUPPORTED.value,
                "raw_metadata": {"has_live_deployment": True},
            },
            {
                "evidence_source": "assessment",
                "source_reliability": "HIGH",
                "extraction_confidence": 0.95,
                "verification_status": SkillEvidenceStatus.VERIFIED.value,
                "raw_metadata": {"score": 92, "verified_contest_or_assessment": True},
            },
        ],
    )
    assert multi_source.proficiency_level == ProficiencyLevel.EXPERT.value
    assert multi_source.evidence_status == SkillEvidenceStatus.VERIFIED.value


def test_11_12_15_16_duplicate_prevention_evidence_mapping_confirmation_and_correction(client, test_db):
    headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # Add profile with overlapping aliases across manual skills + project
    client.post(
        "/api/skills/profile",
        headers=headers,
        json={
            "manual_skills": {
                "programming_languages": ["JS", "JavaScript", "CPP"],
                "frameworks": ["React"],
                "databases": ["PostgreSQL DB"],
                "development_tools": [],
                "core_cs_subjects": [],
            }
        },
    )
    proj_resp = client.post(
        "/api/skills/projects",
        headers=headers,
        json={
            "title": "E-Commerce API",
            "description": "Built using React, JavaScript, and PostgreSQL",
            "repository_url": "https://github.com/priya/ecom",
            "technologies": ["React", "JS", "PostgreSQL"],
            "student_contribution": "Full backend & schema",
            "has_documentation": True,
            "has_tests": True,
        },
    )
    assert proj_resp.status_code == 201

    ext_resp = client.post("/api/skills/extract", headers=headers, json={})
    assert ext_resp.status_code == 200

    prof = client.get("/api/skills/profile", headers=headers).json()
    js_skills = [s for s in prof["skills"] if s["name"] == "JavaScript"]
    # Duplicate JS / JavaScript collapsed into exactly 1 skill entry
    assert len(js_skills) == 1
    js_id = js_skills[0]["id"]
    assert js_skills[0]["evidence_count"] >= 2  # student_input + project

    # 15. Student confirms React
    react_skill = next(s for s in prof["skills"] if s["name"] == "React")
    conf_resp = client.post(
        f"/api/skills/{react_skill['id']}/confirm",
        headers=headers,
        json={"student_note": "Confirmed primary frontend stack"},
    )
    assert conf_resp.status_code == 200
    assert conf_resp.json()["confirmation_status"] == "CONFIRMED"
    # Confirming does NOT auto-promote to VERIFIED
    assert conf_resp.json()["evidence_status"] != "VERIFIED"

    # 16. Student edits JavaScript proficiency & adds note -> original system evidence preserved
    edit_resp = client.post(
        f"/api/skills/{js_id}/confirm",
        headers=headers,
        json={
            "proficiency_override": "ADVANCED",
            "student_note": "Used across 3 production-style apps",
            "supporting_evidence_description": "Deployed frontend apps",
        },
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["proficiency_level"] == "ADVANCED"
    assert edit_resp.json()["confirmation_status"] == "EDITED"

    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    orig_ev = (
        db.query(SkillEvidence)
        .filter(SkillEvidence.student_skill_id == js_id, SkillEvidence.is_system_original.is_(True))
        .all()
    )
    assert len(orig_ev) >= 2
    db.close()

    # Reject C++ (resume/manual only) -> hidden from active list
    cpp_skill = next(s for s in prof["skills"] if s["name"] == "C++")
    rej = client.post(
        f"/api/skills/{cpp_skill['id']}/reject",
        headers=headers,
        json={"reason": "Not currently practicing C++"},
    )
    assert rej.status_code == 200
    assert rej.json()["confirmation_status"] == "REJECTED"


def test_18_19_20_isolation_reports_and_downstream_agent_integrations(client, test_db):
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")

    # 20. Skill report + PDF + downstream agent payloads for Aarav
    rep = client.get("/api/skills/report", headers=aarav_headers)
    assert rep.status_code == 200
    rep_json = rep.json()
    assert rep_json["report_type"] == "STUDENT_SKILL_PROFILE"
    assert rep_json["summary"]["total_skills"] >= 5

    pdf = client.get("/api/skills/report/pdf", headers=aarav_headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    gap = client.get("/api/skills/integration/gap-analysis", headers=aarav_headers)
    assert gap.status_code == 200
    assert len(gap.json()["skills"]) >= 5

    lp = client.get("/api/skills/integration/learning-path", headers=aarav_headers)
    assert lp.status_code == 200
    assert "target_roles" in lp.json()

    elig = client.get("/api/skills/integration/eligibility-evidence", headers=aarav_headers)
    assert elig.status_code == 200
    assert len(elig.json()["verified_or_supported_skills"]) >= 1

    # Assessment Agent updating DSA evidence
    assess = client.post(
        "/api/skills/integration/assessment-evidence",
        headers=aarav_headers,
        json={"skill": "Data Structures and Algorithms", "score": 91.0, "title": "DSA Mock Test"},
    )
    assert assess.status_code == 200

    # 18 & 19. Isolation: Priya (PEC-DEMO) and T&P Admin (NIT-DEMO) cross-access blocked
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    aarav = db.query(User).filter(User.email == "aarav.student@nitdemo.edu").first()
    aarav_skill = db.query(StudentSkill).filter(StudentSkill.student_id == aarav.id).first()
    priya = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()
    db.close()

    # Priya cannot view or confirm Aarav's skill
    assert client.get(f"/api/skills/{aarav_skill.id}/evidence", headers=priya_headers).status_code == 404
    assert (
        client.post(f"/api/skills/{aarav_skill.id}/confirm", headers=priya_headers, json={}).status_code
        == 404
    )

    # Create a skill for Priya (PEC-DEMO) and confirm NIT-DEMO T&P Admin gets 403 cross-tenant
    client.post("/api/skills/extract", headers=priya_headers, json={})
    priya_prof = client.get("/api/skills/profile", headers=priya_headers).json()
    if priya_prof["skills"]:
        p_skill_id = priya_prof["skills"][0]["id"]
        assert client.get(f"/api/skills/{p_skill_id}/evidence", headers=admin_headers).status_code == 403
