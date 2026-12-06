from typing import Any
import httpx

from app.core.config import get_settings
from app.core.resilience import request_with_retry
from app.core.ssrf import safe_http_get
from app.services.adapters.base import (
    AnomalyFinding,
    BasePlatformAdapter,
    CollectedMetric,
    EvidenceItem,
    OwnershipCheckResult,
)
from app.services.platform_detector import PlatformDetectionResult


class LinkedInAdapter(BasePlatformAdapter):
    """
    LinkedIn Verifier:
    Does NOT scrape private profiles or bypass login walls.
    Analyzes permitted public reachability and student-authorized export data
    (education consistency, experience, certifications, skills, linked projects).
    """

    platform_name = "linkedin"
    display_name = "LinkedIn"
    supports_official_api = False
    supports_ownership_challenge = False

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        if not detection.username:
            return False, "Missing LinkedIn member slug."
        settings = get_settings()
        try:
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    detection.normalized_url,
                    headers={"User-Agent": "SkillBridge-AI-Verifier/1.0"},
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=False,
                )
            )
            if resp.status_code == 404:
                return False, f"LinkedIn profile '/in/{detection.username}' returned HTTP 404."
            if resp.status_code == 200:
                return True, None
            # LinkedIn frequently returns 999 or 302 to authwall for automated requests
            return None, (
                f"LinkedIn returned HTTP {resp.status_code} (login wall active; automated scraping is intentionally not performed)."
            )
        except Exception as exc:
            return None, f"LinkedIn reachability check note: {exc}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        evidence_items: list[EvidenceItem] = [
            EvidenceItem(
                platform=self.platform_name,
                evidence_type="linkedin_compliance_notice",
                source_url=detection.normalized_url,
                reliability="MEDIUM" if auth_ev else "LOW",
                collected_successfully=bool(auth_ev),
                raw_payload={
                    "policy": "Authorized evidence / official export only; no login-wall bypass.",
                    "has_authorized_export": bool(auth_ev),
                },
                error_detail=None if auth_ev else "No student-authorized LinkedIn export submitted yet.",
            )
        ]
        if auth_ev:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="linkedin_authorized_export",
                    source_url=detection.normalized_url,
                    reliability="MEDIUM",
                    collected_successfully=True,
                    raw_payload=auth_ev,
                )
            )
        context = {
            "username": detection.username,
            "authorized_evidence": auth_ev,
        }
        return evidence_items, context, None

    async def verify_ownership(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
        context: dict[str, Any] | None = None,
    ) -> OwnershipCheckResult:
        if getattr(account_record, "ownership_status", "") == "MANUAL_VERIFIED":
            return OwnershipCheckResult(
                ownership_status="MANUAL_VERIFIED",
                method="MANUAL_ADMIN_APPROVAL",
                verified=True,
                evidence_ref=getattr(account_record, "ownership_evidence_ref", None),
                explanation="LinkedIn profile manually verified by T&P administrator.",
            )
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("oauth_verified"):
            return OwnershipCheckResult(
                ownership_status="VERIFIED",
                method="LINKEDIN_OIDC_AUTH",
                verified=True,
                evidence_ref=detection.normalized_url,
                explanation="Ownership confirmed via LinkedIn authorized identity check.",
            )
        if auth_ev:
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_AUTHORIZED_EXPORT",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation="Student-authorized LinkedIn export submitted; requires T&P review before verified showcase.",
            )
        return OwnershipCheckResult(
            ownership_status="UNVERIFIED",
            method="AUTHORIZED_EXPORT_REQUIRED",
            verified=False,
            explanation="Upload authorized LinkedIn profile data or request T&P review.",
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        auth_ev = context.get("authorized_evidence") or {}
        anomalies: list[AnomalyFinding] = []
        recommendations: list[str] = []

        if not auth_ev:
            recommendations.append(
                "Submit authorized LinkedIn education, certification, and project links for T&P verification."
            )
            return {"completeness": None}, anomalies, recommendations

        student = getattr(account_record, "student", None)
        edu_institution = str(auth_ev.get("institution_name") or "").lower()
        student_inst = str(getattr(getattr(student, "institution", None), "name", "") or "").lower()
        edu_consistent = True
        if edu_institution and student_inst and student_inst not in edu_institution and edu_institution not in student_inst:
            edu_consistent = False
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="EDUCATION_INSTITUTION_MISMATCH",
                    severity="MEDIUM",
                    description="LinkedIn education institution differs from registered SkillBridge institution; flagged for T&P review.",
                    evidence_detail={"submitted": edu_institution, "registered": student_inst},
                )
            )

        grad_year = auth_ev.get("graduation_year")
        student_grad = getattr(student, "graduation_year", None)
        if grad_year and student_grad and int(grad_year) != int(student_grad):
            edu_consistent = False
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="GRADUATION_YEAR_MISMATCH",
                    severity="LOW",
                    description="LinkedIn graduation year differs from student placement record.",
                    evidence_detail={"submitted": grad_year, "registered": student_grad},
                )
            )

        sections = [
            bool(auth_ev.get("headline")),
            bool(auth_ev.get("institution_name")),
            bool(auth_ev.get("experience_count")),
            bool(auth_ev.get("skills")),
            bool(auth_ev.get("certifications")),
            bool(auth_ev.get("linked_projects")),
        ]
        completeness = (sum(1 for s in sections if s) / len(sections)) * 100.0

        activity = {
            "completeness": round(completeness, 1),
            "education_consistent": edu_consistent,
            "experience_count": auth_ev.get("experience_count", 0),
            "certifications_count": len(auth_ev.get("certifications", [])) if isinstance(auth_ev.get("certifications"), list) else auth_ev.get("certifications_count", 0),
            "skills_count": len(auth_ev.get("skills", [])) if isinstance(auth_ev.get("skills"), list) else auth_ev.get("skills_count", 0),
            "verifiable_projects_count": len(auth_ev.get("linked_projects", [])) if isinstance(auth_ev.get("linked_projects"), list) else 0,
        }
        return activity, anomalies, recommendations

    def calculate_metrics(
        self,
        detection: PlatformDetectionResult,
        context: dict[str, Any],
        activity: dict[str, Any],
        ownership: OwnershipCheckResult,
    ) -> list[CollectedMetric]:
        url = detection.normalized_url
        auth_ev = context.get("authorized_evidence") or {}
        own_score = 100.0 if ownership.verified else (40.0 if ownership.ownership_status == "SELF_ATTESTED" else 0.0)

        comp = activity.get("completeness")
        edu_ok = activity.get("education_consistent")
        certs = activity.get("certifications_count")
        projects = activity.get("verifiable_projects_count")

        return [
            CollectedMetric(
                metric_name="ownership_verification",
                metric_value=1.0 if ownership.verified else 0.0,
                metric_unit="boolean",
                normalized_score=own_score,
                source_platform=self.platform_name,
                evidence_source=ownership.method,
                evidence_url=ownership.evidence_ref or url,
                confidence=1.0 if ownership.verified else 0.4,
                collected_successfully=True,
            ),
            CollectedMetric(
                metric_name="profile_completeness",
                metric_value=float(comp) if comp is not None else None,
                metric_unit="percent",
                normalized_score=float(comp) if comp is not None else None,
                source_platform=self.platform_name,
                evidence_source="linkedin_authorized_export",
                evidence_url=url,
                confidence=0.75 if comp is not None else 0.0,
                collected_successfully=comp is not None,
            ),
            CollectedMetric(
                metric_name="education_consistency",
                metric_value=(1.0 if edu_ok else 0.0) if auth_ev else None,
                metric_unit="boolean",
                normalized_score=(100.0 if edu_ok else 25.0) if auth_ev else None,
                source_platform=self.platform_name,
                evidence_source="institution_cross_check",
                evidence_url=url,
                confidence=0.85 if auth_ev else 0.0,
                collected_successfully=bool(auth_ev),
            ),
            CollectedMetric(
                metric_name="verifiable_credentials",
                metric_value=float((certs or 0) + (projects or 0)) if auth_ev else None,
                metric_unit="items",
                normalized_score=round(min(100.0, (((certs or 0) + (projects or 0)) / 5.0) * 100.0), 2)
                if auth_ev
                else None,
                source_platform=self.platform_name,
                evidence_source="linkedin_authorized_export",
                evidence_url=url,
                confidence=0.7 if auth_ev else 0.0,
                collected_successfully=bool(auth_ev),
            ),
        ]

    async def generate_verification_result(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ):
        # Even if LinkedIn returns 999 authwall in validate_profile, proceed with authorized evidence analysis!
        account_exists, val_error = await self.validate_profile(detection, client)
        if account_exists is False:
            return await super().generate_verification_result(detection, account_record, client)

        evidence_items, context, _ = await self.collect_evidence(detection, account_record, client)
        ownership = await self.verify_ownership(detection, account_record, client, context=context)
        activity, anomalies, recommendations = self.analyze_activity(context, account_record)
        metrics = self.calculate_metrics(detection, context, activity, ownership)

        from app.services.adapters.base import AdapterVerificationOutput

        return AdapterVerificationOutput(
            platform=self.platform_name,
            username=detection.username,
            account_exists=account_exists,
            api_failed=False,
            api_error=val_error if not context.get("authorized_evidence") else None,
            ownership=ownership,
            evidence_items=evidence_items,
            metrics=metrics,
            anomalies=anomalies,
            activity_summary=activity,
            recommendations=recommendations,
        )
