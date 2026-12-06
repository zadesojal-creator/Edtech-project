from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import httpx

from app.services.platform_detector import PlatformDetectionResult


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class CollectedMetric:
    metric_name: str
    metric_value: float | None  # None when unavailable (NEVER 0)
    metric_unit: str | None
    normalized_score: float | None  # 0..100 when collected, else None
    source_platform: str
    evidence_source: str
    evidence_url: str | None
    confidence: float
    collected_successfully: bool
    collected_at: datetime = field(default_factory=utcnow)


@dataclass
class EvidenceItem:
    platform: str
    evidence_type: str
    source_url: str | None
    reliability: str  # HIGH | MEDIUM | LOW
    collected_successfully: bool
    raw_payload: dict[str, Any] | None = None
    error_detail: str | None = None
    collected_at: datetime = field(default_factory=utcnow)


@dataclass
class AnomalyFinding:
    anomaly_code: str
    severity: str  # LOW | MEDIUM | CRITICAL
    description: str
    evidence_detail: dict[str, Any] | None = None


@dataclass
class OwnershipCheckResult:
    ownership_status: str
    method: str
    verified: bool
    evidence_ref: str | None = None
    explanation: str = ""


@dataclass
class AdapterVerificationOutput:
    platform: str
    username: str | None
    account_exists: bool | None  # None if API failed / indeterminate
    api_failed: bool = False
    api_error: str | None = None
    ownership: OwnershipCheckResult = field(
        default_factory=lambda: OwnershipCheckResult(
            ownership_status="UNVERIFIED",
            method="NONE",
            verified=False,
            explanation="Ownership not verified yet.",
        )
    )
    evidence_items: list[EvidenceItem] = field(default_factory=list)
    metrics: list[CollectedMetric] = field(default_factory=list)
    anomalies: list[AnomalyFinding] = field(default_factory=list)
    activity_summary: dict[str, Any] = field(default_factory=dict)
    recommendations: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class BasePlatformAdapter(ABC):
    """
    Common interface implemented by all SkillBridge AI platform verifiers.
    Adding a new platform requires implementing a subclass and registering it.
    """

    platform_name: str = "base"
    display_name: str = "Base Platform"
    supports_official_api: bool = False
    supports_ownership_challenge: bool = False

    def detect_platform(self, detection: PlatformDetectionResult) -> bool:
        return detection.platform == self.platform_name

    @abstractmethod
    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        """Return (account_exists, error_message)."""

    @abstractmethod
    async def verify_ownership(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
        context: dict[str, Any] | None = None,
    ) -> OwnershipCheckResult:
        """Check whether the external account belongs to the authenticated student."""

    @abstractmethod
    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        """Collect permitted public or student-authorized evidence. Return (items, context, api_error)."""

    @abstractmethod
    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        """Analyze activity consistency, quality indicators, and anomalies."""

    @abstractmethod
    def calculate_metrics(
        self,
        detection: PlatformDetectionResult,
        context: dict[str, Any],
        activity: dict[str, Any],
        ownership: OwnershipCheckResult,
    ) -> list[CollectedMetric]:
        """Produce standardized CollectedMetric items. Missing metrics must have metric_value=None."""

    async def generate_verification_result(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> AdapterVerificationOutput:
        """Execute the full adapter pipeline for one submitted profile."""
        account_exists, val_error = await self.validate_profile(detection, client)

        if account_exists is False:
            return AdapterVerificationOutput(
                platform=self.platform_name,
                username=detection.username,
                account_exists=False,
                api_failed=False,
                api_error=val_error,
                ownership=OwnershipCheckResult(
                    ownership_status="UNVERIFIED",
                    method="NONE",
                    verified=False,
                    explanation="Cannot verify ownership because the external profile was not found.",
                ),
                evidence_items=[
                    EvidenceItem(
                        platform=self.platform_name,
                        evidence_type="account_lookup",
                        source_url=detection.normalized_url,
                        reliability="HIGH",
                        collected_successfully=True,
                        raw_payload={"exists": False, "reason": val_error},
                    )
                ],
                recommendations=[
                    f"Confirm the {self.display_name} profile URL is spelled correctly and publicly visible."
                ],
            )

        if account_exists is None and val_error:
            return AdapterVerificationOutput(
                platform=self.platform_name,
                username=detection.username,
                account_exists=None,
                api_failed=True,
                api_error=val_error,
                evidence_items=[
                    EvidenceItem(
                        platform=self.platform_name,
                        evidence_type="account_lookup",
                        source_url=detection.normalized_url,
                        reliability="LOW",
                        collected_successfully=False,
                        error_detail=val_error,
                    )
                ],
                recommendations=[
                    f"{self.display_name} API or endpoint was temporarily unavailable ({val_error}). Retry verification later or upload authorized evidence."
                ],
            )

        evidence_items, context, api_error = await self.collect_evidence(detection, account_record, client)
        # Pass context down so ownership check can reuse fetched bio/profile data without duplicate API calls
        context["__profile_exists"] = account_exists
        ownership = await self.verify_ownership(detection, account_record, client, context=context)

        activity, anomalies, recommendations = self.analyze_activity(context, account_record)
        metrics = self.calculate_metrics(detection, context, activity, ownership)

        return AdapterVerificationOutput(
            platform=self.platform_name,
            username=detection.username,
            account_exists=account_exists,
            api_failed=bool(api_error),
            api_error=api_error,
            ownership=ownership,
            evidence_items=evidence_items,
            metrics=metrics,
            anomalies=anomalies,
            activity_summary=activity,
            recommendations=recommendations,
        )
