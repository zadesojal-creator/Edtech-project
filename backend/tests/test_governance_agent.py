import uuid

import pytest
from sqlalchemy import text

from app.core.security import hash_password
from app.models.eligibility_models import (
    EligibilityEvaluation,
    PlacementDrive,
    PlacementDriveRuleSet,
)
from app.models.entities import User
from app.models.governance_models import (
    GovernanceAuditEvent,
    GovernanceFairnessAlert,
    GovernanceReviewCase,
)
from app.services.governance.audit_service import record_governance_event
from tests.conftest import auth_headers_for


def test_governance_explainability_fairness_tamper_detection_and_appeals(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # 1. RBAC Enforcement: students & recruiters barred from fairness/audit/policy
    assert client.get("/api/governance/overview").status_code == 401
    assert client.get("/api/governance/overview", headers=aarav_headers).status_code == 403
    assert client.get("/api/governance/overview", headers=recruiter_headers).status_code == 403
    assert client.get("/api/governance/fairness/dashboard", headers=recruiter_headers).status_code == 403
    assert client.get("/api/governance/audit/events", headers=aarav_headers).status_code == 403
    assert client.get("/api/governance/audit/events", headers=recruiter_headers).status_code == 403
    assert client.get("/api/governance/reviews", headers=recruiter_headers).status_code == 403

    # 2. Overview & Test A: Real-data Explainability + Student & Recruiter Access Isolation
    ov = client.get("/api/governance/overview", headers=admin_headers)
    assert ov.status_code == 200
    assert ov.json()["decision_explanations_count"] >= 1
    assert ov.json()["total_audited_events"] >= 1

    # Aarav sees only Aarav's decisions; cannot see Priya's
    aarav_decs = client.get("/api/governance/decisions", headers=aarav_headers).json()["items"]
    assert all(d["student_id"] == "user-student-1" for d in aarav_decs)
    priya_decs = client.get("/api/governance/decisions", headers=priya_headers).json()["items"]
    if priya_decs:
        assert (
            client.get(
                f"/api/governance/decisions/{priya_decs[0]['id']}", headers=aarav_headers
            ).status_code
            == 403
        )

    # Verification decision references real inputs & limitations
    verif_decs = [d for d in aarav_decs if d["decision_type"] == "PROFILE_VERIFICATION"]
    if verif_decs:
        detail = client.get(
            f"/api/governance/decisions/{verif_decs[0]['id']}/explanation",
            headers=aarav_headers,
        )
        assert detail.status_code == 200
        assert "verification-rule-v" in detail.json()["applied_version"]

    # 3. Test B: Fairness Monitoring Privacy, Small Sample, Zero Rate & Four-Fifths Disparity
    # Sensitive uncollected attribute MUST return NOT_MEASURABLE (never inferred!)
    sens = client.post(
        "/api/governance/fairness/analyze",
        json={"outcome_metric": "PLACEMENT_ELIGIBILITY", "grouping_attribute": "gender"},
        headers=admin_headers,
    )
    assert sens.status_code == 200
    assert sens.json()["status"] == "NOT_MEASURABLE"

    # Sparse non-demo DB MUST return INSUFFICIENT_SAMPLE
    sparse = client.post(
        "/api/governance/fairness/analyze",
        json={"outcome_metric": "PLACEMENT_ELIGIBILITY", "grouping_attribute": "department"},
        headers=admin_headers,
    )
    assert sparse.status_code == 200
    assert sparse.json()["status"] == "INSUFFICIENT_SAMPLE"

    # Seed isolated cohort with measurable disparity (CSE 5/6 = 83.3% vs MECH 2/6 = 33.3% -> ratio 0.40 < 0.80)
    with TestingSessionLocal() as db:
        tnp_admin = db.query(User).filter(User.email == "tnp.admin@nitdemo.edu").first()
        inst_id = tnp_admin.institution_id
        pw = hash_password("Pass123!")

        drv = PlacementDrive(
            institution_id=inst_id,
            title="Fairness Benchmark Drive",
            company_name="BenchCorp",
            role_title="SDE",
            description="Benchmark drive",
            drive_status="PUBLISHED",
        )
        db.add(drv)
        db.flush()
        rs = PlacementDriveRuleSet(
            drive_id=drv.id,
            institution_id=inst_id,
            version_number=1,
            status="ACTIVE",
            approval_status="APPROVED",
        )
        db.add(rs)
        db.flush()

        mech_eval_ids = []
        for idx in range(12):
            dept = "CSE" if idx < 6 else "MECH"
            is_el = (idx < 5) if dept == "CSE" else (idx < 8)
            stu = User(
                id=str(uuid.uuid4()),
                institution_id=inst_id,
                email=f"fairness.stu{idx}@nitdemo.edu",
                full_name=f"Fairness Student {idx}",
                password_hash=pw,
                role="student",
                department=dept,
                graduation_year=2026,
                is_synthetic_demo=False,
                is_active=True,
            )
            db.add(stu)
            db.flush()
            ev = EligibilityEvaluation(
                institution_id=inst_id,
                drive_id=drv.id,
                rule_set_id=rs.id,
                rule_set_version=1,
                student_id=stu.id,
                status="ELIGIBLE" if is_el else "NOT_ELIGIBLE",
                passed_count=1 if is_el else 0,
                failed_count=0 if is_el else 1,
                summary_explanation="Deterministic test eligibility",
                is_latest=True,
            )
            db.add(ev)
            db.flush()
            if dept == "MECH":
                mech_eval_ids.append((ev.id, ev.status))
        db.commit()

    fair = client.post(
        "/api/governance/fairness/analyze",
        json={"outcome_metric": "PLACEMENT_ELIGIBILITY", "grouping_attribute": "department", "min_sample_size": 5},
        headers=admin_headers,
    )
    assert fair.status_code == 200
    fdata = fair.json()
    assert fdata["status"] == "POTENTIAL_DISPARITY"
    mech_row = next(g for g in fdata["group_metrics"] if g["group"] == "MECH")
    assert mech_row["numerator"] == 2 and mech_row["denominator"] == 6
    assert mech_row["selection_rate_ratio"] == pytest.approx(0.4, abs=0.01)
    assert mech_row["flagged"] is True

    # Confirm flagging did NOT silently alter any student's eligibility status!
    with TestingSessionLocal() as db:
        for ev_id, orig_status in mech_eval_ids:
            assert db.query(EligibilityEvaluation).filter(EligibilityEvaluation.id == ev_id).first().status == orig_status
        alerts = db.query(GovernanceFairnessAlert).filter(GovernanceFairnessAlert.run_id == fdata["id"]).all()
        assert len(alerts) == 1
        alert_id = alerts[0].id

    # Review fairness alert cleanly
    al_rev = client.post(
        f"/api/governance/fairness/alerts/{alert_id}/review",
        json={"status": "RESOLVED", "review_note": "Investigated MECH curriculum alignment"},
        headers=admin_headers,
    )
    assert al_rev.status_code == 200
    assert al_rev.json()["status"] == "RESOLVED"

    # 4. Test D: Student Appeal -> Assign Reviewer -> Comment -> Non-Destructive Resolution + Policy Versioning
    target_dec_id = aarav_decs[0]["id"] if aarav_decs else None
    app_resp = client.post(
        "/api/governance/appeals",
        json={
            "related_decision_id": target_dec_id,
            "entity_type": "eligibility_or_verification",
            "entity_id": target_dec_id or "entity-1",
            "title": "Request manual evidence reconsideration",
            "description": "Submitted updated official certificate for verification.",
        },
        headers=aarav_headers,
    )
    assert app_resp.status_code == 201
    case_id = app_resp.json()["id"]

    # Priya cannot view Aarav's appeal!
    assert client.get(f"/api/governance/reviews/{case_id}", headers=priya_headers).status_code == 403

    with TestingSessionLocal() as db:
        tnp_id = db.query(User).filter(User.email == "tnp.admin@nitdemo.edu").first().id

    asg = client.post(
        f"/api/governance/reviews/{case_id}/assign",
        json={"assigned_reviewer_id": tnp_id},
        headers=admin_headers,
    )
    assert asg.status_code == 200 and asg.json()["status"] == "ASSIGNED"

    cmt = client.post(
        f"/api/governance/reviews/{case_id}/comments",
        json={"comment": "Reviewed attached evidence."},
        headers=admin_headers,
    )
    assert cmt.status_code == 200 and len(cmt.json()["comments"]) == 1

    res = client.post(
        f"/api/governance/reviews/{case_id}/resolve",
        json={
            "status": "RESOLVED",
            "resolution": "LINKED_OVERRIDE_CREATED",
            "resolution_reason": "Evidence confirmed; created non-destructive linked resolution reference.",
            "new_decision_ref": "override-ref-v2",
        },
        headers=admin_headers,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "RESOLVED"
    assert res.json()["new_decision_ref"] == "override-ref-v2"

    # Governance Policy versioning
    pol_upd = client.put(
        "/api/governance/policies",
        json={"fairness_min_sample_size": 4, "four_fifths_threshold": 0.80, "audit_retention_days": 2555, "notes": "Updated minimum subgroup"},
        headers=admin_headers,
    )
    assert pol_upd.status_code == 200 and pol_upd.json()["version_number"] == 2

    # 5. Test C: Redaction, ORM Immutability Guard, Hash-Chain Verification & SQL Tamper Detection
    with TestingSessionLocal() as db:
        tnp_admin = db.query(User).filter(User.email == "tnp.admin@nitdemo.edu").first()
        redacted_evt = record_governance_event(
            db,
            institution_id=tnp_admin.institution_id,
            actor_user_id=tnp_admin.id,
            actor_role="tnp_admin",
            action="TEST_REDACTION\nINJECTION_ATTEMPT",
            entity_type="security_test",
            entity_id="sec-1",
            source_module="GOVERNANCE",
            after_state={"password": "SecretPassword!", "api_key": "sk-1234", "safe_field": "ok"},
        )
        assert "\n" not in redacted_evt.action
        assert redacted_evt.after_state["password"] == "[REDACTED]"
        assert redacted_evt.after_state["api_key"] == "[REDACTED]"
        assert redacted_evt.after_state["safe_field"] == "ok"

        # ORM before_update immutability check
        redacted_evt.action = "MODIFIED_BY_ORM"
        with pytest.raises(ValueError):
            db.commit()
        db.rollback()

    # Chain passes cleanly before simulated SQL tampering
    chk_ok = client.post("/api/governance/audit/verify-chain", headers=admin_headers)
    assert chk_ok.status_code == 200
    assert chk_ok.json()["status"] == "PASSED"
    assert chk_ok.json()["events_checked"] >= 5

    # Simulate direct out-of-band SQL tampering on sequence_num = 1
    with TestingSessionLocal() as db:
        db.execute(
            text("UPDATE governance_audit_events SET action = 'MALICIOUSLY_ALTERED' WHERE sequence_num = 1")
        )
        db.commit()

    chk_tamper = client.post("/api/governance/audit/verify-chain", headers=admin_headers)
    assert chk_tamper.status_code == 200
    assert chk_tamper.json()["status"] == "TAMPER_DETECTED"
    assert chk_tamper.json()["broken_sequences"][0]["sequence_num"] == 1

    # Confirm tamper opened a CRITICAL review case automatically
    rev_cases = client.get("/api/governance/reviews?trigger_type=AUDIT_INTEGRITY_FAILURE", headers=admin_headers).json()
    assert len(rev_cases) >= 1
    assert rev_cases[0]["priority"] == "CRITICAL"
