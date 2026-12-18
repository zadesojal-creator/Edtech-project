from copy import deepcopy
from io import BytesIO
import uuid
import zipfile

from app.models.credentials_models import CredentialIssuer
from app.models.entities import StudentPlatformAccount, User
from app.models.governance_models import GovernanceAuditEvent
from app.models.skill_models import Skill, SkillCategory, SkillEvidence, StudentSkill
from tests.conftest import auth_headers_for


def _ensure_skill_and_evidence(
    db, *, institution_id: str, student_id: str, canonical_name: str, verified: bool
) -> StudentSkill:
    cat = db.query(SkillCategory).first()
    if cat is None:
        cat = SkillCategory(
            id=str(uuid.uuid4()),
            slug="programming-languages",
            name="Programming Languages",
            display_order=1,
        )
        db.add(cat)
        db.flush()

    sk = db.query(Skill).filter(Skill.canonical_name == canonical_name).first()
    if sk is None:
        sk = Skill(
            id=str(uuid.uuid4()),
            canonical_name=canonical_name,
            slug=canonical_name.lower().replace(" ", "-"),
            category_id=cat.id,
            aliases=[],
        )
        db.add(sk)
        db.flush()

    st_sk = (
        db.query(StudentSkill)
        .filter(StudentSkill.student_id == student_id, StudentSkill.skill_id == sk.id)
        .first()
    )
    if st_sk is None:
        st_sk = StudentSkill(
            id=str(uuid.uuid4()),
            institution_id=institution_id,
            student_id=student_id,
            skill_id=sk.id,
            category_id=cat.id,
            proficiency_level="ADVANCED" if verified else "INSUFFICIENT_EVIDENCE",
            evidence_confidence=0.92 if verified else 0.35,
            evidence_status="VERIFIED" if verified else "UNVERIFIED",
            confirmation_status="CONFIRMED" if verified else "PENDING",
            evidence_count=1,
            sources=["GITHUB"] if verified else ["RESUME"],
            proficiency_explanation="Verified repository evidence." if verified else "Resume keyword only.",
            is_active=True,
        )
        db.add(st_sk)
        db.flush()
    else:
        st_sk.proficiency_level = "ADVANCED" if verified else "INSUFFICIENT_EVIDENCE"
        st_sk.evidence_status = "VERIFIED" if verified else "UNVERIFIED"
        st_sk.evidence_confidence = 0.92 if verified else 0.35
        st_sk.is_active = True

    ev = SkillEvidence(
        id=str(uuid.uuid4()),
        student_skill_id=st_sk.id,
        student_id=student_id,
        skill_id=sk.id,
        evidence_source="GITHUB" if verified else "RESUME",
        evidence_description="Verified repository analysis" if verified else "Unverified resume mention",
        verification_status="VERIFIED" if verified else "UNVERIFIED",
    )
    db.add(ev)
    db.commit()
    db.refresh(st_sk)
    return st_sk


def test_reports_accreditation_and_verifiable_credentials_e2e(client, test_db):
    TestingSessionLocal, _ = test_db
    admin_headers = auth_headers_for(client, "tnp.admin@nitdemo.edu")
    aarav_headers = auth_headers_for(client, "aarav.student@nitdemo.edu")
    recruiter_headers = auth_headers_for(client, "talent.recruiter@acmecorp.example")
    priya_headers = auth_headers_for(client, "priya.student@pecdemo.edu")

    # ── 1. Strict RBAC & Cross-Tenant Isolation ──
    assert client.post("/api/reports/institutional", json={}, headers=aarav_headers).status_code == 403
    assert client.post("/api/accreditation/packs", json={"framework": "NAAC"}, headers=aarav_headers).status_code == 403
    assert client.post("/api/accreditation/packs", json={"framework": "NAAC"}, headers=recruiter_headers).status_code == 403
    assert client.post("/api/reports/student/user-student-1", json={}, headers=recruiter_headers).status_code == 403
    assert client.post("/api/reports/student/user-student-1", json={}, headers=priya_headers).status_code == 403

    # ── 2. Institution Issuer DID & Private Key Confidentiality ──
    issuer_resp = client.get("/api/credentials/issuer", headers=admin_headers)
    assert issuer_resp.status_code == 200
    issuer_data = issuer_resp.json()
    assert issuer_data["issuer_did"].startswith("did:key:z")
    assert issuer_data["algorithm"] == "Ed25519"
    assert "encrypted_private_key" not in issuer_data
    assert "BEGIN PUBLIC KEY" in issuer_data["public_key_pem"]

    with TestingSessionLocal() as db:
        issuer_row = (
            db.query(CredentialIssuer)
            .filter(CredentialIssuer.institution_id == issuer_data["institution_id"])
            .first()
        )
        assert issuer_row is not None
        assert issuer_row.encrypted_private_key != ""
        aarav = db.query(User).filter(User.email == "aarav.student@nitdemo.edu").first()
        assert aarav is not None
        unverified_sk = _ensure_skill_and_evidence(
            db,
            institution_id=aarav.institution_id,
            student_id=aarav.id,
            canonical_name="Rust Experimental",
            verified=False,
        )
        verified_sk = _ensure_skill_and_evidence(
            db,
            institution_id=aarav.institution_id,
            student_id=aarav.id,
            canonical_name="Python Systems",
            verified=True,
        )
        unverified_sk_id = unverified_sk.id
        verified_sk_id = verified_sk.id
        plat = (
            db.query(StudentPlatformAccount)
            .filter(StudentPlatformAccount.student_id == aarav.id)
            .first()
        )
        if plat is None:
            plat = StudentPlatformAccount(
                id=str(uuid.uuid4()),
                institution_id=aarav.institution_id,
                student_id=aarav.id,
                submitted_url="https://github.com/aarav-demo",
                normalized_url="https://github.com/aarav-demo",
                platform="github",
                username="aarav-demo",
                verification_status="VERIFIED",
                verification_level=3,
                verification_score=88.0,
                evidence_coverage=0.9,
            )
            db.add(plat)
            db.commit()
        else:
            plat.verification_status = "VERIFIED"
            plat.verification_score = 88.0
            db.commit()
        plat_id = plat.id

    # ── 3. Evidence Gate Rejects Unverified Skills, Accepts Verified Sources ──
    # Student cannot issue credential
    assert (
        client.post(
            "/api/credentials/issue",
            json={
                "student_id": "user-student-1",
                "achievement_type": "VERIFIED_SKILL",
                "source_entity_id": verified_sk_id,
            },
            headers=aarav_headers,
        ).status_code
        == 403
    )

    # Admin blocked from issuing credential for unverified / INSUFFICIENT_EVIDENCE skill
    bad_issue = client.post(
        "/api/credentials/issue",
        json={
            "student_id": "user-student-1",
            "achievement_type": "VERIFIED_SKILL",
            "source_entity_id": unverified_sk_id,
        },
        headers=admin_headers,
    )
    assert bad_issue.status_code == 400
    assert "Only independently verified skills qualify" in bad_issue.json()["detail"]

    # Admin eligible sources lists verified_sk and verified platform, NOT unverified_sk
    el_src = client.get("/api/credentials/eligible-sources/user-student-1", headers=admin_headers)
    assert el_src.status_code == 200
    src_ids = {s["source_entity_id"] for s in el_src.json()["eligible_sources"]}
    assert verified_sk_id in src_ids
    assert plat_id in src_ids
    assert unverified_sk_id not in src_ids

    # Admin issues Open Badge 3.0 W3C VC for verified skill
    issued_resp = client.post(
        "/api/credentials/issue",
        json={
            "student_id": "user-student-1",
            "achievement_type": "VERIFIED_SKILL",
            "source_entity_id": verified_sk_id,
            "is_public_shareable": True,
        },
        headers=admin_headers,
    )
    assert issued_resp.status_code == 200, issued_resp.text
    cred = issued_resp.json()
    cred_id = cred["id"]
    vc_json = cred["credential_json"]
    assert "VerifiableCredential" in vc_json["type"]
    assert "OpenBadgeCredential" in vc_json["type"]
    assert vc_json["proof"]["cryptosuite"] == "eddsa-jcs-2022"
    assert vc_json["issuer"]["id"] == issuer_data["issuer_did"]

    # Idempotent duplicate issuance returns same active credential
    dup_resp = client.post(
        "/api/credentials/issue",
        json={
            "student_id": "user-student-1",
            "achievement_type": "VERIFIED_SKILL",
            "source_entity_id": verified_sk_id,
        },
        headers=admin_headers,
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["id"] == cred_id

    # ── 4. Public Ed25519 Cryptographic Verification, Tamper Detection, Privacy & Revocation ──
    # Unauthenticated third-party employer verification succeeds cleanly
    pub_verify = client.get(f"/api/credentials/verify/{cred_id}")
    assert pub_verify.status_code == 200
    assert pub_verify.json()["verification_status"] == "VALID"
    assert pub_verify.json()["signature_valid"] is True

    # Valid payload verification
    valid_payload_check = client.post("/api/credentials/verify-payload", json={"credential_json": vc_json})
    assert valid_payload_check.status_code == 200
    assert valid_payload_check.json()["verification_status"] == "VALID"

    # Tamper any signed claim -> cryptographic signature failure (TAMPERED)
    tampered = deepcopy(vc_json)
    tampered["credentialSubject"]["achievement"]["name"] = "Forged Principal Engineer"
    tamper_check = client.post("/api/credentials/verify-payload", json={"credential_json": tampered})
    assert tamper_check.status_code == 200
    assert tamper_check.json()["verification_status"] == "TAMPERED"
    assert tamper_check.json()["signature_valid"] is False

    # JSON-LD and PDF Certificate downloads
    jld = client.get(f"/api/credentials/{cred_id}/jsonld", headers=aarav_headers)
    assert jld.status_code == 200
    assert "application/ld+json" in jld.headers["content-type"]

    cert_pdf = client.get(f"/api/credentials/{cred_id}/pdf", headers=aarav_headers)
    assert cert_pdf.status_code == 200
    assert cert_pdf.content.startswith(b"%PDF-")

    # Recruiter can see shareable credential, then student marks it private -> recruiter loses access
    rec_list_before = client.get("/api/credentials?student_id=user-student-1", headers=recruiter_headers)
    assert rec_list_before.status_code == 200
    assert any(c["id"] == cred_id for c in rec_list_before.json()["credentials"])

    vis_resp = client.patch(
        f"/api/credentials/{cred_id}/visibility",
        json={"is_public_shareable": False},
        headers=aarav_headers,
    )
    assert vis_resp.status_code == 200
    assert vis_resp.json()["is_public_shareable"] is False

    rec_list_after = client.get("/api/credentials?student_id=user-student-1", headers=recruiter_headers)
    assert all(c["id"] != cred_id for c in rec_list_after.json()["credentials"])
    assert client.get(f"/api/credentials/{cred_id}/pdf", headers=recruiter_headers).status_code == 403

    # T&P Admin revokes credential -> public verifier reports REVOKED
    rev_resp = client.post(
        f"/api/credentials/{cred_id}/revoke",
        json={"reason": "Superseded after audit check."},
        headers=admin_headers,
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "REVOKED"

    rev_verify = client.get(f"/api/credentials/verify/{cred_id}")
    assert rev_verify.status_code == 200
    assert rev_verify.json()["verification_status"] == "REVOKED"

    # ── 5. Student Readiness Reports (JSON, PDF, CSV, Multi-Sheet XLSX) ──
    stu_rep_resp = client.post(
        "/api/reports/student/user-student-1",
        json={"include_unverified_skills": True},
        headers=aarav_headers,
    )
    assert stu_rep_resp.status_code == 200
    stu_rep = stu_rep_resp.json()
    assert stu_rep["report_category"] == "STUDENT_READINESS"
    assert len(stu_rep["checksum_sha256"]) == 64
    skill_statuses = {s["evidence_status"] for s in stu_rep["payload"]["skills"]}
    assert "VERIFIED" in skill_statuses
    assert ("UNVERIFIED" in skill_statuses) or ("STUDENT_PROVIDED" in skill_statuses)

    rep_id = stu_rep["id"]
    for fmt, prefix in [("pdf", b"%PDF-"), ("csv", b"Report Title,"), ("xlsx", b"PK\x03\x04")]:
        dl = client.get(
            f"/api/reports/student/user-student-1/export?report_id={rep_id}&format={fmt}",
            headers=aarav_headers,
        )
        assert dl.status_code == 200
        assert dl.content.startswith(prefix)
        if fmt == "xlsx":
            with zipfile.ZipFile(BytesIO(dl.content)) as zf:
                names = set(zf.namelist())
                assert "xl/workbook.xml" in names
                assert "xl/worksheets/sheet1.xml" in names
                assert "xl/worksheets/sheet2.xml" in names

    # ── 6. Institutional Report & NAAC / NIRF Accreditation Evidence Packs ──
    inst_rep = client.post(
        "/api/reports/institutional",
        json={"report_category": "INSTITUTIONAL_PLACEMENT", "include_synthetic_demo": False},
        headers=admin_headers,
    )
    assert inst_rep.status_code == 200
    inst_id = inst_rep.json()["id"]
    assert (
        client.get(
            f"/api/reports/institutional/{inst_id}/export?format=xlsx",
            headers=admin_headers,
        ).status_code
        == 200
    )

    naac_resp = client.post(
        "/api/accreditation/packs",
        json={"framework": "NAAC", "academic_year": "2025-26", "include_synthetic_demo": False},
        headers=admin_headers,
    )
    assert naac_resp.status_code == 200
    naac = naac_resp.json()
    assert naac["status"] == "DRAFT"
    c5 = next(c for c in naac["criteria"] if c["code"] == "NAAC-C5")
    # Strict anti-fabrication: uncollected numeric CTC stays NOT_MEASURABLE
    assert c5["metrics"]["median_ctc"] == "NOT_MEASURABLE"

    approved_resp = client.post(
        f"/api/accreditation/packs/{naac['id']}/approve",
        json={"approval_note": "Verified criteria for SSR filing."},
        headers=admin_headers,
    )
    assert approved_resp.status_code == 200
    assert approved_resp.json()["status"] == "APPROVED_FOR_FILING"

    naac_pdf = client.get(
        f"/api/accreditation/packs/{naac['id']}/export?format=pdf",
        headers=admin_headers,
    )
    assert naac_pdf.status_code == 200
    assert naac_pdf.content.startswith(b"%PDF-")

    naac_xlsx = client.get(
        f"/api/accreditation/packs/{naac['id']}/export?format=xlsx",
        headers=admin_headers,
    )
    assert naac_xlsx.status_code == 200
    with zipfile.ZipFile(BytesIO(naac_xlsx.content)) as zf:
        assert "xl/worksheets/sheet3.xml" in zf.namelist()

    # ── 7. Verify Governance Hash-Chain Audit Trail Captures Credential & Approval Events ──
    with TestingSessionLocal() as db:
        actions = {
            r.action
            for r in db.query(GovernanceAuditEvent)
            .filter(GovernanceAuditEvent.institution_id == issuer_data["institution_id"])
            .all()
        }
        assert "ISSUED_VERIFIABLE_CREDENTIAL" in actions
        assert "REVOKED_VERIFIABLE_CREDENTIAL" in actions
        assert "APPROVED_ACCREDITATION_PACK" in actions
