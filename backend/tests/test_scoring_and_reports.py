from app.models.entities import VerificationRule, VerificationThreshold
from app.models.enums import VerificationStatus
from app.services.adapters.base import (
    AdapterVerificationOutput,
    CollectedMetric,
    OwnershipCheckResult,
)
from app.services.scoring import evaluate_profile_score
from tests.conftest import auth_headers_for


def test_13_14_16_score_calculation_thresholds_and_insufficient_evidence():
    rule = VerificationRule(
        institution_id="inst-1",
        platform="github",
        version=1,
        weights={
            "ownership_verification": 20.0,
            "repository_quality": 40.0,
            "documentation_and_testing": 40.0,
        },
    )
    thresh = VerificationThreshold(
        institution_id="inst-1",
        platform="github",
        version=1,
        verified_min_score=80.0,
        partially_verified_min_score=60.0,
        min_evidence_coverage=55.0,
        require_ownership_for_verified=True,
    )

    # Case A: 1 metric missing (documentation_and_testing=None) -> coverage 60% (>=55%), score normalized over collected weights
    out_partial_cov = AdapterVerificationOutput(
        platform="github",
        username="dev1",
        account_exists=True,
        ownership=OwnershipCheckResult("VERIFIED", "PUBLIC_PROFILE_TOKEN", True),
        metrics=[
            CollectedMetric("ownership_verification", 1.0, "boolean", 100.0, "github", "token", None, 1.0, True),
            CollectedMetric("repository_quality", 6.0, "repos", 85.0, "github", "api", None, 0.9, True),
            CollectedMetric("documentation_and_testing", None, "index", None, "github", "api", None, 0.0, False),
        ],
    )
    res_a = evaluate_profile_score(out_partial_cov, rule, thresh, is_supported=True)
    # (100*20 + 85*40) / 60 = 5400 / 60 = 90.0 (NOT penalized as 0 for missing metric!)
    assert res_a.score == 90.0
    assert res_a.evidence_coverage == 60.0
    assert res_a.unavailable_metrics_count == 1
    assert res_a.verification_status == VerificationStatus.VERIFIED.value

    # Case B: Coverage below minimum (20% < 55%) -> INSUFFICIENT_EVIDENCE
    out_low_cov = AdapterVerificationOutput(
        platform="github",
        username="dev2",
        account_exists=True,
        ownership=OwnershipCheckResult("VERIFIED", "PUBLIC_PROFILE_TOKEN", True),
        metrics=[
            CollectedMetric("ownership_verification", 1.0, "boolean", 100.0, "github", "token", None, 1.0, True),
            CollectedMetric("repository_quality", None, "repos", None, "github", "api", None, 0.0, False),
            CollectedMetric("documentation_and_testing", None, "index", None, "github", "api", None, 0.0, False),
        ],
    )
    res_b = evaluate_profile_score(out_low_cov, rule, thresh, is_supported=True)
    assert res_b.evidence_coverage == 20.0
    assert res_b.verification_status == VerificationStatus.INSUFFICIENT_EVIDENCE.value


def test_consolidated_and_pdf_report_endpoints(client):
    headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    rep = client.get("/api/verification/student/report", headers=headers)
    assert rep.status_code == 200
    data = rep.json()
    assert data["report_type"] == "CONSOLIDATED"
    assert data["summary"]["total_profiles_submitted"] == 5
    assert data["summary"]["verified_profiles"] == 2

    pdf_resp = client.get("/api/verification/student/report/pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")
