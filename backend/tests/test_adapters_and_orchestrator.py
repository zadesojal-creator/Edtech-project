import pytest
import httpx
from app.models.entities import (
    ProfileMetric,
    ProfileSyncRun,
    ProfileVerificationHistory,
    StudentPlatformAccount,
    User,
)
from app.models.enums import VerificationStatus
from app.services.adapters.registry import get_default_registry
from app.services.orchestrator import run_verification_orchestrator
from tests.conftest import auth_headers_for, build_mock_client, default_mock_handler


def test_6_and_7_duplicate_and_multiple_profile_submission(client):
    headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    resp = client.post(
        "/api/profiles/submit",
        headers=headers,
        json={
            "urls": [
                "https://github.com/new-user-1",
                "https://github.com/new-user-1/",  # duplicate after normalization
                "https://codeforces.com/profile/new_cf_1",
                "https://leetcode.com/u/new_lc_1",
                "http://127.0.0.1/ssrf",  # invalid SSRF URL rejected cleanly
            ]
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["total_submitted"] == 3
    assert len(data["skipped_duplicates"]) == 1
    assert len(data["rejected"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("profile_count", [1, 5, 10, 20])
async def test_8_dynamic_processing_of_1_5_10_20_profiles(test_db, profile_count):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    student = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()
    profile_ids = []
    for i in range(profile_count):
        acc = StudentPlatformAccount(
            institution_id=student.institution_id,
            student_id=student.id,
            submitted_url=f"https://github.com/dyn-student-{profile_count}-{i}",
            normalized_url=f"https://github.com/dyn-student-{profile_count}-{i}",
            platform="github",
            username=f"dyn-student-{profile_count}-{i}",
            is_supported=True,
            ownership_challenge_token="SB-TEST-TOK",
        )
        db.add(acc)
        db.flush()
        profile_ids.append(acc.id)

    run = ProfileSyncRun(
        institution_id=student.institution_id,
        student_id=student.id,
        status="PENDING",
        total_profiles=len(profile_ids),
    )
    db.add(run)
    db.commit()
    run_id = run.id
    student_id = student.id
    db.close()

    mock_client = build_mock_client(default_mock_handler(ownership_token="SB-TEST-TOK"))
    async with mock_client:
        finished = await run_verification_orchestrator(
            db_session_factory=TestingSessionLocal,
            run_id=run_id,
            student_id=student_id,
            profile_ids=profile_ids,
            registry=get_default_registry(),
            http_client=mock_client,
        )

    assert finished.status == "COMPLETED"
    assert finished.completed_profiles == profile_count
    assert finished.failed_profiles == 0

    db = TestingSessionLocal()
    verified_rows = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.id.in_(profile_ids))
        .all()
    )
    assert len(verified_rows) == profile_count
    assert all(r.verification_status == VerificationStatus.VERIFIED.value for r in verified_rows)
    db.close()


@pytest.mark.asyncio
async def test_10_11_12_timeout_ratelimit_and_failure_isolation(test_db):
    """
    Test API timeout (GitHub), rate-limit (Codeforces), and missing evidence (null not 0),
    plus ensure one failing profile does NOT break another profile in the same run.
    """
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    student = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()

    gh = StudentPlatformAccount(
        institution_id=student.institution_id,
        student_id=student.id,
        submitted_url="https://github.com/timeout-user",
        normalized_url="https://github.com/timeout-user",
        platform="github",
        username="timeout-user",
        is_supported=True,
    )
    cf = StudentPlatformAccount(
        institution_id=student.institution_id,
        student_id=student.id,
        submitted_url="https://codeforces.com/profile/ratelimited_cf",
        normalized_url="https://codeforces.com/profile/ratelimited_cf",
        platform="codeforces",
        username="ratelimited_cf",
        is_supported=True,
    )
    lc = StudentPlatformAccount(
        institution_id=student.institution_id,
        student_id=student.id,
        submitted_url="https://leetcode.com/u/missing_ev_lc",
        normalized_url="https://leetcode.com/u/missing_ev_lc",
        platform="leetcode",
        username="missing_ev_lc",
        is_supported=True,
    )
    db.add_all([gh, cf, lc])
    db.flush()
    run = ProfileSyncRun(
        institution_id=student.institution_id,
        student_id=student.id,
        status="PENDING",
        total_profiles=3,
    )
    db.add(run)
    db.commit()
    ids = [gh.id, cf.id, lc.id]
    run_id = run.id
    student_id = student.id
    db.close()

    mock_client = build_mock_client(
        default_mock_handler(github_timeout=True, codeforces_ratelimit=True)
    )
    async with mock_client:
        await run_verification_orchestrator(
            db_session_factory=TestingSessionLocal,
            run_id=run_id,
            student_id=student_id,
            profile_ids=ids,
            registry=get_default_registry(),
            http_client=mock_client,
        )

    db = TestingSessionLocal()
    gh_res = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == gh.id).first()
    cf_res = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == cf.id).first()
    lc_res = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == lc.id).first()

    assert gh_res.verification_status == VerificationStatus.VERIFICATION_FAILED.value
    assert cf_res.verification_status == VerificationStatus.VERIFICATION_FAILED.value
    # LeetCode runs independently without crashing; missing metrics yield INSUFFICIENT_EVIDENCE
    assert lc_res.verification_status == VerificationStatus.INSUFFICIENT_EVIDENCE.value

    # Missing metrics must be stored as NULL (None), NOT 0
    lc_metrics = (
        db.query(ProfileMetric)
        .filter(
            ProfileMetric.profile_account_id == lc.id,
            ProfileMetric.metric_name == "problems_solved",
        )
        .all()
    )
    assert len(lc_metrics) >= 1
    assert lc_metrics[0].collected_successfully is False
    assert lc_metrics[0].metric_value is None
    db.close()


@pytest.mark.asyncio
async def test_15_and_20_ownership_failure_and_historical_preservation(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    student = db.query(User).filter(User.email == "priya.student@pecdemo.edu").first()

    gh = StudentPlatformAccount(
        institution_id=student.institution_id,
        student_id=student.id,
        submitted_url="https://github.com/unowned-high-score",
        normalized_url="https://github.com/unowned-high-score",
        platform="github",
        username="unowned-high-score",
        is_supported=True,
        ownership_challenge_token="SB-MISSING-TOK",
    )
    db.add(gh)
    db.flush()
    run1 = ProfileSyncRun(
        institution_id=student.institution_id,
        student_id=student.id,
        status="PENDING",
        total_profiles=1,
    )
    db.add(run1)
    db.commit()
    gh_id = gh.id
    run1_id = run1.id
    student_id = student.id
    db.close()

    # Run 1: token NOT present in bio -> ownership fails, MUST NOT become VERIFIED!
    c1 = build_mock_client(default_mock_handler(ownership_token=None))
    async with c1:
        await run_verification_orchestrator(
            db_session_factory=TestingSessionLocal,
            run_id=run1_id,
            student_id=student_id,
            profile_ids=[gh_id],
            http_client=c1,
        )

    db = TestingSessionLocal()
    acc1 = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == gh_id).first()
    assert acc1.verification_status != VerificationStatus.VERIFIED.value
    assert acc1.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value

    # Run 2: token now present in bio -> becomes VERIFIED and history preserves both snapshots!
    run2 = ProfileSyncRun(
        institution_id=student.institution_id,
        student_id=student.id,
        status="PENDING",
        total_profiles=1,
    )
    db.add(run2)
    db.commit()
    run2_id = run2.id
    db.close()

    c2 = build_mock_client(default_mock_handler(ownership_token="SB-MISSING-TOK"))
    async with c2:
        await run_verification_orchestrator(
            db_session_factory=TestingSessionLocal,
            run_id=run2_id,
            student_id=student_id,
            profile_ids=[gh_id],
            http_client=c2,
        )

    db = TestingSessionLocal()
    acc2 = db.query(StudentPlatformAccount).filter(StudentPlatformAccount.id == gh_id).first()
    assert acc2.verification_status == VerificationStatus.VERIFIED.value

    history_rows = (
        db.query(ProfileVerificationHistory)
        .filter(ProfileVerificationHistory.profile_account_id == gh_id)
        .order_by(ProfileVerificationHistory.recorded_at.asc())
        .all()
    )
    assert len(history_rows) == 2
    assert history_rows[0].verification_status == VerificationStatus.PARTIALLY_VERIFIED.value
    assert history_rows[1].verification_status == VerificationStatus.VERIFIED.value
    db.close()
