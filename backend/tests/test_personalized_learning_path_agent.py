import asyncio
import httpx

from app.core.resilience import api_response_cache
from app.models.skill_models import Skill
from app.services.learning.resource_discovery import get_or_verify_resources_for_skills
from tests.conftest import auth_headers_for


def test_resource_live_verification_and_failure_fallback(test_db):
    """Verify real HTTP check logic + graceful UNAVAILABLE marking on HTTP 404 / network error."""
    TestingSessionLocal, _ = test_db
    db_session = TestingSessionLocal()
    try:
        api_response_cache._store.clear()
        fastapi_sk = db_session.query(Skill).filter(Skill.canonical_name == "FastAPI").first()
        assert fastapi_sk is not None

        async def mock_handler(request: httpx.Request) -> httpx.Response:
            if "advanced" in str(request.url):
                return httpx.Response(404, request=request)
            return httpx.Response(200, request=request, text="<html>FastAPI Docs</html>")

        async def _run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as mock_client:
                return await get_or_verify_resources_for_skills(
                    db=db_session,
                    skills=[fastapi_sk],
                    http_client=mock_client,
                    force_recheck=True,
                )

        res_map = asyncio.run(_run())
        resources = res_map[fastapi_sk.id]
        assert len(resources) >= 2
        by_url = {r.url: r for r in resources}
        assert by_url["https://fastapi.tiangolo.com/tutorial/"].is_verified_accessible is True
        assert "200" in (by_url["https://fastapi.tiangolo.com/tutorial/"].verification_note or "")
        assert by_url["https://fastapi.tiangolo.com/advanced/"].is_verified_accessible is False
        assert "404" in (by_url["https://fastapi.tiangolo.com/advanced/"].verification_note or "")
    finally:
        db_session.close()


def test_dynamic_generation_differentiation_progress_and_closed_loop_adaptation(client, monkeypatch):
    """
    Real end-to-end test:
    - Generates distinct paths for different target roles/students
    - Enforces preferences unavailability until set, then adapts weekly schedule
    - Enforces strict completion rules (viewing resource != completed; empty criteria -> 400)
    - Executes full closed-loop adaptation via project submission + passing assessment -> v2/v3 with history preserved
    - Verifies T&P Admin cohort analytics + RBAC + cross-institution isolation
    """
    # Patch verify_resource_url inside resource_discovery for deterministic fast CI execution
    async def fast_verify(url: str, http_client=None):
        return (True, 200, "HTTP 200 verified accessible")

    monkeypatch.setattr("app.services.learning.resource_discovery.verify_resource_url", fast_verify)

    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")

    # 1. Create two distinct JDs (Cloud/Kubernetes/GraphQL vs Frontend TypeScript/React/Next.js)
    jd_cloud = client.post(
        "/api/gap/jobs",
        headers=recruiter_headers,
        json={
            "title": "Cloud Backend Platform Engineer",
            "role_category": "Backend Developer",
            "company_name": "Nimbus Systems",
            "raw_description": (
                "Required Skills: Strong proficiency in Python, FastAPI, Docker, Kubernetes, and GraphQL. "
                "Preferred: Redis."
            ),
        },
    )
    assert jd_cloud.status_code == 201
    jd_cloud_id = jd_cloud.json()["id"]

    jd_fe = client.post(
        "/api/gap/jobs",
        headers=admin_headers,
        json={
            "title": "Frontend UI Engineer",
            "role_category": "Frontend Developer",
            "company_name": "PixelCraft",
            "raw_description": (
                "Required Skills: Strong proficiency in JavaScript, TypeScript, React, Next.js, and Tailwind CSS."
            ),
        },
    )
    assert jd_fe.status_code == 201
    jd_fe_id = jd_fe.json()["id"]

    # Register a second student in NIT-DEMO with a completely different empty skill profile
    reg_meera = client.post(
        "/api/auth/register",
        json={
            "email": "meera.student@nitdemo.edu",
            "password": "DemoPass123!",
            "full_name": "Meera Nair",
            "role": "student",
            "institution_code": "NIT-DEMO",
            "department": "CSE",
            "graduation_year": 2026,
        },
    )
    assert reg_meera.status_code == 201
    meera_headers = auth_headers_for(client, "meera.student@nitdemo.edu")

    # 2. Run Gap Analysis & generate personalized Learning Paths for Aarav (Cloud role) and Meera (Frontend role)
    gap_aarav = client.post(f"/api/gap/analyze/{jd_cloud_id}", headers=aarav_headers).json()
    lp_aarav_resp = client.post(
        "/api/learning/generate",
        headers=aarav_headers,
        json={"gap_analysis_id": gap_aarav["analysis_id"]},
    )
    assert lp_aarav_resp.status_code == 200
    lp_aarav = lp_aarav_resp.json()

    gap_meera = client.post(f"/api/gap/analyze/{jd_fe_id}", headers=meera_headers).json()
    lp_meera_resp = client.post(
        "/api/learning/generate",
        headers=meera_headers,
        json={"gap_analysis_id": gap_meera["analysis_id"]},
    )
    assert lp_meera_resp.status_code == 200
    lp_meera = lp_meera_resp.json()

    # Different students/roles get genuinely different objectives & projects
    aarav_skills = {o["skill_name"] for st in lp_aarav["stages"] for o in st["objectives"]}
    meera_skills = {o["skill_name"] for st in lp_meera["stages"] for o in st["objectives"]}
    assert "Kubernetes" in aarav_skills
    assert "TypeScript" in meera_skills
    assert aarav_skills != meera_skills
    assert lp_aarav["preferences"]["status"] == "UNAVAILABLE"

    # Prerequisite order check in Meera's roadmap: JavaScript -> TypeScript -> React -> Next.js
    ordered_meera = [o["skill_name"] for st in lp_meera["stages"] for o in st["objectives"]]
    if "TypeScript" in ordered_meera and "Next.js" in ordered_meera:
        assert ordered_meera.index("TypeScript") < ordered_meera.index("Next.js")

    # 3. Update student preferences -> weekly schedule adapts cleanly
    pref_resp = client.put(
        "/api/learning/preferences",
        headers=aarav_headers,
        json={
            "weekly_study_hours": 10.0,
            "preferred_format": "OFFICIAL_DOCS",
            "preferred_languages": ["English"],
            "academic_workload_level": "MEDIUM",
            "learning_goals": "Crack backend & cloud engineering interviews",
        },
    )
    assert pref_resp.status_code == 200
    adapted_after_pref = pref_resp.json()["active_path"]
    assert adapted_after_pref["current_version"] == 2
    assert adapted_after_pref["preferences"]["status"] == "CONFIGURED"
    assert adapted_after_pref["weekly_schedule"][0]["capacity_hours"] == 10.0

    # Pick first actionable objective (e.g. Kubernetes or FastAPI or GraphQL)
    all_objs = [o for st in adapted_after_pref["stages"] for o in st["objectives"]]
    target_obj = next(o for o in all_objs if o["status"] == "NOT_STARTED")
    obj_id = target_obj["id"]
    first_resource_id = target_obj["resources"][0]["id"]

    # 4. Strict completion check: viewing a resource NEVER marks an objective COMPLETED
    view_resp = client.post(
        f"/api/learning/objectives/{obj_id}/resource-view",
        headers=aarav_headers,
        json={"resource_id": first_resource_id},
    )
    assert view_resp.status_code == 200

    # Attempting to complete without exercises/evidence/assessment MUST fail (400)
    bad_complete = client.post(
        f"/api/learning/objectives/{obj_id}/complete",
        headers=aarav_headers,
        json={"student_confirmed": True},
    )
    assert bad_complete.status_code == 400

    # Start objective -> complete exercise + hours -> complete objective
    start_resp = client.post(f"/api/learning/objectives/{obj_id}/start", headers=aarav_headers)
    assert start_resp.status_code == 200

    ex_text = target_obj["practical_exercises"][0]
    prog_resp = client.put(
        f"/api/learning/objectives/{obj_id}/progress",
        headers=aarav_headers,
        json={
            "completed_exercises": [ex_text],
            "actual_study_hours_delta": 3.5,
            "evidence_of_improvement": "Built working prototype with pytest checks",
        },
    )
    assert prog_resp.status_code == 200
    assert prog_resp.json()["total_actual_hours"] >= 3.5

    ok_complete = client.post(
        f"/api/learning/objectives/{obj_id}/complete",
        headers=aarav_headers,
        json={"hours_spent": 1.5, "student_confirmed": True},
    )
    assert ok_complete.status_code == 200
    assert ok_complete.json()["overall_progress_pct"] > 0.0

    # 5. Submit capstone project evidence -> triggers Skill Profiling -> Gap Analysis -> Roadmap v3
    proj_rec = ok_complete.json()["project_recommendations"][0]
    proj_submit = client.post(
        f"/api/learning/projects/{proj_rec['id']}/submit",
        headers=aarav_headers,
        json={
            "repository_url": "https://github.com/aarav-demo/cloud-backend-capstone",
            "description": "Implemented containerized FastAPI + Kubernetes + GraphQL service with tests.",
            "hours_spent": 6.0,
        },
    )
    assert proj_submit.status_code == 200, f"proj_submit failed: {proj_submit.status_code} {proj_submit.text}"
    v3_path = proj_submit.json()["learning_path"]
    assert v3_path["current_version"] >= 3

    # 6. Record weak assessment (<70%) -> stays in revision; then record passing assessment (>=70%) -> v4
    remaining_objs = [
        o for st in v3_path["stages"] for o in st["objectives"] if o["status"] != "COMPLETED"
    ]
    if remaining_objs:
        assess_obj = remaining_objs[0]
        fail_assess = client.post(
            f"/api/learning/objectives/{assess_obj['id']}/assess",
            headers=aarav_headers,
            json={"score": 45, "max_score": 100},
        )
        assert fail_assess.status_code == 200
        assert fail_assess.json()["assessment"]["passed"] is False

        # Re-fetch active path & pass assessment on next available objective
        latest_path = fail_assess.json()["learning_path"]
        target_pass = next(
            o for st in latest_path["stages"] for o in st["objectives"] if o["skill_name"] == assess_obj["skill_name"]
        )
        pass_assess = client.post(
            f"/api/learning/objectives/{target_pass['id']}/assess",
            headers=aarav_headers,
            json={"score": 90, "max_score": 100},
        )
        assert pass_assess.status_code == 200
        assert pass_assess.json()["assessment"]["passed"] is True
        final_path = pass_assess.json()["learning_path"]
    else:
        final_path = v3_path

    # 7. Version History preserved across all adaptations
    hist_resp = client.get(f"/api/learning/paths/{final_path['id']}/history", headers=aarav_headers)
    assert hist_resp.status_code == 200
    hist_data = hist_resp.json()
    assert len(hist_data["versions"]) >= 3
    assert len(hist_data["history"]) >= 3

    # 8. Cross-institution isolation & RBAC enforcement
    assert client.get(f"/api/learning/paths/{final_path['id']}/history", headers=priya_headers).status_code == 403
    assert client.post(f"/api/learning/objectives/{obj_id}/start", headers=priya_headers).status_code == 403
    assert client.get("/api/learning/analytics/cohort", headers=aarav_headers).status_code == 403
    assert client.get("/api/learning/analytics/cohort", headers=recruiter_headers).status_code == 403

    # 9. T&P Admin Cohort Learning Analytics
    cohort_resp = client.get("/api/learning/analytics/cohort", headers=admin_headers)
    assert cohort_resp.status_code == 200
    cohort = cohort_resp.json()
    assert cohort["active_learners_count"] >= 1
    assert cohort["submitted_projects_count"] >= 1
    assert len(cohort["student_paths"]) >= 1
