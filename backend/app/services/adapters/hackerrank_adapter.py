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


class HackerRankAdapter(BasePlatformAdapter):
    platform_name = "hackerrank"
    display_name = "HackerRank"
    supports_official_api = False
    supports_ownership_challenge = True

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        if not detection.username:
            return False, "Missing HackerRank username."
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
                return False, f"HackerRank profile '{detection.username}' not found."
            if resp.status_code == 200:
                return True, None
            return None, f"HackerRank returned HTTP {resp.status_code}."
        except Exception as exc:
            return None, f"HackerRank reachability error: {exc}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        context: dict[str, Any] = {
            "username": detection.username,
            "authorized_evidence": auth_ev,
            "html_snippet": "",
        }
        evidence_items: list[EvidenceItem] = []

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
            context["html_snippet"] = resp.text[:4000] if resp.status_code == 200 else ""
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="hackerrank_public_profile_check",
                    source_url=detection.normalized_url,
                    reliability="MEDIUM" if resp.status_code == 200 else "LOW",
                    collected_successfully=resp.status_code == 200,
                    raw_payload={"http_status": resp.status_code},
                    error_detail=None if resp.status_code == 200 else f"HTTP {resp.status_code}",
                )
            )
        except Exception as exc:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="hackerrank_public_profile_check",
                    source_url=detection.normalized_url,
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=str(exc),
                )
            )

        if auth_ev:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="hackerrank_authorized_evidence",
                    source_url=detection.normalized_url,
                    reliability="MEDIUM",
                    collected_successfully=True,
                    raw_payload=auth_ev,
                )
            )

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
                explanation="HackerRank account ownership manually verified by T&P administrator.",
            )
        token = getattr(account_record, "ownership_challenge_token", None)
        snippet = (context or {}).get("html_snippet", "")
        if token and token in snippet:
            return OwnershipCheckResult(
                ownership_status="VERIFIED",
                method="PUBLIC_PROFILE_TOKEN",
                verified=True,
                evidence_ref=detection.normalized_url,
                explanation="Challenge token verified in HackerRank public profile.",
            )
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("ownership_proof_url") or auth_ev.get("certificates"):
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_EVIDENCE_SUBMISSION",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation="Student submitted HackerRank certificate/profile proof awaiting T&P verification.",
            )
        return OwnershipCheckResult(
            ownership_status="CHALLENGE_PENDING" if token else "UNVERIFIED",
            method="PUBLIC_TOKEN_OR_REVIEW",
            verified=False,
            explanation="Add challenge token to HackerRank profile bio or submit skill certificate verification links.",
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        auth_ev = context.get("authorized_evidence") or {}
        recommendations: list[str] = []
        if not auth_ev:
            recommendations.append(
                "Add HackerRank skill certificate links and badge counts as authorized evidence."
            )
        activity = {
            "badges_count": auth_ev.get("badges_count"),
            "certificates_count": len(auth_ev.get("certificates", [])) if isinstance(auth_ev.get("certificates"), list) else auth_ev.get("certificates_count"),
            "problems_solved": auth_ev.get("problems_solved"),
        }
        return activity, [], recommendations

    def calculate_metrics(
        self,
        detection: PlatformDetectionResult,
        context: dict[str, Any],
        activity: dict[str, Any],
        ownership: OwnershipCheckResult,
    ) -> list[CollectedMetric]:
        url = detection.normalized_url
        own_score = 100.0 if ownership.verified else (40.0 if ownership.ownership_status == "SELF_ATTESTED" else 0.0)
        badges = activity.get("badges_count")
        certs = activity.get("certificates_count")
        solved = activity.get("problems_solved")

        return [
            CollectedMetric(
                metric_name="ownership_verification",
                metric_value=1.0 if ownership.verified else 0.0,
                metric_unit="boolean",
                normalized_score=own_score,
                source_platform=self.platform_name,
                evidence_source=ownership.method,
                evidence_url=ownership.evidence_ref or url,
                confidence=1.0 if ownership.verified else 0.5,
                collected_successfully=True,
            ),
            CollectedMetric(
                metric_name="skill_badges",
                metric_value=float(badges) if badges is not None else None,
                metric_unit="badges",
                normalized_score=round(min(100.0, (float(badges) / 6.0) * 100.0), 2) if badges is not None else None,
                source_platform=self.platform_name,
                evidence_source="student_authorized_export",
                evidence_url=url,
                confidence=0.75 if badges is not None else 0.0,
                collected_successfully=badges is not None,
            ),
            CollectedMetric(
                metric_name="verified_certificates",
                metric_value=float(certs) if certs is not None else None,
                metric_unit="certificates",
                normalized_score=round(min(100.0, (float(certs) / 4.0) * 100.0), 2) if certs is not None else None,
                source_platform=self.platform_name,
                evidence_source="student_authorized_export",
                evidence_url=url,
                confidence=0.8 if certs is not None else 0.0,
                collected_successfully=certs is not None,
            ),
            CollectedMetric(
                metric_name="problem_solving_activity",
                metric_value=float(solved) if solved is not None else None,
                metric_unit="problems",
                normalized_score=round(min(100.0, (float(solved) / 120.0) * 100.0), 2) if solved is not None else None,
                source_platform=self.platform_name,
                evidence_source="student_authorized_export",
                evidence_url=url,
                confidence=0.75 if solved is not None else 0.0,
                collected_successfully=solved is not None,
            ),
        ]
