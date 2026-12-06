from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.models.entities import ProfileMetric, StudentPlatformAccount, User
from app.models.enums import (
    SkillConfirmationStatus,
    SkillEvidenceStatus,
    VerificationStatus,
)
from app.models.skill_models import (
    GitHubProjectAnalysis,
    GitHubRepositorySnapshot,
    SkillEvidence,
    SkillExtractionRun,
    SkillProficiencyHistory,
    StudentProfile,
    StudentProject,
    StudentResume,
    StudentSkill,
)
from app.services.skills.completeness import compute_profile_completeness
from app.services.skills.dictionaries import (
    ensure_skill_catalog_seeded,
    extract_skills_from_text,
    get_or_create_skill,
    normalize_skill_name,
)
from app.services.skills.proficiency import estimate_skill_proficiency


def _add_candidate(
    candidates: dict[str, list[dict[str, Any]]],
    raw_skill: str,
    evidence: dict[str, Any],
) -> None:
    canonical, _ = normalize_skill_name(raw_skill)
    if not canonical:
        return
    candidates.setdefault(canonical, []).append(evidence)


def run_skill_extraction_pipeline(
    db: Session,
    student: User,
    assessment_inputs: list[dict[str, Any]] | None = None,
) -> SkillExtractionRun:
    """
    Central deterministic Skill Extraction Engine combining:
    1. Student profile manual inputs & certifications/internships
    2. Uploaded & non-revoked Resumes
    3. GitHub repository snapshots & project analysis
    4. Manually added StudentProjects & technologies
    5. Verified external platform profiles (Codeforces, LeetCode, Kaggle, HackerRank)
    6. Assessment results (when provided)

    Preserves student rejections/confirmations and never alters original system evidence records.
    """
    ensure_skill_catalog_seeded(db)
    run = SkillExtractionRun(
        institution_id=student.institution_id,
        student_id=student.id,
        status="PROCESSING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()

    sources_processed: list[str] = []
    candidates: dict[str, list[dict[str, Any]]] = {}

    try:
        # 1. Student Profile manual skills, certifications, internships, achievements
        profile = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()
        if profile:
            sources_processed.append("student_input")
            manual = profile.manual_skills or {}
            for group_key in (
                "programming_languages",
                "frameworks",
                "databases",
                "development_tools",
                "core_cs_subjects",
            ):
                for item in manual.get(group_key) or []:
                    _add_candidate(
                        candidates,
                        str(item),
                        {
                            "evidence_source": "student_input",
                            "evidence_reference": f"student_profile:{profile.id}",
                            "evidence_description": f"Declared by student under {group_key.replace('_', ' ')}.",
                            "source_reliability": "LOW",
                            "extraction_confidence": 0.80,
                            "verification_status": SkillEvidenceStatus.STUDENT_PROVIDED.value,
                            "raw_metadata": {"group": group_key},
                        },
                    )

            for cert in profile.certifications or []:
                cert_text = cert if isinstance(cert, str) else f"{cert.get('name', '')} {cert.get('issuer', '')}"
                for sk, _ in extract_skills_from_text(cert_text):
                    _add_candidate(
                        candidates,
                        sk,
                        {
                            "evidence_source": "certification",
                            "evidence_reference": cert.get("url") if isinstance(cert, dict) else f"certification:{profile.id}",
                            "evidence_description": f"Listed in certification record: {cert_text[:180]}",
                            "source_reliability": "MEDIUM",
                            "extraction_confidence": 0.80,
                            "verification_status": SkillEvidenceStatus.STUDENT_PROVIDED.value,
                            "raw_metadata": {"certification": cert_text[:200]},
                        },
                    )

            for intern in profile.internships or []:
                intern_text = intern if isinstance(intern, str) else f"{intern.get('role', '')} {intern.get('description', '')}"
                for sk, _ in extract_skills_from_text(intern_text):
                    _add_candidate(
                        candidates,
                        sk,
                        {
                            "evidence_source": "student_input",
                            "evidence_reference": f"internship:{profile.id}",
                            "evidence_description": f"Mentioned in internship entry: {intern_text[:180]}",
                            "source_reliability": "LOW",
                            "extraction_confidence": 0.72,
                            "verification_status": SkillEvidenceStatus.STUDENT_PROVIDED.value,
                            "raw_metadata": {"internship": True},
                        },
                    )

        # 2. Resumes (use confirmed_payload if confirmed, else parsed_payload)
        resumes = (
            db.query(StudentResume)
            .filter(StudentResume.student_id == student.id, StudentResume.is_revoked.is_(False))
            .order_by(StudentResume.uploaded_at.desc())
            .all()
        )
        if resumes:
            sources_processed.append("resume")
            latest_resume = resumes[0]
            payload = latest_resume.confirmed_payload or latest_resume.parsed_payload or {}
            for sk_item in payload.get("skills") or []:
                skill_name = sk_item.get("skill") if isinstance(sk_item, dict) else str(sk_item)
                conf = float(sk_item.get("confidence", 0.85)) if isinstance(sk_item, dict) else 0.80
                _add_candidate(
                    candidates,
                    skill_name,
                    {
                        "evidence_source": "resume",
                        "evidence_reference": f"resume:{latest_resume.id}",
                        "evidence_description": f"Extracted from uploaded resume '{latest_resume.original_filename}'.",
                        "source_reliability": "LOW",
                        "extraction_confidence": conf,
                        "verification_status": SkillEvidenceStatus.STUDENT_PROVIDED.value,
                        "raw_metadata": {"filename": latest_resume.original_filename},
                    },
                )

        # 3. GitHub Repository Snapshots & Project Analysis
        gh_snaps = (
            db.query(GitHubRepositorySnapshot, GitHubProjectAnalysis)
            .outerjoin(GitHubProjectAnalysis, GitHubProjectAnalysis.snapshot_id == GitHubRepositorySnapshot.id)
            .filter(GitHubRepositorySnapshot.student_id == student.id)
            .all()
        )
        if gh_snaps:
            sources_processed.append("github")
            # Check whether student's GitHub account itself passed ownership verification
            gh_account = (
                db.query(StudentPlatformAccount)
                .filter(
                    StudentPlatformAccount.student_id == student.id,
                    StudentPlatformAccount.platform == "github",
                )
                .first()
            )
            gh_verified = bool(
                gh_account
                and gh_account.verification_status == VerificationStatus.VERIFIED.value
                and gh_account.ownership_status in ("VERIFIED", "MANUAL_VERIFIED")
            )
            for snap, analysis in gh_snaps:
                if snap.is_fork:
                    # Do not attribute forked template repositories as verified personal skill mastery
                    continue
                detected_techs = set(snap.manifest_technologies or [])
                if analysis:
                    detected_techs.update(analysis.detected_technologies or [])
                for lang_name in (snap.languages_bytes or {}).keys():
                    detected_techs.add(lang_name)

                for tech in detected_techs:
                    # Separate account verification from individual skill verification:
                    # Skill is VERIFIED if GitHub ownership is verified AND repo has README/tests/manifest depth;
                    # otherwise SYSTEM_DETECTED.
                    has_depth = snap.has_readme or snap.has_tests or bool(snap.manifest_technologies)
                    ver_status = (
                        SkillEvidenceStatus.VERIFIED.value
                        if (gh_verified and has_depth)
                        else SkillEvidenceStatus.SYSTEM_DETECTED.value
                    )
                    _add_candidate(
                        candidates,
                        tech,
                        {
                            "evidence_source": "github",
                            "evidence_reference": snap.repo_url,
                            "evidence_description": (
                                f"Detected in GitHub repository '{snap.repo_name}' ({analysis.project_category if analysis else 'Repository'})."
                            ),
                            "source_reliability": "HIGH" if gh_verified else "MEDIUM",
                            "extraction_confidence": 0.92 if has_depth else 0.78,
                            "verification_status": ver_status,
                            "raw_metadata": {
                                "repo_name": snap.repo_name,
                                "has_documentation": snap.has_readme,
                                "has_tests": snap.has_tests,
                                "primary_language": snap.primary_language,
                            },
                        },
                    )

        # 4. Student Projects
        projects = db.query(StudentProject).filter(StudentProject.student_id == student.id).all()
        if projects:
            sources_processed.append("project")
            for proj in projects:
                for tech_row in proj.technologies:
                    has_ref = bool(proj.repository_url or proj.live_deployment_url)
                    _add_candidate(
                        candidates,
                        tech_row.normalized_skill_name,
                        {
                            "evidence_source": "project",
                            "evidence_reference": proj.repository_url or proj.live_deployment_url or f"project:{proj.id}",
                            "evidence_description": f"Used in documented project '{proj.title}'.",
                            "source_reliability": "MEDIUM" if has_ref else "LOW",
                            "extraction_confidence": tech_row.confidence,
                            "verification_status": (
                                SkillEvidenceStatus.PARTIALLY_SUPPORTED.value
                                if has_ref
                                else SkillEvidenceStatus.STUDENT_PROVIDED.value
                            ),
                            "raw_metadata": {
                                "project_id": proj.id,
                                "has_documentation": proj.has_documentation,
                                "has_tests": proj.has_tests,
                                "has_live_deployment": proj.has_live_deployment,
                            },
                        },
                    )

        # 5. External Verified Platform Profiles (reuse Profile Verification Agent records!)
        ext_accounts = (
            db.query(StudentPlatformAccount)
            .filter(StudentPlatformAccount.student_id == student.id)
            .all()
        )
        if ext_accounts:
            sources_processed.append("external_profile")
            for acc in ext_accounts:
                is_verified_acc = acc.verification_status == VerificationStatus.VERIFIED.value
                is_partial_acc = acc.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value
                if not (is_verified_acc or is_partial_acc):
                    continue
                ev_status = (
                    SkillEvidenceStatus.VERIFIED.value
                    if is_verified_acc
                    else SkillEvidenceStatus.PARTIALLY_SUPPORTED.value
                )
                rel = "HIGH" if is_verified_acc else "MEDIUM"

                if acc.platform in ("codeforces", "leetcode", "codechef"):
                    metrics = (
                        db.query(ProfileMetric)
                        .filter(ProfileMetric.profile_account_id == acc.id)
                        .all()
                    )
                    rating_val = next(
                        (m.metric_value for m in metrics if m.metric_name in ("rating_progression", "contest_rating", "contest_performance") and m.metric_value is not None),
                        None,
                    )
                    _add_candidate(
                        candidates,
                        "Data Structures and Algorithms",
                        {
                            "evidence_source": "external_profile",
                            "evidence_reference": acc.normalized_url,
                            "evidence_description": (
                                f"Verified {acc.platform.title()} competitive programming activity"
                                + (f" (rating: {int(rating_val)})." if rating_val else ".")
                            ),
                            "source_reliability": rel,
                            "extraction_confidence": 0.90 if is_verified_acc else 0.75,
                            "verification_status": ev_status,
                            "raw_metadata": {
                                "platform": acc.platform,
                                "verified_contest_or_assessment": is_verified_acc,
                                "expert_signal": bool(is_verified_acc and rating_val and rating_val >= 1600),
                            },
                        },
                    )
                elif acc.platform == "kaggle":
                    for ml_sk in ("Machine Learning", "Data Science", "Python"):
                        _add_candidate(
                            candidates,
                            ml_sk,
                            {
                                "evidence_source": "external_profile",
                                "evidence_reference": acc.normalized_url,
                                "evidence_description": f"{acc.platform.title()} notebooks/competitions evidence.",
                                "source_reliability": rel,
                                "extraction_confidence": 0.80,
                                "verification_status": ev_status,
                                "raw_metadata": {"platform": "kaggle"},
                            },
                        )

        # 6. Optional Assessment Evidence
        if assessment_inputs:
            sources_processed.append("assessment")
            for item in assessment_inputs:
                sk_name = item.get("skill")
                score = float(item.get("score", 0))
                if sk_name:
                    _add_candidate(
                        candidates,
                        sk_name,
                        {
                            "evidence_source": "assessment",
                            "evidence_reference": item.get("assessment_id") or "skillbridge_assessment",
                            "evidence_description": f"SkillBridge Assessment '{item.get('title', 'Technical Evaluation')}' score: {score}/100.",
                            "source_reliability": item.get("source_reliability", "MEDIUM"),
                            "extraction_confidence": float(item.get("extraction_confidence", 0.78)),
                            "verification_status": item.get(
                                "verification_status",
                                SkillEvidenceStatus.PARTIALLY_SUPPORTED.value,
                            ),
                            "raw_metadata": {
                                "score": score,
                                "internal_assessment": True,
                                "verified_contest_or_assessment": bool(item.get("is_externally_proctored", False)),
                                "expert_signal": bool(item.get("is_externally_proctored", False) and score >= 85),
                            },
                        },
                    )

        # Persist StudentSkill & SkillEvidence without duplicate skills or overwriting student edits/rejections
        now = datetime.now(timezone.utc)
        detected_count = 0
        updated_count = 0

        for canonical_name, ev_list in candidates.items():
            skill_obj = get_or_create_skill(db, canonical_name)
            st_skill = (
                db.query(StudentSkill)
                .filter(
                    StudentSkill.student_id == student.id,
                    StudentSkill.skill_id == skill_obj.id,
                )
                .first()
            )
            is_new = st_skill is None
            prev_prof = st_skill.proficiency_level if st_skill else None

            if is_new:
                st_skill = StudentSkill(
                    institution_id=student.institution_id,
                    student_id=student.id,
                    skill_id=skill_obj.id,
                    category_id=skill_obj.category_id,
                    confirmation_status=SkillConfirmationStatus.PENDING.value,
                    is_active=True,
                    is_synthetic_demo=student.is_synthetic_demo,
                )
                db.add(st_skill)
                db.flush()
                detected_count += 1
            else:
                updated_count += 1

            # Replace only non-student-custom system evidence on refresh (preserving original semantics)
            db.query(SkillEvidence).filter(
                SkillEvidence.student_skill_id == st_skill.id,
                SkillEvidence.is_system_original.is_(True),
                SkillEvidence.evidence_source != "assessment",
            ).delete()

            for ev in ev_list:
                db.add(
                    SkillEvidence(
                        student_skill_id=st_skill.id,
                        student_id=student.id,
                        skill_id=skill_obj.id,
                        evidence_source=ev["evidence_source"],
                        evidence_reference=ev.get("evidence_reference"),
                        evidence_description=ev["evidence_description"],
                        source_reliability=ev["source_reliability"],
                        extraction_confidence=ev["extraction_confidence"],
                        verification_status=ev["verification_status"],
                        student_confirmation_status=st_skill.confirmation_status,
                        raw_metadata=ev.get("raw_metadata"),
                        is_system_original=True,
                        is_revoked=False,
                        collected_at=now,
                    )
                )
            db.flush()

            # Load all active evidence (including preserved assessments & student-added evidence)
            all_ev_rows = (
                db.query(SkillEvidence)
                .filter(
                    SkillEvidence.student_skill_id == st_skill.id,
                    SkillEvidence.is_revoked.is_(False),
                )
                .all()
            )
            ev_dicts = [
                {
                    "evidence_source": r.evidence_source,
                    "source_reliability": r.source_reliability,
                    "extraction_confidence": r.extraction_confidence,
                    "verification_status": r.verification_status,
                    "raw_metadata": r.raw_metadata,
                    "is_revoked": r.is_revoked,
                }
                for r in all_ev_rows
            ]
            cat_slug = skill_obj.category.slug if skill_obj.category else "other-technical"
            est = estimate_skill_proficiency(cat_slug, ev_dicts)

            st_skill.evidence_confidence = est.evidence_confidence
            st_skill.evidence_status = est.evidence_status
            st_skill.evidence_count = len(all_ev_rows)
            st_skill.sources = sorted({r.evidence_source for r in all_ev_rows})
            st_skill.proficiency_explanation = est.explanation
            st_skill.last_extracted_at = now

            # Preserve student proficiency override if student explicitly edited it; otherwise update estimate
            if st_skill.student_proficiency_override:
                st_skill.proficiency_level = st_skill.student_proficiency_override
            else:
                st_skill.proficiency_level = est.proficiency_level

            if prev_prof != st_skill.proficiency_level:
                db.add(
                    SkillProficiencyHistory(
                        student_skill_id=st_skill.id,
                        student_id=student.id,
                        previous_proficiency=prev_prof,
                        new_proficiency=st_skill.proficiency_level,
                        evidence_confidence=est.evidence_confidence,
                        evidence_status=est.evidence_status,
                        explanation=est.explanation,
                        trigger="EXTRACTION",
                    )
                )

        completeness = compute_profile_completeness(db, student, persist_history=True)

        run.status = "COMPLETED"
        run.sources_processed = sources_processed
        run.skills_detected_count = detected_count
        run.skills_updated_count = updated_count
        run.summary_payload = {
            "total_unique_skills": len(candidates),
            "completeness_percentage": completeness["completeness_percentage"],
        }
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run

    except Exception as exc:
        db.rollback()
        run.status = "FAILED"
        run.error_message = str(exc)
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        raise
