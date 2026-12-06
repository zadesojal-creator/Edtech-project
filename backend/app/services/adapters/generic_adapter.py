import re
from typing import Any
import httpx

from app.core.config import get_settings
from app.core.resilience import request_with_retry
from app.core.ssrf import UnsafeURLError, safe_http_get
from app.services.adapters.base import (
    AdapterVerificationOutput,
    AnomalyFinding,
    BasePlatformAdapter,
    CollectedMetric,
    EvidenceItem,
    OwnershipCheckResult,
)
from app.services.platform_detector import PlatformDetectionResult


class GenericWebsiteAdapter(BasePlatformAdapter):
    """
    Generic Website / Unsupported Platform Verifier:
    - Enforces SSRF safety and response limits
    - Checks public reachability and meta-tag ownership token
    - Never marks an unsupported site as VERIFIED solely because its URL resolves
    """

    platform_name = "generic"
    display_name = "Personal Portfolio / Other Website"
    supports_official_api = False
    supports_ownership_challenge = True

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        settings = get_settings()
        try:
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    detection.normalized_url,
                    headers={"User-Agent": "SkillBridge-AI-Verifier/1.0"},
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=True,
                )
            )
            if 200 <= resp.status_code < 400:
                return True, None
            if resp.status_code == 404:
                return False, f"Website returned HTTP 404 at {detection.normalized_url}."
            return None, f"Website returned HTTP {resp.status_code}."
        except UnsafeURLError as exc:
            return False, str(exc)
        except Exception as exc:
            return None, f"Website reachability check failed: {exc}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        settings = get_settings()
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        context: dict[str, Any] = {
            "domain": detection.domain,
            "is_https": detection.normalized_url.startswith("https://"),
            "authorized_evidence": auth_ev,
            "reachable": False,
            "html_snippet": "",
        }
        evidence_items: list[EvidenceItem] = []

        try:
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    detection.normalized_url,
                    headers={"User-Agent": "SkillBridge-AI-Verifier/1.0"},
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=True,
                )
            )
            html = resp.text[:8000] if resp.status_code < 400 else ""
            title_match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
            desc_match = re.search(
                r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
                html,
                re.IGNORECASE | re.DOTALL,
            )
            context["reachable"] = resp.status_code < 400
            context["http_status"] = resp.status_code
            context["title"] = title_match.group(1).strip() if title_match else None
            context["description"] = desc_match.group(1).strip() if desc_match else None
            context["html_snippet"] = html

            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="generic_website_http_metadata",
                    source_url=detection.normalized_url,
                    reliability="MEDIUM" if context["reachable"] else "LOW",
                    collected_successfully=context["reachable"],
                    raw_payload={
                        "http_status": resp.status_code,
                        "is_https": context["is_https"],
                        "title": context["title"],
                        "has_meta_description": bool(context["description"]),
                    },
                )
            )
        except Exception as exc:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="generic_website_http_metadata",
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
                    evidence_type="student_uploaded_supporting_evidence",
                    source_url=auth_ev.get("ownership_proof_url") or detection.normalized_url,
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
                explanation="Website ownership manually reviewed by T&P administrator.",
            )
        token = getattr(account_record, "ownership_challenge_token", None)
        snippet = (context or {}).get("html_snippet", "")
        if token and token in snippet:
            return OwnershipCheckResult(
                ownership_status="VERIFIED",
                method="HTML_META_TOKEN",
                verified=True,
                evidence_ref=detection.normalized_url,
                explanation="Verification meta/text token detected on public website.",
            )
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("ownership_proof_url"):
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_EVIDENCE_SUBMISSION",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation="Supporting evidence uploaded by student; unsupported domain awaits T&P review.",
            )
        return OwnershipCheckResult(
            ownership_status="CHALLENGE_PENDING" if token else "UNVERIFIED",
            method="HTML_META_TOKEN",
            verified=False,
            explanation=(
                "Unsupported platform: add <meta name='skillbridge-verify' content='TOKEN'> or upload supporting evidence for T&P review."
            ),
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        recommendations = [
            f"Domain '{context.get('domain')}' does not have an automated platform adapter. Submit supporting evidence or request T&P review."
        ]
        activity = {
            "domain": context.get("domain"),
            "reachable": context.get("reachable"),
            "is_https": context.get("is_https"),
            "title": context.get("title"),
            "has_supporting_evidence": bool(context.get("authorized_evidence")),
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
        reachable = bool(activity.get("reachable"))
        is_https = bool(activity.get("is_https"))
        own_score = 100.0 if ownership.verified else 0.0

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
                metric_name="website_reachability",
                metric_value=1.0 if reachable else 0.0,
                metric_unit="boolean",
                normalized_score=100.0 if (reachable and is_https) else (60.0 if reachable else 0.0),
                source_platform=self.platform_name,
                evidence_source="ssrf_safe_http_get",
                evidence_url=url,
                confidence=0.9,
                collected_successfully=True,
            ),
            CollectedMetric(
                metric_name="platform_structured_metrics",
                metric_value=None,
                metric_unit="unsupported",
                normalized_score=None,
                source_platform=self.platform_name,
                evidence_source="unsupported_platform",
                evidence_url=url,
                confidence=0.0,
                collected_successfully=False,
            ),
        ]

    async def generate_verification_result(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> AdapterVerificationOutput:
        return await super().generate_verification_result(detection, account_record, client)
