import base64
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


class KaggleAdapter(BasePlatformAdapter):
    platform_name = "kaggle"
    display_name = "Kaggle"
    supports_official_api = True
    supports_ownership_challenge = True

    def _kaggle_auth_headers(self) -> dict[str, str]:
        settings = get_settings()
        headers = {"User-Agent": "SkillBridge-AI-Verifier/1.0"}
        if settings.KAGGLE_USERNAME and settings.KAGGLE_KEY:
            token = base64.b64encode(
                f"{settings.KAGGLE_USERNAME}:{settings.KAGGLE_KEY}".encode("utf-8")
            ).decode("utf-8")
            headers["Authorization"] = f"Basic {token}"
        return headers

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        if not detection.username:
            return False, "Missing Kaggle username."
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
                return False, f"Kaggle profile '{detection.username}' was not found."
            if resp.status_code in (200, 301, 302):
                return True, None
            return None, f"Kaggle profile returned HTTP {resp.status_code}."
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return None, f"Kaggle reachability check failed: {exc}"
        except Exception as exc:
            return None, f"Kaggle validation error: {exc}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        username = detection.username or ""
        settings = get_settings()
        evidence_items: list[EvidenceItem] = []
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        context: dict[str, Any] = {
            "username": username,
            "authorized_evidence": auth_ev,
            "kernels": [],
            "datasets": [],
        }

        # Official Kaggle API endpoints (when credentials are configured)
        if settings.KAGGLE_USERNAME and settings.KAGGLE_KEY:
            headers = self._kaggle_auth_headers()
            try:
                k_resp = await request_with_retry(
                    lambda: safe_http_get(
                        client,
                        "https://www.kaggle.com/api/v1/kernels/list",
                        headers=headers,
                        params={"user": username, "pageSize": 20},
                        max_bytes=settings.MAX_RESPONSE_BYTES,
                        resolve_dns=False,
                    )
                )
                if k_resp.status_code == 200:
                    kernels = k_resp.json()
                    context["kernels"] = kernels if isinstance(kernels, list) else []
                    evidence_items.append(
                        EvidenceItem(
                            platform=self.platform_name,
                            evidence_type="kaggle_official_kernels",
                            source_url=f"https://www.kaggle.com/{username}/code",
                            reliability="HIGH",
                            collected_successfully=True,
                            raw_payload={"kernel_count": len(context["kernels"])},
                        )
                    )
            except Exception as exc:
                evidence_items.append(
                    EvidenceItem(
                        platform=self.platform_name,
                        evidence_type="kaggle_official_kernels",
                        source_url=f"https://www.kaggle.com/{username}/code",
                        reliability="LOW",
                        collected_successfully=False,
                        error_detail=str(exc),
                    )
                )

            try:
                d_resp = await request_with_retry(
                    lambda: safe_http_get(
                        client,
                        "https://www.kaggle.com/api/v1/datasets/list",
                        headers=headers,
                        params={"user": username, "pageSize": 20},
                        max_bytes=settings.MAX_RESPONSE_BYTES,
                        resolve_dns=False,
                    )
                )
                if d_resp.status_code == 200:
                    datasets = d_resp.json()
                    context["datasets"] = datasets if isinstance(datasets, list) else []
                    evidence_items.append(
                        EvidenceItem(
                            platform=self.platform_name,
                            evidence_type="kaggle_official_datasets",
                            source_url=f"https://www.kaggle.com/{username}/datasets",
                            reliability="HIGH",
                            collected_successfully=True,
                            raw_payload={"dataset_count": len(context["datasets"])},
                        )
                    )
            except Exception as exc:
                evidence_items.append(
                    EvidenceItem(
                        platform=self.platform_name,
                        evidence_type="kaggle_official_datasets",
                        source_url=f"https://www.kaggle.com/{username}/datasets",
                        reliability="LOW",
                        collected_successfully=False,
                        error_detail=str(exc),
                    )
                )
        else:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="kaggle_api_credentials_status",
                    source_url=detection.normalized_url,
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail="Kaggle API credentials not configured on server; using public/authorized evidence.",
                )
            )

        if auth_ev:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="kaggle_authorized_export",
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
                explanation="Kaggle profile ownership manually verified by T&P administrator.",
            )
        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("ownership_proof_url"):
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_EVIDENCE_SUBMISSION",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation="Student submitted Kaggle ownership evidence pending T&P review.",
            )
        return OwnershipCheckResult(
            ownership_status="UNVERIFIED",
            method="MANUAL_OR_EXPORT_REQUIRED",
            verified=False,
            explanation="Verify Kaggle ownership by submitting profile proof or requesting T&P verification.",
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        auth_ev = context.get("authorized_evidence") or {}
        kernels = context.get("kernels") or []
        datasets = context.get("datasets") or []

        notebook_count = len(kernels) if kernels else auth_ev.get("notebooks_count")
        dataset_count = len(datasets) if datasets else auth_ev.get("datasets_count")
        competitions = auth_ev.get("competitions_count")
        medals = auth_ev.get("medals_count")

        recommendations: list[str] = []
        if notebook_count is None and competitions is None:
            recommendations.append(
                "Configure Kaggle API keys or submit authorized Kaggle competition/notebook evidence for full scoring."
            )

        activity = {
            "notebooks_count": notebook_count,
            "datasets_count": dataset_count,
            "competitions_count": competitions,
            "medals_count": medals,
            "tier": auth_ev.get("tier"),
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

        nb = activity.get("notebooks_count")
        metrics.append(
            CollectedMetric(
                metric_name="public_notebooks",
                metric_value=float(nb) if nb is not None else None,
                metric_unit="notebooks",
                normalized_score=round(min(100.0, (float(nb) / 8.0) * 100.0), 2) if nb is not None else None,
                source_platform=self.platform_name,
                evidence_source="kaggle_api_or_export",
                evidence_url=url,
                confidence=0.9 if context.get("kernels") else (0.7 if nb is not None else 0.0),
                collected_successfully=nb is not None,
            )
        )

        ds = activity.get("datasets_count")
        metrics.append(
            CollectedMetric(
                metric_name="public_datasets",
                metric_value=float(ds) if ds is not None else None,
                metric_unit="datasets",
                normalized_score=round(min(100.0, (float(ds) / 4.0) * 100.0), 2) if ds is not None else None,
                source_platform=self.platform_name,
                evidence_source="kaggle_api_or_export",
                evidence_url=url,
                confidence=0.9 if context.get("datasets") else (0.7 if ds is not None else 0.0),
                collected_successfully=ds is not None,
            )
        )

        comp = activity.get("competitions_count")
        metrics.append(
            CollectedMetric(
                metric_name="competition_participation",
                metric_value=float(comp) if comp is not None else None,
                metric_unit="competitions",
                normalized_score=round(min(100.0, (float(comp) / 5.0) * 100.0), 2) if comp is not None else None,
                source_platform=self.platform_name,
                evidence_source="kaggle_authorized_export",
                evidence_url=url,
                confidence=0.75 if comp is not None else 0.0,
                collected_successfully=comp is not None,
            )
        )

        med = activity.get("medals_count")
        metrics.append(
            CollectedMetric(
                metric_name="medals_and_achievements",
                metric_value=float(med) if med is not None else None,
                metric_unit="medals",
                normalized_score=round(min(100.0, (float(med) / 3.0) * 100.0), 2) if med is not None else None,
                source_platform=self.platform_name,
                evidence_source="kaggle_authorized_export",
                evidence_url=url,
                confidence=0.75 if med is not None else 0.0,
                collected_successfully=med is not None,
            )
        )
        return metrics
