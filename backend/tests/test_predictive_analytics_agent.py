from datetime import datetime, timedelta, timezone
import uuid

from app.core.security import hash_password
from app.models.analytics_models import AnalyticsDatasetSnapshot
from app.models.assessment_models import AssessmentAttempt
from app.models.drive_management_models import (
    PlacementOffer,
    StudentApplication,
)
from app.models.eligibility_models import PlacementDrive
from app.models.entities import User
from app.models.learning_models import LearningPath
from app.models.skill_models import (
    Skill,
    SkillCategory,
    StudentAcademicDetail,
    StudentProfile,
    StudentSkill,
)
from app.models.tnp_models import MockDriveCampaign, TnpAdminActivityLog
from tests.conftest import auth_headers_for


def test_predictive_analytics_rbac_insufficient_data_and_full_ml_lifecycle(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")

    # 1. Auth & RBAC enforcement
    assert client.get("/api/analytics/overview").status_code == 401
    assert client.get("/api/analytics/overview", headers=aarav_headers).status_code == 403
    assert client.get("/api/analytics/overview", headers=recruiter_headers).status_code == 403
    assert client.post("/api/analytics/models/train", json={}, headers=recruiter_headers).status_code == 403
    assert client.get("/api/analytics/predictions", headers=recruiter_headers).status_code == 403
    # Cross-tenant student isolation
    assert client.get("/api/analytics/students/user-student-2/prediction", headers=admin_headers).status_code == 403

    # 2. Honest INSUFFICIENT_DATA checks on default demo DB (synthetic demo excluded by default)
    dq_empty = client.get("/api/analytics/data-quality", headers=admin_headers)
    assert dq_empty.status_code == 200
    assert dq_empty.json()["excluded_synthetic_demo_students"] >= 1
    assert dq_empty.json()["modeling_population"]["status"] == "INSUFFICIENT_DATA"

    train_refused = client.post("/api/analytics/models/train", json={}, headers=admin_headers)
    assert train_refused.status_code == 200
    assert train_refused.json()["status"] == "INSUFFICIENT_DATA"
    assert train_refused.json()["model_version"] is None

    # Prediction generation strictly blocked without APPROVED model
    pred_blocked = client.post("/api/analytics/predictions/generate", json={}, headers=admin_headers)
    assert pred_blocked.status_code == 400

    # Demand forecast (< 6 monthly periods) returns INSUFFICIENT_DATA
    demand_empty = client.get("/api/analytics/demand-forecasts", headers=admin_headers)
    assert demand_empty.status_code == 200
    assert demand_empty.json()["latest"]["status"] == "INSUFFICIENT_DATA"

    # 3. Seed realistic multi-cycle historical non-demo population directly into isolated test DB
    base_cutoff = datetime(2025, 11, 15, 0, 0, 0, tzinfo=timezone.utc)
    pre_ts = base_cutoff - timedelta(days=10)
    post_ts = base_cutoff + timedelta(days=20)
    pw_hash = hash_password("StudentPass123!")

    with TestingSessionLocal() as db:
        tnp_admin = db.query(User).filter(User.email == "tnp.admin@nitdemo.edu").first()
        assert tnp_admin is not None
        inst_id = tnp_admin.institution_id

        # Mock campaign that must NEVER pollute real placement counts
        db.add(
            MockDriveCampaign(
                institution_id=inst_id,
                title="Mock Campus Practice 2025",
                target_role="Software Engineer",
                is_mock=True,
                status="COMPLETED",
            )
        )

        # Skill lookup
        py_skill = db.query(Skill).filter(Skill.canonical_name == "Python").first()
        if py_skill is None:
            cat = db.query(SkillCategory).first()
            if cat is None:
                cat = SkillCategory(name="Programming", slug="programming")
                db.add(cat)
                db.flush()
            py_skill = Skill(canonical_name="Python", slug="python-pred", category_id=cat.id, aliases=["py"])
            db.add(py_skill)
            db.flush()

        # 6 monthly historical completed drives (2025-07 .. 2025-12) + 1 open drive
        drive_months = [
            datetime(2025, 7, 10, tzinfo=timezone.utc),
            datetime(2025, 8, 10, tzinfo=timezone.utc),
            datetime(2025, 9, 10, tzinfo=timezone.utc),
            datetime(2025, 10, 10, tzinfo=timezone.utc),
            datetime(2025, 11, 5, tzinfo=timezone.utc),
            datetime(2025, 12, 10, tzinfo=timezone.utc),
        ]
        completed_drives = []
        for idx, dt in enumerate(drive_months):
            drv = PlacementDrive(
                institution_id=inst_id,
                title=f"Cloud Corp Drive {idx + 1}",
                company_name=f"CloudCorp {idx % 3}",
                role_title="Backend Engineer",
                description="Backend drive",
                drive_status="COMPLETED",
                openings_count=5,
                application_deadline=dt + timedelta(days=15),
                created_at=dt,
                updated_at=dt + timedelta(days=20),
            )
            db.add(drv)
            completed_drives.append((drv, dt))

        open_drive = PlacementDrive(
            institution_id=inst_id,
            title="Active Spring Drive 2026",
            company_name="SpringTech",
            role_title="SDE-1",
            description="Open cycle",
            drive_status="APPLICATION_OPEN",
            openings_count=4,
            application_deadline=datetime(2026, 3, 1, tzinfo=timezone.utc),
            created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
        )
        db.add(open_drive)
        db.flush()

        # 29 real non-demo students:
        #   0..13  -> placed in completed drives (14 positive; student 0 gets 2 offers!)
        #   14..25 -> settled unplaced in completed drives (12 negative)
        #   26..27 -> active open drive applicants ONLY (2 censored)
        #   28     -> withdrawn-only application (excluded!)
        leak_student_id = None
        low_coverage_student_id = None

        for i in range(29):
            is_pos = i < 14
            stu = User(
                id=str(uuid.uuid4()),
                institution_id=inst_id,
                email=f"real.stu{i}@nitdemo.edu",
                full_name=f"Real Student {i}",
                password_hash=pw_hash,
                role="student",
                student_roll_no=f"NIT26-{100 + i}",
                department="CSE" if i % 2 == 0 else "ECE",
                graduation_year=2025 if i < 20 else 2026,
                is_synthetic_demo=False,
                is_active=True,
            )
            db.add(stu)
            db.flush()

            if i == 14:
                leak_student_id = stu.id
            if i == 25:
                low_coverage_student_id = stu.id

            # Leave missing CGPA on students 2, 15, 25; very sparse profile on student 25
            cgpa_val = None if i in {2, 15, 25} else (8.6 if is_pos else 6.1)
            if i != 25:
                db.add(
                    StudentAcademicDetail(
                        institution_id=inst_id,
                        student_id=stu.id,
                        college_name="NIT Demo",
                        department=stu.department,
                        graduation_year=stu.graduation_year,
                        cgpa=cgpa_val,
                        cgpa_scale=10.0,
                        active_backlogs=0 if is_pos else 1,
                        updated_at=pre_ts,
                    )
                )
                db.add(
                    StudentProfile(
                        institution_id=inst_id,
                        student_id=stu.id,
                        completeness_percentage=85.0 if is_pos else 38.0,
                        is_synthetic_demo=False,
                        created_at=pre_ts,
                        updated_at=pre_ts,
                    )
                )
                db.add(
                    AssessmentAttempt(
                        institution_id=inst_id,
                        student_id=stu.id,
                        assessment_type="CODING",
                        title="Pre-cutoff Coding Test",
                        difficulty_rationale="Standard pre-cutoff diagnostic",
                        status="SUBMITTED",
                        total_score=82.0 if is_pos else 35.0,
                        max_score=100.0,
                        percentage=82.0 if is_pos else 35.0,
                        started_at=pre_ts,
                        expires_at=pre_ts + timedelta(minutes=35),
                        submitted_at=pre_ts,
                    )
                )
                db.add(
                    AssessmentAttempt(
                        institution_id=inst_id,
                        student_id=stu.id,
                        assessment_type="APTITUDE",
                        title="Pre-cutoff Aptitude Test",
                        difficulty_rationale="Standard pre-cutoff diagnostic",
                        status="SUBMITTED",
                        total_score=80.0 if is_pos else 42.0,
                        max_score=100.0,
                        percentage=80.0 if is_pos else 42.0,
                        started_at=pre_ts,
                        expires_at=pre_ts + timedelta(minutes=35),
                        submitted_at=pre_ts,
                    )
                )
                if is_pos:
                    db.add(
                        StudentSkill(
                            institution_id=inst_id,
                            student_id=stu.id,
                            skill_id=py_skill.id,
                            category_id=py_skill.category_id,
                            proficiency_level="ADVANCED",
                            evidence_status="VERIFIED",
                            confirmation_status="CONFIRMED",
                            evidence_count=2,
                            is_active=True,
                            is_synthetic_demo=False,
                            last_extracted_at=pre_ts,
                            updated_at=pre_ts,
                        )
                    )
                    db.add(
                        LearningPath(
                            institution_id=inst_id,
                            student_id=stu.id,
                            target_role="Backend Engineer",
                            overall_progress_pct=88.0,
                            created_at=pre_ts,
                            updated_at=pre_ts,
                        )
                    )
                else:
                    db.add(
                        LearningPath(
                            institution_id=inst_id,
                            student_id=stu.id,
                            target_role="Backend Engineer",
                            overall_progress_pct=20.0,
                            created_at=pre_ts,
                            updated_at=pre_ts,
                        )
                    )

            # Inject a post-cutoff 99% interview for leak_student_id -> MUST NOT leak into cutoff snapshot!
            if i == 14:
                db.add(
                    AssessmentAttempt(
                        institution_id=inst_id,
                        student_id=stu.id,
                        assessment_type="INTERVIEW",
                        title="Post-Cutoff Interview",
                        difficulty_rationale="Post-cutoff evaluation",
                        status="SUBMITTED",
                        total_score=9.9,
                        max_score=10.0,
                        percentage=99.0,
                        started_at=post_ts,
                        expires_at=post_ts + timedelta(minutes=35),
                        submitted_at=post_ts,
                    )
                )

            if i < 26:
                drv, drv_dt = completed_drives[i % len(completed_drives)]
                app = StudentApplication(
                    institution_id=inst_id,
                    drive_id=drv.id,
                    student_id=stu.id,
                    status="OFFER_ACCEPTED" if is_pos else "REJECTED",
                    applied_at=min(pre_ts, drv_dt),
                    updated_at=post_ts,
                )
                db.add(app)
                db.flush()
                if is_pos:
                    db.add(
                        PlacementOffer(
                            institution_id=inst_id,
                            application_id=app.id,
                            drive_id=drv.id,
                            student_id=stu.id,
                            company_name=drv.company_name,
                            role_title=drv.role_title,
                            offer_status="ACCEPTED",
                            offer_date=drv_dt + timedelta(days=5),
                            created_at=drv_dt + timedelta(days=5),
                        )
                    )
                if i == 0:
                    # Second offer on student 0 -> must deduplicate to 1 placed student!
                    drv2, drv2_dt = completed_drives[1]
                    app2 = StudentApplication(
                        institution_id=inst_id,
                        drive_id=drv2.id,
                        student_id=stu.id,
                        status="OFFER_RELEASED",
                        applied_at=min(pre_ts, drv2_dt),
                        updated_at=post_ts,
                    )
                    db.add(app2)
                    db.flush()
                    db.add(
                        PlacementOffer(
                            institution_id=inst_id,
                            application_id=app2.id,
                            drive_id=drv2.id,
                            student_id=stu.id,
                            company_name=drv2.company_name,
                            role_title=drv2.role_title,
                            offer_status="RELEASED",
                            offer_date=drv2_dt + timedelta(days=6),
                            created_at=drv2_dt + timedelta(days=6),
                        )
                    )
            elif i in {26, 27}:
                db.add(
                    StudentApplication(
                        institution_id=inst_id,
                        drive_id=open_drive.id,
                        student_id=stu.id,
                        status="APPLIED",
                        applied_at=pre_ts,
                    )
                )
            else:
                db.add(
                    StudentApplication(
                        institution_id=inst_id,
                        drive_id=completed_drives[0][0].id,
                        student_id=stu.id,
                        status="WITHDRAWN",
                        applied_at=pre_ts,
                        withdrawn_at=pre_ts + timedelta(days=1),
                    )
                )

        db.commit()

    # 4. Verify Data Quality Diagnostics & Anti-Double-Counting EDA
    dq = client.get("/api/analytics/data-quality", headers=admin_headers).json()
    assert dq["modeling_population"]["settled_labeled_students"] == 26
    assert dq["modeling_population"]["positive_offer_students"] == 14
    assert dq["modeling_population"]["negative_settled_students"] == 12
    assert dq["modeling_population"]["censored_active_students"] == 2
    assert dq["modeling_population"]["ready_for_modeling"] is True
    assert dq["data_hygiene"]["multi_offer_students_deduplicated"] == 1
    assert dq["data_hygiene"]["withdrawn_applications_excluded"] >= 1
    assert dq["drives_summary"]["mock_drive_campaigns_excluded"] >= 1
    assert dq["missingness_summary"]["students_missing_cgpa"] >= 3

    eda = client.get("/api/analytics/historical-placement", headers=admin_headers).json()
    assert eda["funnel"]["unique_students_with_offers"] == 14
    assert len(eda["monthly_trend"]) == 7

    skill_rel = client.get("/api/analytics/skill-relationships", headers=admin_headers).json()
    assert skill_rel["status"] == "READY"
    assert "causation" in skill_rel["statistical_caveat"].lower()

    # 5. Prepare Point-in-Time Snapshot and assert ZERO target leakage + preserved None missingness
    snap_resp = client.post(
        "/api/analytics/datasets/prepare",
        json={"observation_cutoff": base_cutoff.isoformat(), "outcome_window_days": 180},
        headers=admin_headers,
    )
    assert snap_resp.status_code == 200
    snap_data = snap_resp.json()
    assert snap_data["record_count"] == 26
    assert snap_data["positive_count"] == 14
    assert snap_data["negative_count"] == 12
    assert snap_data["censored_count"] == 2

    with TestingSessionLocal() as db:
        snap_row = db.query(AnalyticsDatasetSnapshot).filter(AnalyticsDatasetSnapshot.id == snap_data["id"]).first()
        leak_row = next(r for r in snap_row.rows_json if r["student_id"] == leak_student_id)
        assert leak_row["features"]["interview_avg_pct"] is None
        sparse_row = next(r for r in snap_row.rows_json if r["student_id"] == low_coverage_student_id)
        assert sparse_row["features"]["cgpa_normalized"] is None

    # 6. Train Candidate Models (with Baseline comparison & Fairness audit)
    train_resp = client.post(
        "/api/analytics/models/train",
        json={"dataset_snapshot_id": snap_data["id"]},
        headers=admin_headers,
    )
    assert train_resp.status_code == 200
    tr = train_resp.json()
    assert tr["status"] == "COMPLETED"
    algos = {c["algorithm"] for c in tr["candidate_results"]}
    assert {"dummy_most_frequent", "logistic_regression", "decision_tree", "random_forest"}.issubset(algos)
    model_id = tr["model_version"]["id"]
    assert tr["model_version"]["approval_status"] == "CANDIDATE"
    assert tr["model_version"]["metrics"]["roc_auc"] > 0.70

    # Candidate model MUST still be blocked from serving predictions until human approval!
    blocked_candidate = client.post(
        "/api/analytics/predictions/generate",
        json={"model_version_id": model_id},
        headers=admin_headers,
    )
    assert blocked_candidate.status_code == 400

    # 7. Approve Model -> Generate Explainable Predictions -> Verify Missingness & Neutral Labels
    app_resp = client.post(f"/api/analytics/models/{model_id}/approve", json={}, headers=admin_headers)
    assert app_resp.status_code == 200
    assert app_resp.json()["approval_status"] == "APPROVED"

    gen_resp = client.post("/api/analytics/predictions/generate", json={}, headers=admin_headers)
    assert gen_resp.status_code == 200
    gen_data = gen_resp.json()
    assert gen_data["generated_count"] == 29
    preds_by_id = {p["student_id"]: p for p in gen_data["predictions"]}
    # Sparse student (0 features) MUST be INSUFFICIENT_DATA with withheld probability!
    assert preds_by_id[low_coverage_student_id]["readiness_label"] == "INSUFFICIENT_DATA"
    assert preds_by_id[low_coverage_student_id]["predicted_probability"] is None
    # Single student endpoint
    single_pred = client.get(
        f"/api/analytics/students/{leak_student_id}/prediction",
        headers=admin_headers,
    )
    assert single_pred.status_code == 200
    assert len(single_pred.json()["contributing_features"]["top_factors"]) > 0

    # Cohort forecasts
    cf_resp = client.get("/api/analytics/cohort-forecasts", headers=admin_headers)
    assert cf_resp.status_code == 200
    assert len(cf_resp.json()) >= 1

    # 8. Placement Demand Forecasting (6 months observed -> READY!)
    df_resp = client.post(
        "/api/analytics/demand-forecasts",
        json={"target_metric": "offers_count", "horizon_months": 3},
        headers=admin_headers,
    )
    assert df_resp.status_code == 200
    df_data = df_resp.json()
    assert df_data["status"] == "READY"
    assert len(df_data["historical_series"]) == 6
    assert len(df_data["forecast_series"]) == 3
    assert df_data["model_mae"] is not None

    # 9. Interventions & T&P Review Workflow + Model Drift Monitoring + Model Retirement
    ints = client.get("/api/analytics/interventions", headers=admin_headers).json()
    assert len(ints) >= 1
    first_int_id = ints[0]["id"]
    rev = client.post(
        f"/api/analytics/interventions/{first_int_id}/review",
        json={"review_status": "APPROVED_FOR_OUTREACH", "review_note": "Assign DSA mentor"},
        headers=admin_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["review_status"] == "APPROVED_FOR_OUTREACH"

    mon = client.post(f"/api/analytics/models/{model_id}/monitor", headers=admin_headers)
    assert mon.status_code == 200
    assert mon.json()["realized_outcomes_count"] >= 20
    assert mon.json()["live_accuracy"] is not None

    retire = client.post(f"/api/analytics/models/{model_id}/retire", json={}, headers=admin_headers)
    assert retire.status_code == 200
    assert retire.json()["approval_status"] == "RETIRED"
    assert client.post("/api/analytics/predictions/generate", json={}, headers=admin_headers).status_code == 400

    with TestingSessionLocal() as db:
        actions = {row.action for row in db.query(TnpAdminActivityLog).all()}
        assert "APPROVED_PREDICTIVE_MODEL" in actions
        assert "RETIRED_PREDICTIVE_MODEL" in actions
        assert "REVIEWED_STUDENT_INTERVENTION" in actions
