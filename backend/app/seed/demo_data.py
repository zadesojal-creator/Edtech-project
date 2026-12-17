from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.drive_management_models import (
    CompanyContact,
    CompanyRecruiterMembership,
    RecruiterAccount,
)
from app.models.entities import (
    Institution,
    PlatformIntegration,
    ProfileAnomaly,
    ProfileEvidence,
    ProfileMetric,
    ProfileVerificationHistory,
    ShowcasePermission,
    StudentPlatformAccount,
    User,
    VerificationAuditLog,
    VerificationReview,
)
from app.services.adapters.registry import get_default_registry
from app.services.reports import save_consolidated_report, save_individual_report
from app.services.scoring import ensure_default_rules_and_thresholds
from app.services.skills.dictionaries import ensure_skill_catalog_seeded
from app.services.gap.taxonomy import ensure_taxonomy_mappings_seeded
from app.services.skills.extractor import run_skill_extraction_pipeline
from app.services.skills.project_analyzer import map_project_technologies_and_skills
from app.models.skill_models import (
    GitHubProjectAnalysis,
    GitHubRepositorySnapshot,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
)


def _seed_demo_skill_profile(db: Session, student1: User, inst_name: str, gh_acc_id: str | None) -> None:
    ensure_skill_catalog_seeded(db)
    if db.query(StudentProfile).filter(StudentProfile.student_id == student1.id).first():
        return

    prof = StudentProfile(
        institution_id=student1.institution_id,
        student_id=student1.id,
        professional_summary=(
            "Final-year Computer Science undergraduate focusing on distributed backend APIs, full-stack TypeScript web apps, and competitive programming."
        ),
        target_roles=["Software Development Engineer", "Backend Engineer"],
        areas_of_specialization=["Backend Systems", "Full-Stack Web", "Algorithms"],
        manual_skills={
            "programming_languages": ["Python", "C++", "TypeScript", "SQL"],
            "frameworks": ["FastAPI", "React", "Flask"],
            "databases": ["PostgreSQL", "MySQL", "SQLAlchemy"],
            "development_tools": ["Git", "Docker", "Automated Testing"],
            "core_cs_subjects": ["Data Structures and Algorithms", "DBMS", "Operating Systems", "Computer Networks"],
        },
        internships=[{"role": "Backend Engineering Intern", "company": "FinStack Labs (Demo)", "description": "Built FastAPI REST services and PostgreSQL migrations."}],
        certifications=[{"name": "AWS Cloud Practitioner (Demo)", "issuer": "AWS"}],
        achievements=["Codeforces Specialist (1620 rating)"],
        competitions=["ICPC Regionalist (Demo)"],
        portfolio_links=["https://github.com/aarav-demo-dev"],
        is_synthetic_demo=True,
    )
    acad = StudentAcademicDetail(
        institution_id=student1.institution_id,
        student_id=student1.id,
        college_name=inst_name,
        department="Computer Science & Engineering",
        current_academic_year=4,
        graduation_year=2026,
        cgpa=8.74,
        cgpa_scale=10.0,
    )
    db.add_all([prof, acad])
    db.flush()

    proj = StudentProject(
        institution_id=student1.institution_id,
        student_id=student1.id,
        title="Stock Trading Simulation Platform (Demo)",
        description="Real-time order matching simulator built with React, Python, Flask, MySQL, and SQLAlchemy.",
        repository_url="https://github.com/aarav-demo-dev/stock-sim",
        live_deployment_url="https://stock-sim-demo.pages.dev",
        student_contribution="Designed REST APIs, database schema, and matching engine.",
        project_category="Web Development",
        project_status="COMPLETED",
        source="MANUAL",
        has_documentation=True,
        has_tests=True,
        has_live_deployment=True,
    )
    db.add(proj)
    db.flush()
    map_project_technologies_and_skills(db, proj, ["React", "Python", "Flask", "MySQL", "SQLAlchemy"])

    snap1 = GitHubRepositorySnapshot(
        institution_id=student1.institution_id,
        student_id=student1.id,
        platform_account_id=gh_acc_id,
        github_username="aarav-demo-dev",
        repo_name="stock-sim",
        repo_url="https://github.com/aarav-demo-dev/stock-sim",
        description="Full-stack trading simulation with Flask, MySQL, and React",
        topics=["react", "flask", "mysql"],
        languages_bytes={"Python": 48000, "TypeScript": 32000, "SQL": 8000},
        primary_language="Python",
        is_fork=False,
        has_readme=True,
        has_tests=True,
        has_license=True,
        manifest_technologies=["Python", "Flask", "React", "MySQL", "SQLAlchemy", "Automated Testing"],
    )
    snap2 = GitHubRepositorySnapshot(
        institution_id=student1.institution_id,
        student_id=student1.id,
        platform_account_id=gh_acc_id,
        github_username="aarav-demo-dev",
        repo_name="cp-templates",
        repo_url="https://github.com/aarav-demo-dev/cp-templates",
        description="C++ algorithms and dynamic programming library for Codeforces",
        topics=["algorithms", "competitive-programming", "cpp"],
        languages_bytes={"C++": 64000},
        primary_language="C++",
        is_fork=False,
        has_readme=True,
        has_tests=True,
        manifest_technologies=["C++", "Data Structures and Algorithms"],
    )
    db.add_all([snap1, snap2])
    db.flush()

    db.add_all([
        GitHubProjectAnalysis(
            snapshot_id=snap1.id,
            student_id=student1.id,
            project_category="Web Development",
            classification_confidence=0.90,
            classification_evidence=["Detected React frontend + Flask backend + MySQL in manifest."],
            detected_technologies=["Python", "TypeScript", "Flask", "React", "MySQL", "SQLAlchemy"],
            contribution_signals={"has_readme": True, "has_tests": True},
        ),
        GitHubProjectAnalysis(
            snapshot_id=snap2.id,
            student_id=student1.id,
            project_category="Competitive Programming",
            classification_confidence=0.86,
            classification_evidence=["Detected C++ and competitive-programming topics."],
            detected_technologies=["C++", "Data Structures and Algorithms"],
            contribution_signals={"has_readme": True, "has_tests": True},
        ),
    ])
    db.flush()
    run_skill_extraction_pipeline(db, student1)


def _ensure_demo_recruiter_company(db: Session, recruiter: User, inst_id: str, tnp_admin_id: str | None, now: datetime) -> None:
    from app.models.gap_models import Company

    if db.query(CompanyRecruiterMembership).filter(CompanyRecruiterMembership.user_id == recruiter.id).first():
        return
    comp = db.query(Company).filter(Company.id == "comp-demo-acme").first()
    if comp is None:
        comp = Company(
            id="comp-demo-acme",
            institution_id=inst_id,
            name="Acme Cloud Corp (Demo)",
            industry="Enterprise Cloud & AI",
            website_url="https://acmecorp.example",
            careers_url="https://acmecorp.example/careers",
            description="Synthetic demonstration company workspace for campus recruiting evaluation.",
            location="Bengaluru",
            contact_email="campus@acmecorp.example",
            verification_status="VERIFIED",
            is_active=True,
            verified_by_user_id=tnp_admin_id,
            verified_at=now,
        )
        db.add(comp)
        db.flush()
    if not db.query(CompanyContact).filter(CompanyContact.company_id == comp.id).first():
        db.add(
            CompanyContact(
                company_id=comp.id,
                name=recruiter.full_name,
                email=recruiter.email,
                designation="Lead Campus Recruiter",
                is_primary=True,
            )
        )
    if not db.query(RecruiterAccount).filter(RecruiterAccount.user_id == recruiter.id).first():
        db.add(
            RecruiterAccount(
                institution_id=inst_id,
                user_id=recruiter.id,
                invited_by_user_id=tnp_admin_id,
                invitation_status="ACTIVE",
                title="Lead Campus Recruiter",
                is_active=True,
            )
        )
    db.add(
        CompanyRecruiterMembership(
            institution_id=inst_id,
            company_id=comp.id,
            user_id=recruiter.id,
            role_in_company="ADMIN_RECRUITER",
            can_manage_drives=True,
            can_shortlist=True,
            can_schedule_interviews=True,
            can_release_offers=True,
            is_active=True,
        )
    )
    db.flush()


def seed_demo_data(db: Session) -> None:
    """
    Create clearly labeled synthetic demonstration accounts and profiles if empty.
    Synthetic demo records always carry is_synthetic_demo=True.
    """
    ensure_skill_catalog_seeded(db)
    ensure_taxonomy_mappings_seeded(db)
    existing_inst = db.query(Institution).first()
    if existing_inst:
        s1 = db.query(User).filter(User.id == "user-student-1").first()
        if s1:
            _seed_demo_skill_profile(db, s1, existing_inst.name, "prof-demo-gh")
        r1 = db.query(User).filter(User.id == "user-recruiter-1").first()
        if r1:
            _ensure_demo_recruiter_company(db, r1, r1.institution_id, "user-tnp-1", datetime.now(timezone.utc))
        db.commit()
        return

    now = datetime.now(timezone.utc)

    inst_a = Institution(
        id="inst-demo-1",
        name="National Institute of Technology (Demo)",
        code="NIT-DEMO",
        domain="nitdemo.edu",
    )
    inst_b = Institution(
        id="inst-demo-2",
        name="Partner Engineering College (Demo)",
        code="PEC-DEMO",
        domain="pecdemo.edu",
    )
    db.add_all([inst_a, inst_b])
    db.flush()

    ensure_default_rules_and_thresholds(db, inst_a.id)
    ensure_default_rules_and_thresholds(db, inst_b.id)

    # Seed platform integrations registry status
    reg = get_default_registry()
    for p in reg.list_platforms():
        db.add(
            PlatformIntegration(
                platform=p["platform"],
                display_name=p["display_name"],
                adapter_name=f"{p['platform'].title()}Adapter",
                is_enabled=True,
                supports_official_api=p["supports_official_api"],
                supports_ownership_challenge=p["supports_ownership_challenge"],
                last_api_status="HEALTHY",
            )
        )

    demo_pw = hash_password("DemoPass123!")

    student1 = User(
        id="user-student-1",
        institution_id=inst_a.id,
        email="aarav.student@nitdemo.edu",
        full_name="Aarav Sharma (Synthetic Demo)",
        password_hash=demo_pw,
        role="student",
        student_roll_no="CS2026-042",
        department="Computer Science & Engineering",
        graduation_year=2026,
        is_synthetic_demo=True,
    )
    student2 = User(
        id="user-student-2",
        institution_id=inst_b.id,
        email="priya.student@pecdemo.edu",
        full_name="Priya Nair (Synthetic Demo)",
        password_hash=demo_pw,
        role="student",
        student_roll_no="IT2026-019",
        department="Information Technology",
        graduation_year=2026,
        is_synthetic_demo=True,
    )
    tnp_admin = User(
        id="user-tnp-1",
        institution_id=inst_a.id,
        email="tnp.admin@nitdemo.edu",
        full_name="Dr. Meera Iyer (T&P Admin Demo)",
        password_hash=demo_pw,
        role="tnp_admin",
        department="Training & Placement Cell",
        is_synthetic_demo=True,
    )
    recruiter = User(
        id="user-recruiter-1",
        institution_id=inst_a.id,
        email="talent.recruiter@acmecorp.example",
        full_name="Rohan Verma (Recruiter Demo)",
        password_hash=demo_pw,
        role="recruiter",
        department="Campus Hiring",
        is_synthetic_demo=True,
    )
    db.add_all([student1, student2, tnp_admin, recruiter])
    db.flush()
    _ensure_demo_recruiter_company(db, recruiter, inst_a.id, tnp_admin.id, now)

    # Synthetic multi-platform profiles for student1 demonstrating independent statuses & showcase control
    gh_acc = StudentPlatformAccount(
        id="prof-demo-gh",
        institution_id=inst_a.id,
        student_id=student1.id,
        submitted_url="https://github.com/aarav-demo-dev",
        normalized_url="https://github.com/aarav-demo-dev",
        platform="github",
        username="aarav-demo-dev",
        is_supported=True,
        verification_status="VERIFIED",
        processing_stage="COMPLETED",
        verification_level=3,
        verification_score=91.5,
        evidence_coverage=100.0,
        rule_version=1,
        status_explanation="Synthetic demo: Ownership verified via profile token; 7 original repositories with tests and READMEs.",
        ownership_status="VERIFIED",
        ownership_method="PUBLIC_PROFILE_TOKEN",
        ownership_challenge_token="SB-DEMO-GH91",
        ownership_evidence_ref="https://github.com/aarav-demo-dev",
        ownership_verified_at=now,
        last_verified_at=now,
        is_synthetic_demo=True,
    )
    cf_acc = StudentPlatformAccount(
        id="prof-demo-cf",
        institution_id=inst_a.id,
        student_id=student1.id,
        submitted_url="https://codeforces.com/profile/aarav_cf_demo",
        normalized_url="https://codeforces.com/profile/aarav_cf_demo",
        platform="codeforces",
        username="aarav_cf_demo",
        is_supported=True,
        verification_status="VERIFIED",
        processing_stage="COMPLETED",
        verification_level=3,
        verification_score=85.2,
        evidence_coverage=100.0,
        rule_version=1,
        status_explanation="Synthetic demo: Codeforces rating 1620 across 14 rated contests with consistent submission history.",
        ownership_status="VERIFIED",
        ownership_method="PUBLIC_PROFILE_TOKEN",
        ownership_challenge_token="SB-DEMO-CF85",
        ownership_evidence_ref="https://codeforces.com/profile/aarav_cf_demo",
        ownership_verified_at=now,
        last_verified_at=now,
        is_synthetic_demo=True,
    )
    lc_acc = StudentPlatformAccount(
        id="prof-demo-lc",
        institution_id=inst_a.id,
        student_id=student1.id,
        submitted_url="https://leetcode.com/u/aarav_lc_demo",
        normalized_url="https://leetcode.com/u/aarav_lc_demo",
        platform="leetcode",
        username="aarav_lc_demo",
        is_supported=True,
        verification_status="PARTIALLY_VERIFIED",
        processing_stage="COMPLETED",
        verification_level=2,
        verification_score=72.4,
        evidence_coverage=85.0,
        rule_version=1,
        status_explanation="Synthetic demo: Student-authorized LeetCode export analyzed; ownership confirmation pending T&P sign-off.",
        ownership_status="SELF_ATTESTED",
        ownership_method="STUDENT_AUTHORIZED_EXPORT",
        authorized_evidence={"total_solved": 215, "easy_solved": 85, "medium_solved": 105, "hard_solved": 25, "contest_rating": 1680, "recent_submissions_30d": 14},
        last_verified_at=now,
        is_synthetic_demo=True,
    )
    kg_acc = StudentPlatformAccount(
        id="prof-demo-kg",
        institution_id=inst_a.id,
        student_id=student1.id,
        submitted_url="https://www.kaggle.com/aaravmldemo",
        normalized_url="https://www.kaggle.com/aaravmldemo",
        platform="kaggle",
        username="aaravmldemo",
        is_supported=True,
        verification_status="UNVERIFIED",
        processing_stage="COMPLETED",
        verification_level=1,
        verification_score=44.0,
        evidence_coverage=60.0,
        rule_version=1,
        status_explanation="Synthetic demo: Score 44/100 below threshold (60); limited competition activity.",
        ownership_status="UNVERIFIED",
        ownership_method="MANUAL_OR_EXPORT_REQUIRED",
        last_verified_at=now,
        is_synthetic_demo=True,
    )
    li_acc = StudentPlatformAccount(
        id="prof-demo-li",
        institution_id=inst_a.id,
        student_id=student1.id,
        submitted_url="https://www.linkedin.com/in/aarav-sharma-demo",
        normalized_url="https://www.linkedin.com/in/aarav-sharma-demo",
        platform="linkedin",
        username="aarav-sharma-demo",
        is_supported=True,
        verification_status="NEEDS_REVIEW",
        processing_stage="COMPLETED",
        verification_level=2,
        verification_score=68.0,
        evidence_coverage=75.0,
        rule_version=1,
        status_explanation="Synthetic demo: Graduation year discrepancy flagged for T&P review.",
        ownership_status="SELF_ATTESTED",
        ownership_method="STUDENT_AUTHORIZED_EXPORT",
        authorized_evidence={"headline": "CS Undergrad", "institution_name": "National Institute of Technology (Demo)", "graduation_year": 2025, "experience_count": 2, "skills": ["Python", "FastAPI", "React"]},
        last_verified_at=now,
        is_synthetic_demo=True,
    )
    db.add_all([gh_acc, cf_acc, lc_acc, kg_acc, li_acc])
    db.flush()

    # Metrics for demo accounts
    demo_metrics = [
        ProfileMetric(profile_account_id=gh_acc.id, metric_name="ownership_verification", metric_value=1.0, metric_unit="boolean", normalized_score=100.0, source_platform="github", evidence_source="PUBLIC_PROFILE_TOKEN", evidence_url=gh_acc.normalized_url, confidence=1.0, collected_successfully=True),
        ProfileMetric(profile_account_id=gh_acc.id, metric_name="repository_quality", metric_value=7.0, metric_unit="source_repos", normalized_score=90.0, source_platform="github", evidence_source="synthetic_demo", evidence_url=gh_acc.normalized_url, confidence=0.95, collected_successfully=True),
        ProfileMetric(profile_account_id=gh_acc.id, metric_name="documentation_and_testing", metric_value=88.0, metric_unit="index_0_100", normalized_score=88.0, source_platform="github", evidence_source="synthetic_demo", evidence_url=gh_acc.normalized_url, confidence=0.9, collected_successfully=True),
        ProfileMetric(profile_account_id=cf_acc.id, metric_name="rating_progression", metric_value=1620.0, metric_unit="rating", normalized_score=84.0, source_platform="codeforces", evidence_source="synthetic_demo", evidence_url=cf_acc.normalized_url, confidence=1.0, collected_successfully=True),
        ProfileMetric(profile_account_id=cf_acc.id, metric_name="contest_participation", metric_value=14.0, metric_unit="contests", normalized_score=100.0, source_platform="codeforces", evidence_source="synthetic_demo", evidence_url=cf_acc.normalized_url, confidence=1.0, collected_successfully=True),
        ProfileMetric(profile_account_id=lc_acc.id, metric_name="problems_solved", metric_value=215.0, metric_unit="problems", normalized_score=86.0, source_platform="leetcode", evidence_source="student_authorized_export", evidence_url=lc_acc.normalized_url, confidence=0.75, collected_successfully=True),
        ProfileMetric(profile_account_id=kg_acc.id, metric_name="competition_participation", metric_value=1.0, metric_unit="competitions", normalized_score=20.0, source_platform="kaggle", evidence_source="synthetic_demo", evidence_url=kg_acc.normalized_url, confidence=0.75, collected_successfully=True),
        ProfileMetric(profile_account_id=kg_acc.id, metric_name="medals_and_achievements", metric_value=None, metric_unit="medals", normalized_score=None, source_platform="kaggle", evidence_source="unavailable", evidence_url=kg_acc.normalized_url, confidence=0.0, collected_successfully=False),
    ]
    db.add_all(demo_metrics)

    # Evidence & Anomaly for LinkedIn review item
    db.add(
        ProfileEvidence(
            profile_account_id=gh_acc.id,
            platform="github",
            evidence_type="synthetic_demo_snapshot",
            source_url=gh_acc.normalized_url,
            reliability="HIGH",
            collected_successfully=True,
            raw_payload={"note": "Synthetic demo profile dataset", "public_repos": 9, "source_repos": 7},
        )
    )
    db.add(
        ProfileAnomaly(
            profile_account_id=li_acc.id,
            anomaly_code="GRADUATION_YEAR_MISMATCH",
            severity="LOW",
            description="LinkedIn graduation year (2025) differs from student placement record (2026).",
            evidence_detail={"submitted": 2025, "registered": 2026},
        )
    )
    db.add(
        VerificationReview(
            institution_id=inst_a.id,
            profile_account_id=li_acc.id,
            requested_by_user_id=student1.id,
            review_type="ANOMALY_REVIEW",
            status="PENDING",
            student_notes="Synthetic demo: Submitted LinkedIn export shows 2025 due to dual-degree timeline.",
        )
    )

    # Showcase permissions enforcing recruiter rules
    perms = [
        ShowcasePermission(institution_id=inst_a.id, student_id=student1.id, profile_account_id=gh_acc.id, can_showcase_to_recruiter=True, showcase_as_verified=True, visibility_label="ALLOWED", policy_reason="VERIFIED profile eligible for recruiter showcase."),
        ShowcasePermission(institution_id=inst_a.id, student_id=student1.id, profile_account_id=cf_acc.id, can_showcase_to_recruiter=True, showcase_as_verified=True, visibility_label="ALLOWED", policy_reason="VERIFIED profile eligible for recruiter showcase."),
        ShowcasePermission(institution_id=inst_a.id, student_id=student1.id, profile_account_id=lc_acc.id, can_showcase_to_recruiter=False, showcase_as_verified=False, visibility_label="RESTRICTED", policy_reason="PARTIALLY_VERIFIED profile withheld from verified recruiter showcase."),
        ShowcasePermission(institution_id=inst_a.id, student_id=student1.id, profile_account_id=kg_acc.id, can_showcase_to_recruiter=False, showcase_as_verified=False, visibility_label="RESTRICTED", policy_reason="UNVERIFIED profile not eligible for recruiter showcase."),
        ShowcasePermission(institution_id=inst_a.id, student_id=student1.id, profile_account_id=li_acc.id, can_showcase_to_recruiter=False, showcase_as_verified=False, visibility_label="PENDING_REVIEW", policy_reason="Profile awaits T&P review."),
    ]
    db.add_all(perms)

    for acc in (gh_acc, cf_acc, lc_acc, kg_acc, li_acc):
        db.add(
            ProfileVerificationHistory(
                profile_account_id=acc.id,
                verification_status=acc.verification_status,
                verification_level=acc.verification_level,
                verification_score=acc.verification_score,
                evidence_coverage=acc.evidence_coverage,
                ownership_status=acc.ownership_status,
                rule_version=1,
                explanation=acc.status_explanation or "",
                snapshot={"synthetic_demo": True},
            )
        )
        save_individual_report(db, acc)

    save_consolidated_report(db, student1)
    _seed_demo_skill_profile(db, student1, inst_a.name, gh_acc.id)
    db.add(
        VerificationAuditLog(
            institution_id=inst_a.id,
            actor_user_id=tnp_admin.id,
            actor_role="tnp_admin",
            action="DEMO_DATASET_INITIALIZED",
            entity_type="institution",
            entity_id=inst_a.id,
            new_state={"synthetic_profiles": 5},
            reason="Initialized clearly labeled synthetic demo dataset for SkillBridge AI evaluation.",
        )
    )
    db.commit()
