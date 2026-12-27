from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
from io import BytesIO, StringIO
import json
from statistics import median
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape
import zipfile

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.assessment_models import AssessmentAttempt
from app.models.credentials_models import (
    AccreditationPack,
    ReportExportRecord,
    VerifiableCredentialRecord,
)
from app.models.drive_management_models import PlacementOffer, StudentApplication
from app.models.eligibility_models import EligibilityEvaluation, PlacementDrive
from app.models.entities import Institution, StudentPlatformAccount, User
from app.models.gap_models import JobDescription, SkillGapAnalysis
from app.models.governance_models import (
    GovernanceAuditIntegrityCheck,
    GovernanceFairnessRun,
)
from app.models.learning_models import LearningPath
from app.models.skill_models import (
    Skill,
    StudentAcademicDetail,
    StudentProfile,
    StudentProject,
    StudentSkill,
)
from app.services.analytics.eda_service import compute_historical_placement_eda
from app.services.gap.analytics import compute_industry_and_cohort_analytics
from app.services.governance.audit_service import record_governance_event
from app.services.tnp.dashboard_service import (
    _extract_numeric_lpa,
    compute_placement_outcomes,
    compute_tnp_dashboard,
)


def _col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def build_xlsx_workbook(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    """Build a standard multi-sheet OOXML .xlsx workbook using Python stdlib zipfile."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )

        sheet_overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            f"{sheet_overrides}</Types>",
        )

        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            "</styleSheet>",
        )

        wb_sheets = []
        wb_rels = [
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        ]

        for idx, (sheet_name, rows) in enumerate(sheets, start=1):
            safe_name = xml_escape(sheet_name[:31] or f"Sheet{idx}")
            wb_sheets.append(f'<sheet name="{safe_name}" sheetId="{idx}" r:id="rId{idx}"/>')
            wb_rels.append(
                f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>'
            )

            row_xmls = []
            for r_idx, row in enumerate(rows, start=1):
                cells = []
                for c_idx, val in enumerate(row, start=1):
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cells.append(f'<c r="{ref}"><v>{val}</v></c>')
                    else:
                        txt = xml_escape("" if val is None else str(val))
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
                row_xmls.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

            ws_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{''.join(row_xmls)}</sheetData>"
                "</worksheet>"
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", ws_xml)

        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{''.join(wb_rels)}</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{''.join(wb_sheets)}</sheets></workbook>",
        )

    return buf.getvalue()


def _payload_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def generate_student_readiness_report(
    db: Session,
    *,
    student: User,
    actor: User,
    include_unverified_skills: bool = True,
) -> ReportExportRecord:
    """Aggregate all verified & declared student records into an evidence-backed readiness report."""
    inst = db.query(Institution).filter(Institution.id == student.institution_id).first()
    acad = (
        db.query(StudentAcademicDetail)
        .filter(StudentAcademicDetail.student_id == student.id)
        .first()
    )
    prof = db.query(StudentProfile).filter(StudentProfile.student_id == student.id).first()

    skills_q = db.query(StudentSkill).filter(
        StudentSkill.student_id == student.id, StudentSkill.is_active.is_(True)
    )
    if not include_unverified_skills:
        skills_q = skills_q.filter(StudentSkill.evidence_status == "VERIFIED")
    st_skills = skills_q.all()
    skill_lookup = {s.id: s.canonical_name for s in db.query(Skill).all()}

    accounts = (
        db.query(StudentPlatformAccount)
        .filter(StudentPlatformAccount.student_id == student.id)
        .all()
    )
    projects = (
        db.query(StudentProject)
        .filter(StudentProject.student_id == student.id)
        .all()
    )
    gaps = (
        db.query(SkillGapAnalysis)
        .filter(SkillGapAnalysis.student_id == student.id, SkillGapAnalysis.is_latest.is_(True))
        .all()
    )
    paths = db.query(LearningPath).filter(LearningPath.student_id == student.id).all()
    attempts = (
        db.query(AssessmentAttempt)
        .filter(AssessmentAttempt.student_id == student.id, AssessmentAttempt.status == "SUBMITTED")
        .all()
    )
    eligs = (
        db.query(EligibilityEvaluation)
        .filter(EligibilityEvaluation.student_id == student.id, EligibilityEvaluation.is_latest.is_(True))
        .all()
    )
    apps = (
        db.query(StudentApplication)
        .filter(StudentApplication.student_id == student.id, StudentApplication.status != "WITHDRAWN")
        .all()
    )
    offers = db.query(PlacementOffer).filter(PlacementOffer.student_id == student.id).all()
    vcs = (
        db.query(VerifiableCredentialRecord)
        .filter(VerifiableCredentialRecord.student_id == student.id)
        .all()
    )

    verified_skills_list = [
        {
            "skill_name": skill_lookup.get(s.skill_id, s.skill_id),
            "proficiency": s.proficiency_level,
            "evidence_status": s.evidence_status,
            "confidence": round(float(s.evidence_confidence or 0.0), 2),
        }
        for s in st_skills
    ]

    manifest = [
        {"module": "Profile & Academics", "records": 1 if prof else 0, "cgpa": acad.cgpa if acad else None},
        {"module": "Technical Skills", "total": len(st_skills), "verified": sum(1 for s in st_skills if s.evidence_status == "VERIFIED")},
        {"module": "External Profiles", "total": len(accounts), "verified": sum(1 for a in accounts if a.verification_status == "VERIFIED")},
        {"module": "Projects", "total": len(projects)},
        {"module": "Assessments", "submitted": len(attempts)},
        {"module": "Learning Paths", "count": len(paths)},
        {"module": "Placement Eligibility", "evaluated_drives": len(eligs)},
        {"module": "Placement Offers", "count": len(offers)},
        {"module": "Verifiable Credentials", "issued": sum(1 for v in vcs if v.status == "ISSUED")},
    ]

    payload: dict[str, Any] = {
        "report_type": "STUDENT_READINESS",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "institution_name": inst.name if inst else student.institution_id,
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "email": student.email,
            "student_roll_no": student.student_roll_no,
            "department": (acad.department if acad and acad.department else student.department),
            "graduation_year": (acad.graduation_year if acad and acad.graduation_year else student.graduation_year),
            "is_synthetic_demo": student.is_synthetic_demo,
        },
        "academics": {
            "cgpa": acad.cgpa if acad else None,
            "cgpa_scale": acad.cgpa_scale if acad else 10.0,
            "active_backlogs": acad.active_backlogs if acad else None,
            "academic_verified": acad.academic_verified if acad else False,
        },
        "profile_completeness_pct": float(prof.completeness_percentage) if prof and prof.completeness_percentage is not None else 0.0,
        "skills": verified_skills_list,
        "external_profiles": [
            {
                "platform": a.platform,
                "url": a.normalized_url,
                "status": a.verification_status,
                "score": a.verification_score,
                "ownership": a.ownership_status,
            }
            for a in accounts
        ],
        "skill_gap_analyses": [
            {
                "target_role": g.target_role_title,
                "role_match_score": g.role_match_score,
                "mandatory_coverage_pct": g.mandatory_coverage_pct,
                "evidence_coverage_pct": g.evidence_coverage_pct,
            }
            for g in gaps
        ],
        "learning_paths": [
            {
                "target_role": lp.target_role,
                "status": lp.status,
                "progress_pct": lp.overall_progress_pct,
                "version": lp.current_version,
            }
            for lp in paths
        ],
        "assessments": [
            {
                "title": at.title,
                "type": at.assessment_type,
                "percentage": at.percentage,
                "difficulty": at.difficulty_selected,
            }
            for at in attempts
        ],
        "placement_summary": {
            "eligibility_checks": len(eligs),
            "eligible_drives": sum(1 for e in eligs if e.status in {"ELIGIBLE", "CONDITIONALLY_ELIGIBLE"}),
            "applications_submitted": len(apps),
            "offers": [
                {"company": o.company_name, "role": o.role_title, "status": o.offer_status}
                for o in offers
            ],
        },
        "verifiable_credentials": [
            {
                "id": v.id,
                "title": v.title,
                "achievement_type": v.achievement_type,
                "status": v.status,
                "credential_hash": v.credential_hash,
            }
            for v in vcs
        ],
        "disclaimer": "Generated strictly from persisted SkillBridge AI evidence records. Self-reported items remain clearly separated from verified evidence.",
    }

    chk = _payload_sha256(payload)
    rec = ReportExportRecord(
        institution_id=student.institution_id,
        report_category="STUDENT_READINESS",
        title=f"Student Readiness Report — {student.full_name}",
        student_id=student.id,
        filters_json={"include_unverified_skills": include_unverified_skills},
        report_payload_json=payload,
        evidence_manifest_json=manifest,
        checksum_sha256=chk,
        status="GENERATED",
        generated_by_user_id=actor.id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    record_governance_event(
        db,
        institution_id=student.institution_id,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="GENERATED_STUDENT_READINESS_REPORT",
        entity_type="report_export_record",
        entity_id=rec.id,
        source_module="REPORTS_AND_CREDENTIALS",
        after_state={"student_id": student.id, "checksum_sha256": chk},
    )
    return rec


def generate_institutional_placement_report(
    db: Session,
    *,
    admin: User,
    report_category: str = "INSTITUTIONAL_PLACEMENT",
    title: Optional[str] = None,
    graduation_year: Optional[int] = None,
    department: Optional[str] = None,
    include_synthetic_demo: bool = False,
) -> ReportExportRecord:
    """Create institutional/department placement & cohort comparison report using real persisted tables."""
    inst_id = admin.institution_id
    inst = db.query(Institution).filter(Institution.id == inst_id).first()
    dash = compute_tnp_dashboard(db, inst_id, batch=graduation_year, branch=department)
    outcomes = compute_placement_outcomes(db, inst_id, batch=graduation_year, branch=department)
    eda = compute_historical_placement_eda(
        db,
        institution_id=inst_id,
        include_synthetic_demo=include_synthetic_demo,
        branch=department,
        graduation_year=graduation_year,
    )
    gaps = compute_industry_and_cohort_analytics(
        db, inst_id, department=department, graduation_year=graduation_year
    )

    payload: dict[str, Any] = {
        "report_type": report_category,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "institution_name": inst.name if inst else inst_id,
        "filters": {
            "graduation_year": graduation_year,
            "department": department,
            "include_synthetic_demo": include_synthetic_demo,
        },
        "placement_overview": dash["placement_overview"],
        "recruitment_overview": dash["recruitment_overview"],
        "official_outcomes": outcomes.get("summary", {}),
        "cohort_breakdown": eda["cohorts"],
        "top_missing_industry_skills": gaps["frequently_missing_in_cohort"][:10],
        "disclaimer": (
            "Computed strictly from persisted non-mock institutional records. "
            f"Synthetic demo students excluded: {eda['excluded_synthetic_demo_students']}."
        ),
    }
    manifest = [
        {"section": "Cohorts Analyzed", "count": len(eda["cohorts"])},
        {"section": "Non-Mock Drives", "count": eda["funnel"]["total_non_mock_drives"]},
        {"section": "Unique Students Placed", "count": eda["funnel"]["unique_students_with_offers"]},
    ]
    chk = _payload_sha256(payload)
    rec = ReportExportRecord(
        institution_id=inst_id,
        report_category=report_category,
        title=(title or f"{report_category.replace('_', ' ').title()}").strip(),
        filters_json=payload["filters"],
        report_payload_json=payload,
        evidence_manifest_json=manifest,
        checksum_sha256=chk,
        status="GENERATED",
        generated_by_user_id=admin.id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    record_governance_event(
        db,
        institution_id=inst_id,
        actor_user_id=admin.id,
        actor_role=admin.role,
        action="GENERATED_INSTITUTIONAL_REPORT",
        entity_type="report_export_record",
        entity_id=rec.id,
        source_module="REPORTS_AND_CREDENTIALS",
        after_state={"report_category": report_category, "checksum_sha256": chk},
    )
    return rec


def generate_accreditation_pack(
    db: Session,
    *,
    admin: User,
    framework: str = "NAAC",
    academic_year: str = "2025-26",
    title: Optional[str] = None,
    include_synthetic_demo: bool = False,
) -> AccreditationPack:
    """Assemble evidence-backed accreditation dataset for NAAC / NBA / NIRF / AICTE workflows."""
    inst_id = admin.institution_id
    inst = db.query(Institution).filter(Institution.id == inst_id).first()
    eda = compute_historical_placement_eda(
        db, institution_id=inst_id, include_synthetic_demo=include_synthetic_demo
    )
    gaps = compute_industry_and_cohort_analytics(db, inst_id)

    stu_q = db.query(User).filter(
        User.institution_id == inst_id, User.role == "student", User.is_active.is_(True)
    )
    if not include_synthetic_demo:
        stu_q = stu_q.filter(User.is_synthetic_demo.is_(False))
    students = stu_q.all()
    student_ids = [s.id for s in students]

    verified_accounts = (
        db.query(StudentPlatformAccount)
        .filter(
            StudentPlatformAccount.institution_id == inst_id,
            StudentPlatformAccount.student_id.in_(student_ids) if student_ids else False,
            StudentPlatformAccount.verification_status == "VERIFIED",
        )
        .count()
        if student_ids
        else 0
    )
    verified_skills = (
        db.query(StudentSkill)
        .filter(
            StudentSkill.institution_id == inst_id,
            StudentSkill.student_id.in_(student_ids) if student_ids else False,
            StudentSkill.evidence_status == "VERIFIED",
            StudentSkill.is_active.is_(True),
        )
        .count()
        if student_ids
        else 0
    )
    submitted_assessments = (
        db.query(AssessmentAttempt)
        .filter(
            AssessmentAttempt.institution_id == inst_id,
            AssessmentAttempt.student_id.in_(student_ids) if student_ids else False,
            AssessmentAttempt.status == "SUBMITTED",
        )
        .count()
        if student_ids
        else 0
    )
    issued_vcs = (
        db.query(VerifiableCredentialRecord)
        .filter(
            VerifiableCredentialRecord.institution_id == inst_id,
            VerifiableCredentialRecord.status == "ISSUED",
        )
        .count()
    )
    jds_count = (
        db.query(JobDescription)
        .filter(JobDescription.institution_id == inst_id, JobDescription.is_active.is_(True))
        .count()
    )
    latest_integrity = (
        db.query(GovernanceAuditIntegrityCheck)
        .filter(GovernanceAuditIntegrityCheck.institution_id == inst_id)
        .order_by(GovernanceAuditIntegrityCheck.checked_at.desc())
        .first()
    )
    fairness_runs_count = (
        db.query(GovernanceFairnessRun)
        .filter(GovernanceFairnessRun.institution_id == inst_id)
        .count()
    )

    total_stu = len(students)
    placed_stu = eda["funnel"]["unique_students_with_offers"]
    placement_rate_pct = round((placed_stu / total_stu) * 100.0, 2) if total_stu > 0 else None

    accepted_offers = (
        db.query(PlacementOffer)
        .filter(
            PlacementOffer.institution_id == inst_id,
            PlacementOffer.student_id.in_(student_ids) if student_ids else False,
            PlacementOffer.offer_status == "ACCEPTED",
        )
        .all()
        if student_ids
        else []
    )
    ctc_values: list[float] = []
    for off in accepted_offers:
        parsed_lpa = _extract_numeric_lpa(off.compensation_details)
        if parsed_lpa is not None:
            ctc_values.append(parsed_lpa)
    median_ctc_val: Any = round(median(ctc_values), 2) if ctc_values else "NOT_MEASURABLE"
    highest_ctc_val: Any = round(max(ctc_values), 2) if ctc_values else "NOT_MEASURABLE"
    lowest_ctc_val: Any = round(min(ctc_values), 2) if ctc_values else "NOT_MEASURABLE"

    data_gaps: list[str] = []
    if total_stu == 0:
        data_gaps.append("INSUFFICIENT_DATA: 0 non-demo active students found in this institution.")
    if eda["funnel"]["total_non_mock_drives"] == 0:
        data_gaps.append("No non-mock placement drives recorded.")
    if latest_integrity is None:
        data_gaps.append("Audit hash-chain verification has not yet been executed for this filing.")
    if not ctc_values:
        data_gaps.append(
            "Median/highest numeric CTC is marked NOT_MEASURABLE because no accepted offers contain parseable numeric compensation data."
        )
    elif len(ctc_values) < len(accepted_offers):
        data_gaps.append(
            f"Compensation stats reflect {len(ctc_values)} of {len(accepted_offers)} accepted offers with parseable numeric CTC values."
        )

    criteria = [
        {
            "code": f"{framework}-C1",
            "name": "Curriculum & Industry Skill Alignment",
            "metrics": {
                "ingested_industry_jds": jds_count,
                "verified_student_skills": verified_skills,
            },
            "status": "EVIDENCE_AVAILABLE" if (jds_count > 0 or verified_skills > 0) else "INSUFFICIENT_DATA",
        },
        {
            "code": f"{framework}-C2",
            "name": "Competency Assessment & Readiness Development",
            "metrics": {
                "submitted_assessments": submitted_assessments,
                "verified_external_profiles": verified_accounts,
                "issued_verifiable_credentials": issued_vcs,
            },
            "status": "EVIDENCE_AVAILABLE" if (submitted_assessments > 0 or issued_vcs > 0) else "INSUFFICIENT_DATA",
        },
        {
            "code": f"{framework}-C5",
            "name": "Student Progression & Verified Placement Outcomes",
            "metrics": {
                "eligible_registered_students": total_stu,
                "unique_applicants": eda["funnel"]["unique_applicant_students"],
                "unique_placed_students": placed_stu,
                "placement_rate_pct": placement_rate_pct,
                "offers_accepted": eda["funnel"]["offers_accepted"],
                "median_ctc": median_ctc_val,
                "highest_ctc": highest_ctc_val,
                "lowest_ctc": lowest_ctc_val,
                "ctc_unit": "LPA" if ctc_values else None,
                "ctc_sample_size": len(ctc_values),
            },
            "status": "EVIDENCE_AVAILABLE" if total_stu > 0 else "INSUFFICIENT_DATA",
        },
        {
            "code": f"{framework}-C7",
            "name": "Governance, Auditability & Fairness Screening",
            "metrics": {
                "audit_chain_status": latest_integrity.status if latest_integrity else "NOT_YET_VERIFIED",
                "fairness_analyses_completed": fairness_runs_count,
            },
            "status": "EVIDENCE_AVAILABLE" if (latest_integrity or fairness_runs_count > 0) else "INSUFFICIENT_DATA",
        },
    ]

    summary = {
        "institution_name": inst.name if inst else inst_id,
        "framework": framework,
        "academic_year": academic_year,
        "total_students": total_stu,
        "unique_placed_students": placed_stu,
        "placement_rate_pct": placement_rate_pct,
        "median_ctc": median_ctc_val,
        "highest_ctc": highest_ctc_val,
        "ctc_sample_size": len(ctc_values),
        "verified_skills_count": verified_skills,
        "issued_credentials_count": issued_vcs,
        "audit_integrity": latest_integrity.status if latest_integrity else "NOT_YET_VERIFIED",
        "top_cohort_gaps_count": len(gaps["frequently_missing_in_cohort"]),
    }
    evidence_index = [
        {"entity": "cohorts", "count": len(eda["cohorts"]), "rows": eda["cohorts"]},
        {"entity": "company_role_demand", "count": len(eda["company_role_demand"]), "rows": eda["company_role_demand"][:15]},
    ]
    chk = _payload_sha256({"summary": summary, "criteria": criteria, "evidence": evidence_index})

    pack = AccreditationPack(
        institution_id=inst_id,
        framework=framework,
        academic_year=academic_year,
        title=(title or f"{framework} Evidence Pack ({academic_year})").strip(),
        include_synthetic_demo=include_synthetic_demo,
        criteria_json=criteria,
        evidence_index_json=evidence_index,
        data_gaps_json=data_gaps,
        summary_metrics_json=summary,
        checksum_sha256=chk,
        status="DRAFT",
        created_by_user_id=admin.id,
    )
    db.add(pack)
    db.commit()
    db.refresh(pack)

    record_governance_event(
        db,
        institution_id=inst_id,
        actor_user_id=admin.id,
        actor_role=admin.role,
        action="GENERATED_ACCREDITATION_PACK",
        entity_type="accreditation_pack",
        entity_id=pack.id,
        source_module="REPORTS_AND_CREDENTIALS",
        after_state={"framework": framework, "academic_year": academic_year, "checksum_sha256": chk},
    )
    return pack


def approve_accreditation_pack(
    db: Session,
    *,
    institution_id: str,
    pack_id: str,
    actor_admin: User,
    approval_note: str,
) -> AccreditationPack:
    pack = (
        db.query(AccreditationPack)
        .filter(
            AccreditationPack.id == pack_id,
            AccreditationPack.institution_id == institution_id,
        )
        .first()
    )
    if pack is None:
        raise HTTPException(status_code=404, detail="Accreditation pack not found.")
    prev = pack.status
    pack.status = "APPROVED_FOR_FILING"
    pack.approved_by_user_id = actor_admin.id
    pack.approval_note = approval_note.strip()
    pack.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(pack)

    record_governance_event(
        db,
        institution_id=institution_id,
        actor_user_id=actor_admin.id,
        actor_role=actor_admin.role,
        action="APPROVED_ACCREDITATION_PACK",
        entity_type="accreditation_pack",
        entity_id=pack.id,
        source_module="REPORTS_AND_CREDENTIALS",
        before_state={"status": prev},
        after_state={"status": "APPROVED_FOR_FILING", "checksum_sha256": pack.checksum_sha256},
        reason=approval_note,
    )
    return pack


def render_report_csv(rec: ReportExportRecord) -> str:
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["Report Title", rec.title])
    w.writerow(["Category", rec.report_category])
    w.writerow(["Checksum (SHA-256)", rec.checksum_sha256])
    w.writerow(["Generated At", rec.created_at.isoformat() if rec.created_at else ""])
    w.writerow([])
    p = rec.report_payload_json
    w.writerow(["Section", "Key", "Value"])
    for k, v in p.items():
        if isinstance(v, dict):
            for sk, sv in v.items():
                w.writerow([k, sk, json.dumps(sv, default=str) if isinstance(sv, (dict, list)) else sv])
        elif isinstance(v, list):
            w.writerow([k, "items_count", len(v)])
        else:
            w.writerow(["meta", k, v])
    return buf.getvalue()


def render_report_xlsx(rec: ReportExportRecord) -> bytes:
    p = rec.report_payload_json
    summary_rows: list[list[Any]] = [
        ["Title", rec.title],
        ["Category", rec.report_category],
        ["Checksum SHA-256", rec.checksum_sha256],
        ["Generated At", rec.created_at.isoformat() if rec.created_at else ""],
        [],
        ["Key", "Value"],
    ]
    for k, v in p.items():
        if not isinstance(v, (list, dict)):
            summary_rows.append([k, v])

    sheets: list[tuple[str, list[list[Any]]]] = [("Summary", summary_rows)]
    if rec.report_category == "STUDENT_READINESS":
        skill_rows: list[list[Any]] = [["Skill", "Proficiency", "Evidence Status", "Confidence"]]
        for s in p.get("skills", []):
            skill_rows.append([s.get("skill_name"), s.get("proficiency"), s.get("evidence_status"), s.get("confidence")])
        sheets.append(("Skills", skill_rows))
        vc_rows: list[list[Any]] = [["Credential ID", "Title", "Type", "Status", "Hash"]]
        for vc in p.get("verifiable_credentials", []):
            vc_rows.append([vc.get("id"), vc.get("title"), vc.get("achievement_type"), vc.get("status"), vc.get("credential_hash")])
        sheets.append(("Credentials", vc_rows))
    else:
        cohort_rows: list[list[Any]] = [["Cohort", "Year", "Dept", "Total", "Participating", "Unique Placed", "Rate %"]]
        for c in p.get("cohort_breakdown", []):
            cohort_rows.append([
                c.get("cohort_label"),
                c.get("graduation_year"),
                c.get("department"),
                c.get("total_students"),
                c.get("participating_students"),
                c.get("unique_placed_students"),
                c.get("placement_rate_of_total_pct"),
            ])
        sheets.append(("Cohorts", cohort_rows))

    return build_xlsx_workbook(sheets)


def render_report_pdf(rec: ReportExportRecord) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("RepTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f172a"))
    body = styles["BodyText"]
    body.fontSize = 9

    p = rec.report_payload_json
    story = [
        Paragraph(f"SkillBridge AI — {rec.title}", title_st),
        Paragraph(f"Category: {rec.report_category} | SHA-256: {rec.checksum_sha256[:20]}... | Institution: {p.get('institution_name', '')}", body),
        Spacer(1, 8),
    ]
    rows = [["Evidence Module", "Recorded Details"]]
    for item in rec.evidence_manifest_json:
        label = item.get("module") or item.get("section") or "Section"
        rows.append([str(label), json.dumps(item, default=str)])
    tbl = Table(rows, colWidths=[50 * mm, 122 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 8))
    story.append(Paragraph(str(p.get("disclaimer", "")), body))
    doc.build(story)
    return buf.getvalue()


def render_accreditation_xlsx(pack: AccreditationPack) -> bytes:
    sum_rows: list[list[Any]] = [
        ["Title", pack.title],
        ["Framework", pack.framework],
        ["Academic Year", pack.academic_year],
        ["Status", pack.status],
        ["Checksum SHA-256", pack.checksum_sha256],
        [],
        ["Metric", "Value"],
    ]
    for k, v in pack.summary_metrics_json.items():
        sum_rows.append([k, v])

    crit_rows: list[list[Any]] = [["Code", "Criterion", "Status", "Metrics JSON"]]
    for c in pack.criteria_json:
        crit_rows.append([c.get("code"), c.get("name"), c.get("status"), json.dumps(c.get("metrics"), default=str)])

    gap_rows: list[list[Any]] = [["Disclosure / Data Gap"]]
    for g in pack.data_gaps_json:
        gap_rows.append([g])

    return build_xlsx_workbook([("Summary", sum_rows), ("Criteria", crit_rows), ("Data_Gaps", gap_rows)])


def render_accreditation_pdf(pack: AccreditationPack) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("AccTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f172a"))
    body = styles["BodyText"]
    body.fontSize = 9

    story = [
        Paragraph(f"SkillBridge AI — {pack.title}", title_st),
        Paragraph(f"Framework: {pack.framework} | AY: {pack.academic_year} | Status: {pack.status} | SHA-256: {pack.checksum_sha256[:20]}...", body),
        Spacer(1, 8),
    ]
    rows = [["Code", "Criterion", "Status", "Observed Metrics"]]
    for c in pack.criteria_json:
        rows.append([c.get("code", ""), c.get("name", ""), c.get("status", ""), json.dumps(c.get("metrics", {}))])
    tbl = Table(rows, colWidths=[24 * mm, 52 * mm, 32 * mm, 64 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 8))
    story.append(Paragraph("Disclosed Data Gaps & Limitations: " + " | ".join(pack.data_gaps_json), body))
    doc.build(story)
    return buf.getvalue()


def serialize_report_export(rec: ReportExportRecord) -> dict[str, Any]:
    return {
        "id": rec.id,
        "report_category": rec.report_category,
        "title": rec.title,
        "student_id": rec.student_id,
        "filters": rec.filters_json,
        "evidence_manifest": rec.evidence_manifest_json,
        "checksum_sha256": rec.checksum_sha256,
        "status": rec.status,
        "payload": rec.report_payload_json,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


def serialize_accreditation_pack(pack: AccreditationPack) -> dict[str, Any]:
    return {
        "id": pack.id,
        "framework": pack.framework,
        "academic_year": pack.academic_year,
        "title": pack.title,
        "include_synthetic_demo": pack.include_synthetic_demo,
        "criteria": pack.criteria_json,
        "evidence_index": pack.evidence_index_json,
        "data_gaps": pack.data_gaps_json,
        "summary_metrics": pack.summary_metrics_json,
        "checksum_sha256": pack.checksum_sha256,
        "status": pack.status,
        "approval_note": pack.approval_note,
        "created_at": pack.created_at.isoformat() if pack.created_at else None,
        "approved_at": pack.approved_at.isoformat() if pack.approved_at else None,
    }
