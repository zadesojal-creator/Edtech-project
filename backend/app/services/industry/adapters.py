from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import threading
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.resilience import request_with_retry
from app.core.ssrf import UnsafeURLError, safe_http_get, validate_and_normalize_url
from app.models.eligibility_models import PlacementDrive
from app.models.gap_models import Company, JobDescription
from app.models.industry_models import IndustryDataSource
from app.services.gap.taxonomy import OCCUPATIONAL_STANDARDS
from app.services.industry.extractor import extract_text_and_jsonld_from_html


class SourceAdapterError(RuntimeError):
    """Raised when a configured source cannot be validated or accessed cleanly."""

    def __init__(self, message: str, *, blocked: bool = False):
        super().__init__(message)
        self.blocked = blocked


class BaseIndustrySourceAdapter(ABC):
    adapter_type: str = "BASE"

    def __init__(self, source: IndustryDataSource):
        self.source = source

    @abstractmethod
    def validate_source(self) -> tuple[bool, str]:
        """Verify configuration, credentials, or URL safety."""

    @abstractmethod
    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        """Fetch raw job records from this source."""

    async def fetch_job_details(self, raw_job: dict[str, Any]) -> dict[str, Any]:
        return raw_job

    def normalize_job_record(self, raw_job: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": str(raw_job.get("title") or "Untitled Role").strip(),
            "company_name": str(raw_job.get("company_name") or "Unspecified Company").strip(),
            "role_name": str(raw_job.get("role_name") or raw_job.get("title") or "Software Role").strip(),
            "industry": raw_job.get("industry"),
            "location": raw_job.get("location"),
            "raw_text": str(raw_job.get("raw_text") or "").strip(),
            "source_url": raw_job.get("source_url"),
            "source_type": raw_job.get("source_type") or self.adapter_type,
            "source_reliability": self.source.source_reliability,
            "company_id": raw_job.get("company_id"),
            "job_role_id": raw_job.get("job_role_id"),
            "job_description_id": raw_job.get("job_description_id"),
            "placement_drive_id": raw_job.get("placement_drive_id"),
            "posted_at": raw_job.get("posted_at"),
            "expires_at": raw_job.get("expires_at"),
            "external_posting_key": raw_job.get("external_posting_key"),
        }

    def check_freshness(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        last = self.source.last_collected_at
        if last and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        age_hours = round((now - last).total_seconds() / 3600.0, 2) if last else None
        return {
            "last_collected_at": last.isoformat() if last else None,
            "age_hours": age_hours,
            "is_stale": age_hours is None or age_hours > 24.0,
        }

    def get_source_metadata(self) -> dict[str, Any]:
        return {
            "id": self.source.id,
            "name": self.source.name,
            "adapter_type": self.source.adapter_type,
            "source_reliability": self.source.source_reliability,
            "health_status": self.source.health_status,
            "freshness": self.check_freshness(),
        }


class PlacementDriveAdapter(BaseIndustrySourceAdapter):
    adapter_type = "PLACEMENT_DRIVE_SYNC"

    def validate_source(self) -> tuple[bool, str]:
        return True, "Internal placement drive & recruiter JD repository is ready."

    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        inst_id = self.source.institution_id
        records: list[dict[str, Any]] = []

        drives = (
            db.query(PlacementDrive)
            .filter(
                PlacementDrive.institution_id == inst_id,
                PlacementDrive.drive_status != "CANCELLED",
            )
            .all()
        )
        linked_jd_ids: set[str] = set()
        for drv in drives:
            raw_parts = [f"Role: {drv.role_title}", f"Title: {drv.title}"]
            if drv.description:
                raw_parts.append(drv.description)
            if drv.required_skills:
                raw_parts.append("Required Skills: " + ", ".join(str(s) for s in drv.required_skills))

            jd_row = None
            if drv.job_description_id:
                linked_jd_ids.add(drv.job_description_id)
                jd_row = db.query(JobDescription).filter(JobDescription.id == drv.job_description_id).first()
                if jd_row and jd_row.raw_description:
                    raw_parts.append(jd_row.raw_description)

            combined = "\n".join(raw_parts).strip()
            if len(combined) < 20:
                continue

            comp_industry = None
            if drv.company_id:
                comp = db.query(Company).filter(Company.id == drv.company_id).first()
                if comp:
                    comp_industry = comp.industry

            records.append(
                {
                    "title": drv.title,
                    "company_name": drv.company_name,
                    "role_name": drv.role_title,
                    "industry": comp_industry,
                    "location": drv.job_location,
                    "raw_text": combined,
                    "source_type": "PLACEMENT_DRIVE",
                    "company_id": drv.company_id,
                    "job_role_id": jd_row.job_role_id if jd_row else None,
                    "job_description_id": drv.job_description_id,
                    "placement_drive_id": drv.id,
                    "posted_at": drv.application_open_at or drv.created_at,
                    "expires_at": drv.application_deadline,
                    "external_posting_key": f"drive:{drv.id}",
                }
            )

        # Also sync recruiter-submitted active JDs not yet linked to a drive
        jds = (
            db.query(JobDescription)
            .filter(
                JobDescription.institution_id == inst_id,
                JobDescription.is_active.is_(True),
            )
            .all()
        )
        for jd in jds:
            if jd.id in linked_jd_ids or jd.source_type == "INDUSTRY_DEMAND_APPROVED":
                continue
            comp_name = jd.company.name if jd.company else "Partner Recruiter"
            role_name = jd.job_role.role_category if jd.job_role else jd.title
            records.append(
                {
                    "title": jd.title,
                    "company_name": comp_name,
                    "role_name": role_name,
                    "industry": jd.company.industry if jd.company else None,
                    "location": jd.company.location if jd.company else None,
                    "raw_text": jd.raw_description,
                    "source_url": jd.source_url,
                    "source_type": jd.source_type,
                    "company_id": jd.company_id,
                    "job_role_id": jd.job_role_id,
                    "job_description_id": jd.id,
                    "posted_at": jd.retrieved_at,
                    "external_posting_key": f"jd:{jd.id}:v{jd.current_version}",
                }
            )

        return records


class CompanyCareerPageAdapter(BaseIndustrySourceAdapter):
    adapter_type = "COMPANY_CAREER_PAGE"

    def validate_source(self) -> tuple[bool, str]:
        if not self.source.endpoint_url:
            return False, "Missing company career page URL."
        try:
            validate_and_normalize_url(self.source.endpoint_url, resolve_dns=False)
            return True, "Valid public career URL format."
        except UnsafeURLError as exc:
            return False, f"SSRF/URL validation failed: {exc}"

    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        if not self.source.endpoint_url:
            raise SourceAdapterError("Missing career page endpoint_url.", blocked=True)
        settings = get_settings()
        try:
            norm_url = validate_and_normalize_url(self.source.endpoint_url, resolve_dns=True)
        except UnsafeURLError as exc:
            raise SourceAdapterError(f"Blocked unsafe URL: {exc}", blocked=True) from exc

        async def _do_fetch(client: httpx.AsyncClient):
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    norm_url,
                    headers={"User-Agent": "SkillBridge-IndustryDemandAgent/1.0"},
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=True,
                ),
                attempts=2,
            )
            if resp.status_code in {401, 403, 429}:
                raise SourceAdapterError(
                    f"BLOCKED: Source returned HTTP {resp.status_code} (login, anti-bot, or rate limit restriction).",
                    blocked=True,
                )
            if resp.status_code != 200:
                raise SourceAdapterError(f"Career URL returned HTTP {resp.status_code}.")

            text_body, jsonld = extract_text_and_jsonld_from_html(resp.text)
            title = str(jsonld.get("title") or self.source.name).strip()
            hiring_org = jsonld.get("hiringOrganization")
            company_name = (
                hiring_org.get("name")
                if isinstance(hiring_org, dict) and hiring_org.get("name")
                else self.source.name
            )
            desc = str(jsonld.get("description") or text_body).strip()
            return [
                {
                    "title": title,
                    "company_name": str(company_name),
                    "role_name": title,
                    "raw_text": desc,
                    "source_url": norm_url,
                    "source_type": "COMPANY_CAREER_PAGE",
                    "posted_at": datetime.now(timezone.utc),
                    "external_posting_key": f"url:{norm_url}",
                }
            ]

        if http_client is not None:
            return await _do_fetch(http_client)
        async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
            return await _do_fetch(client)


class AuthorizedJobAPIAdapter(BaseIndustrySourceAdapter):
    adapter_type = "AUTHORIZED_JOB_API"

    def validate_source(self) -> tuple[bool, str]:
        settings = get_settings()
        provider = (self.source.api_provider or "adzuna").lower()
        if provider == "adzuna":
            if not settings.ADZUNA_APP_ID or not settings.ADZUNA_APP_KEY:
                return (
                    False,
                    "BLOCKED: ADZUNA_APP_ID and ADZUNA_APP_KEY environment credentials are not configured.",
                )
            return True, "Adzuna authorized API credentials configured."
        return False, f"BLOCKED: No authorized API credentials handler for provider '{provider}'."

    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        ok, reason = self.validate_source()
        if not ok:
            raise SourceAdapterError(reason, blocked=True)

        settings = get_settings()
        url = (
            self.source.endpoint_url
            or f"https://api.adzuna.com/v1/api/jobs/{settings.ADZUNA_COUNTRY}/search/1"
        )
        try:
            norm_url = validate_and_normalize_url(url, resolve_dns=True)
        except UnsafeURLError as exc:
            raise SourceAdapterError(f"Blocked unsafe API URL: {exc}", blocked=True) from exc

        params = {
            "app_id": settings.ADZUNA_APP_ID,
            "app_key": settings.ADZUNA_APP_KEY,
            "results_per_page": 20,
            "what": "software engineer developer data",
        }

        async def _call(client: httpx.AsyncClient):
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    norm_url,
                    params=params,
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=True,
                ),
                attempts=2,
            )
            if resp.status_code in {401, 403, 429}:
                raise SourceAdapterError(
                    f"BLOCKED: Authorized API returned HTTP {resp.status_code}.", blocked=True
                )
            if resp.status_code != 200:
                raise SourceAdapterError(f"Authorized API returned HTTP {resp.status_code}.")
            payload = resp.json()
            out = []
            for r in payload.get("results", []):
                comp = (r.get("company") or {}).get("display_name") or "Authorized API Employer"
                loc = (r.get("location") or {}).get("display_name")
                title = r.get("title") or "Software Engineer"
                desc = r.get("description") or ""
                if len(desc) < 20:
                    continue
                out.append(
                    {
                        "title": title,
                        "company_name": comp,
                        "role_name": title,
                        "location": loc,
                        "raw_text": desc,
                        "source_url": r.get("redirect_url") or norm_url,
                        "source_type": "AUTHORIZED_JOB_API",
                        "external_posting_key": f"adzuna:{r.get('id')}",
                    }
                )
            return out

        if http_client is not None:
            return await _call(http_client)
        async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
            return await _call(client)


class PublicDatasetAdapter(BaseIndustrySourceAdapter):
    adapter_type = "PUBLIC_DATASET"

    def validate_source(self) -> tuple[bool, str]:
        return True, "Maintained O*NET / ESCO occupational baseline dataset available."

    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        out = []
        for std in OCCUPATIONAL_STANDARDS:
            out.append(
                {
                    "title": std["title"],
                    "company_name": "O*NET / ESCO Public Standard",
                    "role_name": std["role_category"],
                    "raw_text": std["description_text"],
                    "source_url": std["source_url"],
                    "source_type": "PUBLIC_OCCUPATIONAL_STANDARD",
                    "external_posting_key": f"onet:{std['standard_id']}",
                }
            )
        return out


class ManualJobDescriptionAdapter(BaseIndustrySourceAdapter):
    adapter_type = "MANUAL_UPLOAD"

    def validate_source(self) -> tuple[bool, str]:
        return True, "Manual PDF/DOCX/text ingestion endpoint active."

    async def fetch_jobs(
        self, db: Session, *, http_client: Optional[httpx.AsyncClient] = None
    ) -> list[dict[str, Any]]:
        return []


ADAPTER_REGISTRY: dict[str, type[BaseIndustrySourceAdapter]] = {
    "PLACEMENT_DRIVE_SYNC": PlacementDriveAdapter,
    "COMPANY_CAREER_PAGE": CompanyCareerPageAdapter,
    "AUTHORIZED_JOB_API": AuthorizedJobAPIAdapter,
    "PUBLIC_DATASET": PublicDatasetAdapter,
    "MANUAL_UPLOAD": ManualJobDescriptionAdapter,
}


def get_source_adapter(source: IndustryDataSource) -> BaseIndustrySourceAdapter:
    cls = ADAPTER_REGISTRY.get(source.adapter_type)
    if cls is None:
        raise SourceAdapterError(f"Unsupported adapter type '{source.adapter_type}'.")
    return cls(source)


_DEFAULT_SOURCES_LOCK = threading.Lock()


def ensure_default_sources(db: Session, institution_id: str) -> list[IndustryDataSource]:
    with _DEFAULT_SOURCES_LOCK:
        existing = (
            db.query(IndustryDataSource)
            .filter(IndustryDataSource.institution_id == institution_id)
            .all()
        )
        existing_types = {s.adapter_type for s in existing}
        defaults = [
            {
                "name": "Institution Placement Drives & Partner JDs",
                "adapter_type": "PLACEMENT_DRIVE_SYNC",
                "source_reliability": "HIGH",
                "terms_notes": "Authorized first-party campus placement drive and recruiter job descriptions.",
                "is_enabled": True,
                "health_status": "HEALTHY",
            },
            {
                "name": "O*NET & ESCO Public Occupational Standards",
                "adapter_type": "PUBLIC_DATASET",
                "endpoint_url": "https://www.onetonline.org/",
                "source_reliability": "HIGH",
                "terms_notes": "Open occupational competency taxonomy reference baseline.",
                "is_enabled": True,
                "health_status": "HEALTHY",
            },
            {
                "name": "Adzuna Authorized Job Board API",
                "adapter_type": "AUTHORIZED_JOB_API",
                "api_provider": "adzuna",
                "credentials_env_prefix": "ADZUNA_",
                "terms_notes": "Requires ADZUNA_APP_ID and ADZUNA_APP_KEY credentials.",
                "is_enabled": False,
                "health_status": "BLOCKED",
                "last_error": "Requires ADZUNA_APP_ID and ADZUNA_APP_KEY credentials.",
            },
        ]
        created = False
        for d in defaults:
            if d["adapter_type"] not in existing_types:
                row = IndustryDataSource(institution_id=institution_id, **d)
                db.add(row)
                existing.append(row)
                created = True
        if created:
            db.commit()
        return existing
