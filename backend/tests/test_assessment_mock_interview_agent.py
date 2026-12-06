from datetime import datetime, timedelta, timezone

from app.models.assessment_models import AssessmentAttempt, CodingProblem, QuestionBankItem
from app.models.skill_models import StudentSkill
from tests.conftest import auth_headers_for

# Real valid C++17 solutions mapped by problem slug for end-to-end compilation & execution
_CPP_SOLUTIONS = {
    "two-sum-indices": """
#include <iostream>
#include <vector>
#include <unordered_map>
using namespace std;
int main() {
    ios::sync_with_stdio(false); cin.tie(nullptr);
    int n; long long t; if (!(cin >> n >> t)) return 0;
    vector<long long> a(n);
    for (int i = 0; i < n; ++i) cin >> a[i];
    unordered_map<long long, int> first_idx;
    int best_i = n, best_j = n;
    for (int j = 0; j < n; ++j) {
        long long need = t - a[j];
        auto it = first_idx.find(need);
        if (it != first_idx.end()) {
            int i = it->second;
            if (i < best_i || (i == best_i && j < best_j)) { best_i = i; best_j = j; }
        }
        if (first_idx.find(a[j]) == first_idx.end()) first_idx[a[j]] = j;
    }
    cout << best_i << " " << best_j << "\\n";
    return 0;
}
""",
    "balanced-brackets-validator": """
#include <iostream>
#include <stack>
#include <string>
using namespace std;
int main() {
    string s; if (!(cin >> s)) return 0;
    stack<char> st;
    for (char c : s) {
        if (c == '(' || c == '[' || c == '{') st.push(c);
        else {
            if (st.empty()) { cout << "NO\\n"; return 0; }
            char top = st.top(); st.pop();
            if ((c == ')' && top != '(') || (c == ']' && top != '[') || (c == '}' && top != '{')) {
                cout << "NO\\n"; return 0;
            }
        }
    }
    cout << (st.empty() ? "YES" : "NO") << "\\n";
    return 0;
}
""",
    "max-subarray-kadane": """
#include <iostream>
#include <vector>
#include <algorithm>
using namespace std;
int main() {
    ios::sync_with_stdio(false); cin.tie(nullptr);
    int n; if (!(cin >> n)) return 0;
    long long x; cin >> x;
    long long cur = x, best = x;
    for (int i = 1; i < n; ++i) {
        cin >> x;
        cur = max(x, cur + x);
        best = max(best, cur);
    }
    cout << best << "\\n";
    return 0;
}
""",
    "lower-bound-binary-search": """
#include <iostream>
#include <vector>
#include <algorithm>
using namespace std;
int main() {
    ios::sync_with_stdio(false); cin.tie(nullptr);
    int n, q; if (!(cin >> n >> q)) return 0;
    vector<long long> a(n);
    for (int i = 0; i < n; ++i) cin >> a[i];
    while (q--) {
        long long x; cin >> x;
        auto it = lower_bound(a.begin(), a.end(), x);
        if (it != a.end() && *it == x) cout << (it - a.begin()) << "\\n";
        else cout << -1 << "\\n";
    }
    return 0;
}
""",
    "min-coin-change-dp": """
#include <iostream>
#include <vector>
#include <algorithm>
using namespace std;
int main() {
    int c, a; if (!(cin >> c >> a)) return 0;
    vector<int> coins(c);
    for (int i = 0; i < c; ++i) cin >> coins[i];
    const int INF = 1e9;
    vector<int> dp(a + 1, INF);
    dp[0] = 0;
    for (int i = 1; i <= a; ++i)
        for (int coin : coins)
            if (i >= coin && dp[i - coin] != INF)
                dp[i] = min(dp[i], dp[i - coin] + 1);
    cout << (dp[a] == INF ? -1 : dp[a]) << "\\n";
    return 0;
}
""",
}


def test_aptitude_30_questions_no_leakage_autosave_timer_and_adaptive(client, test_db):
    TestingSessionLocal, _ = test_db
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")

    # 1. Start Aptitude assessment -> verify 30 unique questions across 5 sections & NO answer leakage
    gen = client.post("/api/assessments/generate", headers=aarav_headers, json={"assessment_type": "APTITUDE"})
    assert gen.status_code == 200
    att = gen.json()
    questions = att["questions"]
    assert len(questions) == 30
    assert len({q["question_id"] for q in questions}) == 30
    assert len({q["section_name"] for q in questions}) == 5
    for q in questions:
        assert "correct_option_index" not in q
        assert "explanation" not in q

    # 2. Fetch true answer keys directly from DB in test to test accurate scoring (all 30 correct -> HARD next!)
    db = TestingSessionLocal()
    try:
        ans_map = {
            q.id: q.correct_option_index
            for q in db.query(QuestionBankItem).filter(QuestionBankItem.id.in_([x["question_id"] for x in questions])).all()
        }
    finally:
        db.close()

    # Autosave all 30 correct answers + mark question 0 for review
    for idx, q in enumerate(questions):
        sv = client.put(
            f"/api/assessments/attempts/{att['id']}/responses",
            headers=aarav_headers,
            json={
                "question_id": q["question_id"],
                "selected_option_index": ans_map[q["question_id"]],
                "is_marked_for_review": (idx == 0),
            },
        )
        assert sv.status_code == 200

    # Submit and inspect section-wise + /30 score + revealed explanations
    sub = client.post(f"/api/assessments/attempts/{att['id']}/submit", headers=aarav_headers)
    assert sub.status_code == 200
    res_data = sub.json()
    assert res_data["result"]["score"] == 30.0
    assert res_data["result"]["max_score"] == 30.0
    assert res_data["result"]["percentage"] == 100.0
    assert len(res_data["sections"]) == 5
    assert all("explanation" in q and q["correct_option_index"] is not None for q in res_data["attempt"]["questions"])

    # 3. Verify adaptive difficulty elevates to HARD after 100% performance
    avail = client.get("/api/assessments/available", headers=aarav_headers).json()
    apt_cat = next(c for c in avail["catalog"] if c["assessment_type"] == "APTITUDE")
    assert apt_cat["recommended_difficulty"] == "HARD"

    # 4. Server-side timer expiry enforcement
    gen2 = client.post("/api/assessments/generate", headers=aarav_headers, json={"assessment_type": "APTITUDE"}).json()
    db = TestingSessionLocal()
    try:
        row = db.query(AssessmentAttempt).filter(AssessmentAttempt.id == gen2["id"]).first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        db.commit()
    finally:
        db.close()

    expired_save = client.put(
        f"/api/assessments/attempts/{gen2['id']}/responses",
        headers=aarav_headers,
        json={"question_id": gen2["questions"][0]["question_id"], "selected_option_index": 0},
    )
    assert expired_save.status_code == 400
    assert "expired" in expired_save.json()["detail"].lower()


def test_real_cpp_coding_execution_hidden_test_protection_and_security(client, test_db):
    TestingSessionLocal, _ = test_db
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")

    # 1. Start CODING assessment -> verify 2 problems & hidden test cases concealed
    gen = client.post("/api/assessments/generate", headers=aarav_headers, json={"assessment_type": "CODING"})
    assert gen.status_code == 200
    att = gen.json()
    probs = att["coding_problems"]
    assert len(probs) == 2
    assert att["execution_capability"]["operational"] is True

    db = TestingSessionLocal()
    try:
        slug_by_id = {p.id: p.slug for p in db.query(CodingProblem).all()}
    finally:
        db.close()

    p1 = probs[0]
    p2 = probs[1]
    assert len(p1["sample_test_cases"]) >= 1
    assert p1["hidden_test_cases_count"] >= 2

    # 2. Security policy blocks unsafe host system call BEFORE compiling
    unsafe_resp = client.post(
        f"/api/assessments/attempts/{att['id']}/coding/submit",
        headers=aarav_headers,
        json={
            "problem_id": p1["problem_id"],
            "language": "cpp",
            "source_code": '#include <cstdlib>\nint main(){ system("echo pwned"); return 0; }',
        },
    )
    assert unsafe_resp.status_code == 200
    assert unsafe_resp.json()["submission"]["status"] == "REJECTED_UNSAFE"

    # 3. Compilation error captured cleanly
    ce_resp = client.post(
        f"/api/assessments/attempts/{att['id']}/coding/submit",
        headers=aarav_headers,
        json={
            "problem_id": p1["problem_id"],
            "language": "cpp",
            "source_code": "int main() { syntax_error_here }",
        },
    )
    assert ce_resp.status_code == 200
    assert ce_resp.json()["submission"]["status"] == "COMPILE_ERROR"

    # 4. Submit real passing C++17 solutions for BOTH problems & verify sample + hidden execution!
    for p in (p1, p2):
        slug = slug_by_id[p["problem_id"]]
        sub_resp = client.post(
            f"/api/assessments/attempts/{att['id']}/coding/submit",
            headers=aarav_headers,
            json={
                "problem_id": p["problem_id"],
                "language": "cpp",
                "source_code": _CPP_SOLUTIONS[slug],
                "is_sample_run": False,
            },
        )
        assert sub_resp.status_code == 200
        sub_data = sub_resp.json()["submission"]
        assert sub_data["status"] == "PASSED"
        assert sub_data["passed_count"] == sub_data["total_count"]
        assert sub_data["score"] == 50.0
        # Ensure hidden test cases do NOT expose actual_output_excerpt
        hidden_cases = [c for c in sub_data["case_results"] if not c["is_sample"]]
        assert len(hidden_cases) >= 2
        assert all(c["actual_output_excerpt"] is None for c in hidden_cases)

    final_res = client.get(f"/api/assessments/attempts/{att['id']}/results", headers=aarav_headers)
    assert final_res.status_code == 200
    assert final_res.json()["result"]["score"] == 100.0


def test_personalized_interview_different_students_rubric_and_isolation(client, test_db):
    TestingSessionLocal, _ = test_db
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")

    # Create Frontend JD & register a Frontend student Meera with TypeScript/React/Next.js gaps
    jd_fe = client.post(
        "/api/gap/jobs",
        headers=admin_headers,
        json={
            "title": "Frontend UI Engineer",
            "role_category": "Frontend Developer",
            "company_name": "PixelCraft",
            "raw_description": "Required Skills: JavaScript, TypeScript, React, Next.js, and Tailwind CSS.",
        },
    ).json()
    client.post(
        "/api/auth/register",
        json={
            "email": "meera.frontend@nitdemo.edu",
            "password": "DemoPass123!",
            "full_name": "Meera UI",
            "role": "student",
            "institution_code": "NIT-DEMO",
        },
    )
    meera_headers = auth_headers_for(client, "meera.frontend@nitdemo.edu")
    client.post(f"/api/gap/analyze/{jd_fe['id']}", headers=meera_headers)

    # Create Backend Cloud JD for Aarav
    jd_be = client.post(
        "/api/gap/jobs",
        headers=recruiter_headers,
        json={
            "title": "Kubernetes Backend Engineer",
            "role_category": "Backend Developer",
            "company_name": "CloudCore",
            "raw_description": "Required Skills: Python, FastAPI, Docker, Kubernetes, PostgreSQL, Redis.",
        },
    ).json()
    client.post(f"/api/gap/analyze/{jd_be['id']}", headers=aarav_headers)

    # Generate personalized Technical Interviews for both students -> prompts MUST differ!
    iv_aarav = client.post(
        "/api/assessments/generate", headers=aarav_headers, json={"assessment_type": "TECHNICAL_INTERVIEW"}
    ).json()
    iv_meera = client.post(
        "/api/assessments/generate", headers=meera_headers, json={"assessment_type": "TECHNICAL_INTERVIEW"}
    ).json()

    aarav_iv_skills = {q["skill_name"] for q in iv_aarav["interview_session"]["questions"]}
    meera_iv_skills = {q["skill_name"] for q in iv_meera["interview_session"]["questions"]}
    assert aarav_iv_skills != meera_iv_skills

    # Submit a weak trivial response on Q1 and a strong technical response on Q2 -> scores MUST diverge meaningfully
    q1, q2 = iv_aarav["interview_session"]["questions"][:2]
    bad_eval = client.post(
        f"/api/assessments/attempts/{iv_aarav['id']}/interview/respond",
        headers=aarav_headers,
        json={"question_id": q1["question_id"], "student_response": "I just deploy stuff quickly."},
    ).json()
    assert bad_eval["evaluation"]["score_out_of_10"] <= 3.0

    good_answer = (
        f"In production systems using {q2['skill_name']}, we analyze trade-offs carefully because reliability and "
        "latency depend on async non-blocking execution, proper indexing/caching with TTL invalidation, and readiness probes. "
        "For example, separating readiness from liveness avoids cascading pod restarts while preventing traffic to unready instances, "
        "which avoids 502 errors and keeps P95 latency bounded under load."
    )
    good_eval = client.post(
        f"/api/assessments/attempts/{iv_aarav['id']}/interview/respond",
        headers=aarav_headers,
        json={"question_id": q2["question_id"], "student_response": good_answer},
    ).json()
    assert good_eval["evaluation"]["score_out_of_10"] > bad_eval["evaluation"]["score_out_of_10"] + 3.0
    assert len(good_eval["evaluation"]["evidence_quotes"]) >= 1

    # Finalize interview -> check /10 score & ensure NO skill was auto-marked independently VERIFIED solely from assessment
    fin = client.post(
        f"/api/assessments/attempts/{iv_aarav['id']}/interview/evaluate", headers=aarav_headers
    )
    assert fin.status_code == 200
    fin_data = fin.json()
    assert 0.0 < fin_data["result"]["score"] <= 10.0
    assert fin_data["result"]["max_score"] == 10.0

    # Verify Skill Profiling received assessment evidence WITHOUT falsifying independent VERIFIED status for previously unverified skills
    db = TestingSessionLocal()
    try:
        k8s_skill = (
            db.query(StudentSkill)
            .join(StudentSkill.skill)
            .filter(StudentSkill.student_id == "user-student-1")
            .all()
        )
        for st_sk in k8s_skill:
            if st_sk.skill and st_sk.skill.canonical_name == "Kubernetes":
                assert st_sk.evidence_status != "VERIFIED"
    finally:
        db.close()

    # Cross-institution isolation & Question Bank validation + RBAC
    assert client.get(f"/api/assessments/attempts/{iv_aarav['id']}", headers=priya_headers).status_code == 403
    assert client.get("/api/assessments/question-bank", headers=aarav_headers).status_code == 403
    assert client.get("/api/assessments/analytics/cohort", headers=recruiter_headers).status_code == 403

    # Admin Question Bank validation (malformed rejection + valid creation)
    bad_q = client.post(
        "/api/assessments/question-bank",
        headers=admin_headers,
        json={
            "question_text": "Which HTTP code means Forbidden?",
            "question_type": "SKILL_MCQ",
            "section_name": "Backend",
            "topic": "REST APIs",
            "difficulty": "EASY",
            "options": ["403", "403"],  # duplicate option rejected!
            "correct_option_index": 0,
            "explanation": "HTTP 403 indicates forbidden authorization.",
            "skill_names": ["REST APIs"],
        },
    )
    assert bad_q.status_code == 400

    ok_q = client.post(
        "/api/assessments/question-bank",
        headers=admin_headers,
        json={
            "question_text": "Which PostgreSQL index type works best for JSONB containment queries?",
            "question_type": "SKILL_MCQ",
            "section_name": "Databases",
            "topic": "PostgreSQL",
            "difficulty": "HARD",
            "options": ["GIN Index", "Hash Index", "BRIN Index", "B-Tree only"],
            "correct_option_index": 0,
            "explanation": "GIN indexes accelerate JSONB key/value containment checks efficiently.",
            "skill_names": ["PostgreSQL"],
        },
    )
    assert ok_q.status_code == 201
    assert client.get("/api/assessments/analytics/cohort", headers=admin_headers).status_code == 200
