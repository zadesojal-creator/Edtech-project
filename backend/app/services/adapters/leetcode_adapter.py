import re
from typing import Any
import httpx

from app.core.config import get_settings
from app.core.resilience import request_with_retry
from app.core.ssrf import safe_http_get
from app.services.adapters.base import (
    AdapterVerificationOutput,
    AnomalyFinding,
    BasePlatformAdapter,
    CollectedMetric,
    EvidenceItem,
    OwnershipCheckResult,
)
from app.services.platform_detector import PlatformDetectionResult


class LeetCodeAdapter(BasePlatformAdapter):
    """
    LeetCode Verifier:
    Does NOT rely on unofficial private GraphQL endpoints or prohibited scraping.
    Combines safe public profile availability checks with student-authorized
    export evidence and T&P manual verification.
    """

    platform_name = "leetcode"
    display_name = "LeetCode"
    supports_official_api = False
    supports_ownership_challenge = True

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        if not detection.username:
            return False, "Missing LeetCode username."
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
                return False, f"LeetCode profile '{detection.username}' was not found (HTTP 404)."
            if resp.status_code in (200, 301, 302):
                return True, None
            # 403 / 429 / Cloudflare challenge: public check restricted, do not assume non-existence
            return None, f"Public profile page returned HTTP {resp.status_code} (automated access restricted)."
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return None, f"LeetCode reachability check timed out or failed: {exc}"
        except Exception as exc:
            return None, f"LeetCode check error: {exc}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        evidence_items: list[EvidenceItem] = []
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        context: dict[str, Any] = {
            "username": detection.username,
            "authorized_evidence": auth_ev,
            "public_page_checked": False,
        }

        settings = get_settings()
        page_note = None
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
            title_match = re.search(r"<title>(.*?)</title>", resp.text, re.IGNORECASE | re.DOTALL)
            page_title = title_match.group(1).strip() if title_match else None
            context["public_page_checked"] = resp.status_code == 200
            context["public_html_snippet"] = resp.text[:4000] if resp.status_code == 200 else ""
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="leetcode_public_reachability",
                    source_url=detection.normalized_url,
                    reliability="MEDIUM" if resp.status_code == 200 else "LOW",
                    collected_successfully=resp.status_code == 200,
                    raw_payload={"http_status": resp.status_code, "page_title": page_title},
                    error_detail=None if resp.status_code == 200 else f"HTTP {resp.status_code} (no official public API)",
                )
            )
        except Exception as exc:
            page_note = f"Public reachability unavailable: {exc}"
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="leetcode_public_reachability",
                    source_url=detection.normalized_url,
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=page_note,
                )
            )

        # Student-authorized export / statistics
        if auth_ev:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="leetcode_authorized_export",
                    source_url=auth_ev.get("export_reference_url") or detection.normalized_url,
                    reliability="MEDIUM",
                    collected_successfully=True,
                    raw_payload={
                        "total_solved": auth_ev.get("total_solved"),
                        "easy_solved": auth_ev.get("easy_solved"),
                        "medium_solved": auth_ev.get("medium_solved"),
                        "hard_solved": auth_ev.get("hard_solved"),
                        "contest_rating": auth_ev.get("contest_rating"),
                        "recent_submissions_30d": auth_ev.get("recent_submissions_30d"),
                    },
                )
            )

        return evidence_items, context, page_note if not auth_ev and not context["public_page_checked"] else None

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
                explanation="LeetCode ownership manually verified by T&P administrator.",
            )

        token = getattr(account_record, "ownership_challenge_token", None)
        snippet = (context or {}).get("public_html_snippet", "")
        if token and token in snippet:
            return OwnershipCheckResult(
                ownership_status="VERIFIED",
                method="PUBLIC_PROFILE_TOKEN",
                verified=True,
                evidence_ref=detection.normalized_url,
                explanation="Ownership challenge token observed in public LeetCode profile metadata.",
            )

        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("ownership_proof_url") or auth_ev.get("total_solved") is not None:
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_AUTHORIZED_EXPORT",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation=(
                    "Student submitted LeetCode authorized export evidence. Pending T&P review or public token confirmation."
                ),
            )

        return OwnershipCheckResult(
            ownership_status="CHALLENGE_PENDING" if token else "UNVERIFIED",
            method="STUDENT_EXPORT_OR_REVIEW",
            verified=False,
            explanation=(
                "LeetCode does not expose an official public metrics API. Submit authorized profile export evidence or request T&P review."
            ),
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        auth_ev = context.get("authorized_evidence") or {}
        easy = auth_ev.get("easy_solved")
        medium = auth_ev.get("medium_solved")
        hard = auth_ev.get("hard_solved")
        total = auth_ev.get("total_solved")
        if total is None and all(isinstance(v, (int, float)) for v in (easy, medium, hard)):
            total = int(easy) + int(medium) + int(hard)

        anomalies: list[AnomalyFinding] = []
        recommendations: list[str] = []

        if total is None:
            recommendations.append(
                "Upload student-authorized LeetCode summary export (Easy/Medium/Hard counts and contest rating) because no official public API is available."
            )
        elif (
            isinstance(easy, (int, float))
            and isinstance(medium, (int, float))
            and isinstance(hard, (int, float))
            and total is not None
            and (easy + medium + hard) != total
        ):
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="DIFFICULTY_SUM_MISMATCH",
                    severity="MEDIUM",
                    description="Reported Easy + Medium + Hard problem counts do not match total solved count.",
                    evidence_detail={"total": total, "sum": easy + medium + hard},
                )
            )

        activity = {
            "total_solved": total,
            "easy_solved": easy,
            "medium_solved": medium,
            "hard_solved": hard,
            "contest_rating": auth_ev.get("contest_rating"),
            "recent_submissions_30d": auth_ev.get("recent_submissions_30d"),
            "evidence_mode": "student_authorized_export" if auth_ev else "public_reachability_only",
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
        own_score = 100.0 if ownership.verified else (45.0 if ownership.ownership_status == "SELF_ATTESTED" else 0.0)
        metrics = [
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
            )
        ]

        total = activity.get("total_solved")
        if total is not None:
            s_score = min(100.0, (float(total) / 250.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="problems_solved",
                    metric_value=float(total),
                    metric_unit="problems",
                    normalized_score=round(s_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="student_authorized_export",
                    evidence_url=url,
                    confidence=0.75,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="problems_solved",
                    metric_value=None,
                    metric_unit="problems",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="unavailable_official_api",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        med = activity.get("medium_solved")
        hard = activity.get("hard_solved")
        if med is not None and hard is not None:
            weighted = float(med) + float(hard) * 2.0
            diff_score = min(100.0, (weighted / 180.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="difficulty_balance",
                    metric_value=round(weighted, 1),
                    metric_unit="weighted_med_hard",
                    normalized_score=round(diff_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="student_authorized_export",
                    evidence_url=url,
                    confidence=0.75,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="difficulty_balance",
                    metric_value=None,
                    metric_unit="weighted_med_hard",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="unavailable_official_api",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        cr = activity.get("contest_rating")
        if cr is not None:
            c_score = min(100.0, max(10.0, ((float(cr) - 1300.0) / 700.0) * 100.0))
            metrics.append(
                CollectedMetric(
                    metric_name="contest_performance",
                    metric_value=float(cr),
                    metric_unit="rating",
                    normalized_score=round(c_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="student_authorized_export",
                    evidence_url=url,
                    confidence=0.75,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="contest_performance",
                    metric_value=None,
                    metric_unit="rating",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="unavailable_official_api",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        rec = activity.get("recent_submissions_30d")
        if rec is not None:
            r_score = min(100.0, (float(rec) / 20.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="recent_activity",
                    metric_value=float(rec),
                    metric_unit="submissions_30d",
                    normalized_score=round(r_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="student_authorized_export",
                    evidence_url=url,
                    confidence=0.75,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="recent_activity",
                    metric_value=None,
                    metric_unit="submissions_30d",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="unavailable_official_api",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        return metrics

    async def generate_verification_result(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> AdapterVerificationOutput:
        account_exists, val_error = await self.validate_profile(detection, client)
        if account_exists is False:
            return await super().generate_verification_result(detection, account_record, client)

        evidence_items, context, page_note = await self.collect_evidence(detection, account_record, client)
        ownership = await self.verify_ownership(detection, account_record, client, context=context)
        activity, anomalies, recommendations = self.analyze_activity(context, account_record)
        metrics = self.calculate_metrics(detection, context, activity, ownership)

        return AdapterVerificationOutput(
            platform=self.platform_name,
            username=detection.username,
            account_exists=account_exists,
            api_failed=False,
            api_error=val_error or page_note,
            ownership=ownership,
            evidence_items=evidence_items,
            metrics=metrics,
            anomalies=anomalies,
            activity_summary=activity,
            recommendations=recommendations,
        )
