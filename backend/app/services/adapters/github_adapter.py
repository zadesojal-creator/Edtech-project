from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
import base64
import httpx

from app.core.config import get_settings
from app.core.resilience import RateLimitError, api_response_cache, request_with_retry
from app.core.ssrf import safe_http_get
from app.services.adapters.base import (
    AnomalyFinding,
    BasePlatformAdapter,
    CollectedMetric,
    EvidenceItem,
    OwnershipCheckResult,
)
from app.services.platform_detector import PlatformDetectionResult


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class GitHubAdapter(BasePlatformAdapter):
    platform_name = "github"
    display_name = "GitHub"
    supports_official_api = True
    supports_ownership_challenge = True

    def _headers(self) -> dict[str, str]:
        settings = get_settings()
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "SkillBridge-AI-Verifier/1.0",
        }
        if settings.GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
        return headers

    async def _fetch_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        cache_key: str,
        params: dict | None = None,
        bypass_cache: bool = False,
    ) -> tuple[int, Any | None, str | None]:
        if not bypass_cache:
            cached = api_response_cache.get(cache_key)
            if cached is not None:
                return 200, cached, None

        settings = get_settings()
        try:
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    url,
                    headers=self._headers(),
                    params=params,
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=False,  # github.com API endpoint
                )
            )
        except RateLimitError as exc:
            return 429, None, str(exc)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return 503, None, f"GitHub API request failed: {exc}"
        except Exception as exc:
            return 500, None, f"Unexpected GitHub error: {exc}"

        if resp.status_code == 200:
            data = resp.json()
            api_response_cache.set(cache_key, data, settings.EVIDENCE_CACHE_TTL_SECONDS)
            return 200, data, None
        return resp.status_code, None, f"GitHub API returned HTTP {resp.status_code}"

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        username = detection.username
        if not username:
            return False, "Missing GitHub username."
        url = f"https://api.github.com/users/{username}"
        status_code, _, err = await self._fetch_json(client, url, f"gh:user:{username.lower()}")
        if status_code == 200:
            return True, None
        if status_code == 404:
            return False, f"GitHub account '{username}' does not exist."
        return None, err or f"GitHub API status {status_code}"

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        username = detection.username or ""
        evidence_items: list[EvidenceItem] = []
        context: dict[str, Any] = {"username": username}
        api_errors: list[str] = []

        needs_live_challenge_check = bool(
            getattr(account_record, "ownership_challenge_token", None)
            and getattr(account_record, "ownership_status", "") not in ("VERIFIED", "MANUAL_VERIFIED")
        )

        # 1. User profile
        u_code, user_data, u_err = await self._fetch_json(
            client,
            f"https://api.github.com/users/{username}",
            f"gh:user:{username.lower()}",
            bypass_cache=needs_live_challenge_check,
        )
        if u_code == 200 and isinstance(user_data, dict):
            context["user"] = user_data
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_user_profile",
                    source_url=f"https://api.github.com/users/{username}",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={
                        "login": user_data.get("login"),
                        "name": user_data.get("name"),
                        "bio": user_data.get("bio"),
                        "blog": user_data.get("blog"),
                        "public_repos": user_data.get("public_repos"),
                        "followers": user_data.get("followers"),
                        "created_at": user_data.get("created_at"),
                        "updated_at": user_data.get("updated_at"),
                    },
                )
            )
        else:
            api_errors.append(u_err or "Failed to fetch GitHub user profile.")
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_user_profile",
                    source_url=f"https://api.github.com/users/{username}",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=u_err,
                )
            )

        # 2. Public repositories (up to 30)
        r_code, repos_data, r_err = await self._fetch_json(
            client,
            f"https://api.github.com/users/{username}/repos",
            f"gh:repos:{username.lower()}",
            params={"per_page": 30, "sort": "updated"},
        )
        repos: list[dict] = []
        if r_code == 200 and isinstance(repos_data, list):
            repos = repos_data
            context["repos"] = repos
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_repositories",
                    source_url=f"https://api.github.com/users/{username}/repos",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={
                        "count": len(repos),
                        "repos": [
                            {
                                "name": r.get("name"),
                                "fork": r.get("fork"),
                                "language": r.get("language"),
                                "stargazers_count": r.get("stargazers_count"),
                                "size": r.get("size"),
                                "has_description": bool(r.get("description")),
                                "license": (r.get("license") or {}).get("spdx_id"),
                                "pushed_at": r.get("pushed_at"),
                                "created_at": r.get("created_at"),
                            }
                            for r in repos[:20]
                        ],
                    },
                )
            )
        else:
            api_errors.append(r_err or "Failed to fetch repositories.")
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_repositories",
                    source_url=f"https://api.github.com/users/{username}/repos",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=r_err,
                )
            )

        # 3. Public events
        e_code, events_data, e_err = await self._fetch_json(
            client,
            f"https://api.github.com/users/{username}/events/public",
            f"gh:events:{username.lower()}",
            params={"per_page": 30},
        )
        if e_code == 200 and isinstance(events_data, list):
            context["events"] = events_data
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_public_events",
                    source_url=f"https://api.github.com/users/{username}/events/public",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={
                        "event_count": len(events_data),
                        "event_types": dict(Counter(ev.get("type", "Unknown") for ev in events_data)),
                    },
                )
            )
        else:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_public_events",
                    source_url=f"https://api.github.com/users/{username}/events/public",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=e_err,
                )
            )

        # 4. Inspect up to 5 non-fork repos for README, tests, docs, and dependency/security indicators
        source_repos = [r for r in repos if not r.get("fork")][:5]
        repo_inspections: list[dict[str, Any]] = []
        readme_snippets: list[str] = []
        for repo in source_repos:
            repo_name = repo.get("name")
            if not repo_name:
                continue
            inspection: dict[str, Any] = {
                "repo": repo_name,
                "readme_length": 0,
                "has_tests": False,
                "has_docs": False,
                "has_ci": False,
                "has_dependency_manifest": False,
                "has_security_policy": False,
            }
            rm_code, rm_data, _ = await self._fetch_json(
                client,
                f"https://api.github.com/repos/{username}/{repo_name}/readme",
                f"gh:readme:{username.lower()}:{repo_name.lower()}",
            )
            if rm_code == 200 and isinstance(rm_data, dict):
                content_b64 = rm_data.get("content") or ""
                try:
                    decoded = base64.b64decode(content_b64).decode("utf-8", errors="ignore")
                except Exception:
                    decoded = ""
                inspection["readme_length"] = len(decoded.strip())
                inspection["has_docs"] = len(decoded.strip()) >= 120
                if decoded:
                    readme_snippets.append(decoded[:2000])

            c_code, c_data, _ = await self._fetch_json(
                client,
                f"https://api.github.com/repos/{username}/{repo_name}/contents",
                f"gh:contents:{username.lower()}:{repo_name.lower()}",
            )
            if c_code == 200 and isinstance(c_data, list):
                names = {str(item.get("name", "")).lower() for item in c_data}
                inspection["has_tests"] = any(
                    n in names for n in ("tests", "test", "__tests__", "spec", "pytest.ini", "jest.config.js", "vitest.config.ts")
                )
                inspection["has_ci"] = ".github" in names or ".gitlab-ci.yml" in names
                inspection["has_dependency_manifest"] = any(
                    n in names
                    for n in (
                        "requirements.txt", "pyproject.toml", "package.json", "package-lock.json",
                        "poetry.lock", "pom.xml", "build.gradle", "go.mod", "cargo.toml",
                    )
                )
                inspection["has_security_policy"] = "security.md" in names or ".dependabot" in names or "license" in names

            repo_inspections.append(inspection)

        context["repo_inspections"] = repo_inspections
        context["readme_snippets"] = readme_snippets
        if repo_inspections:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="github_repo_structure_inspection",
                    source_url=f"https://github.com/{username}",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={"inspected_repos": repo_inspections},
                )
            )

        return evidence_items, context, ("; ".join(api_errors) if api_errors and not context.get("user") else None)

    async def verify_ownership(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
        context: dict[str, Any] | None = None,
    ) -> OwnershipCheckResult:
        existing_status = getattr(account_record, "ownership_status", "UNVERIFIED")
        if existing_status == "MANUAL_VERIFIED":
            return OwnershipCheckResult(
                ownership_status="MANUAL_VERIFIED",
                method=getattr(account_record, "ownership_method", None) or "MANUAL_ADMIN_APPROVAL",
                verified=True,
                evidence_ref=getattr(account_record, "ownership_evidence_ref", None),
                explanation="Account ownership was manually verified by T&P administrator.",
            )

        token = getattr(account_record, "ownership_challenge_token", None)
        user_data = (context or {}).get("user") or {}
        repos = (context or {}).get("repos") or []
        readme_snippets = (context or {}).get("readme_snippets") or []

        if token:
            bio = str(user_data.get("bio") or "")
            blog = str(user_data.get("blog") or "")
            if token in bio or token in blog:
                return OwnershipCheckResult(
                    ownership_status="VERIFIED",
                    method="PUBLIC_PROFILE_TOKEN",
                    verified=True,
                    evidence_ref=f"https://github.com/{detection.username}",
                    explanation="Ownership challenge token matched in public GitHub bio/website field.",
                )
            for r in repos:
                if token in str(r.get("description") or ""):
                    return OwnershipCheckResult(
                        ownership_status="VERIFIED",
                        method="REPOSITORY_TOKEN",
                        verified=True,
                        evidence_ref=r.get("html_url"),
                        explanation=f"Ownership challenge token matched in repository '{r.get('name')}' description.",
                    )
            for snippet in readme_snippets:
                if token in snippet:
                    return OwnershipCheckResult(
                        ownership_status="VERIFIED",
                        method="REPOSITORY_README_TOKEN",
                        verified=True,
                        evidence_ref=f"https://github.com/{detection.username}",
                        explanation="Ownership challenge token matched in a public repository README.",
                    )
            return OwnershipCheckResult(
                ownership_status="CHALLENGE_PENDING",
                method="PUBLIC_PROFILE_TOKEN",
                verified=False,
                explanation=(
                    f"Challenge token '{token}' was not yet detected in GitHub bio, repository description, or README."
                ),
            )

        auth_ev = getattr(account_record, "authorized_evidence", None) or {}
        if auth_ev.get("oauth_verified") or auth_ev.get("ownership_proof_url"):
            return OwnershipCheckResult(
                ownership_status="SELF_ATTESTED",
                method="STUDENT_EVIDENCE_SUBMISSION",
                verified=False,
                evidence_ref=auth_ev.get("ownership_proof_url"),
                explanation="Student submitted ownership proof awaiting challenge match or T&P confirmation.",
            )

        return OwnershipCheckResult(
            ownership_status="UNVERIFIED",
            method="CHALLENGE_NOT_INITIATED",
            verified=False,
            explanation="Generate a challenge token and place it in your GitHub bio or repo README to verify ownership.",
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        user = context.get("user") or {}
        repos = context.get("repos") or []
        events = context.get("events") or []
        inspections = context.get("repo_inspections") or []

        total_repos = len(repos)
        source_repos = [r for r in repos if not r.get("fork")]
        forked_repos = [r for r in repos if r.get("fork")]
        original_ratio = (len(source_repos) / total_repos) if total_repos > 0 else 0.0

        langs = Counter(r.get("language") for r in source_repos if r.get("language"))
        with_desc = sum(1 for r in source_repos if (r.get("description") or "").strip())
        desc_ratio = (with_desc / len(source_repos)) if source_repos else 0.0

        now = datetime.now(timezone.utc)
        cutoff_90 = now - timedelta(days=90)
        recent_pushes = 0
        for r in source_repos:
            dt = _parse_iso_dt(r.get("pushed_at"))
            if dt and dt >= cutoff_90:
                recent_pushes += 1

        push_events = [e for e in events if e.get("type") in ("PushEvent", "PullRequestEvent", "CreateEvent")]

        avg_readme_len = (
            sum(i["readme_length"] for i in inspections) / len(inspections) if inspections else 0.0
        )
        test_ratio = (sum(1 for i in inspections if i["has_tests"]) / len(inspections)) if inspections else 0.0
        doc_ratio = (sum(1 for i in inspections if i["has_docs"]) / len(inspections)) if inspections else 0.0
        sec_ratio = (
            sum(1 for i in inspections if (i["has_dependency_manifest"] or i["has_security_policy"] or i["has_ci"]))
            / len(inspections)
            if inspections
            else 0.0
        )

        anomalies: list[AnomalyFinding] = []
        recommendations: list[str] = []

        if total_repos >= 5 and len(source_repos) == 0:
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="ONLY_FORKED_REPOSITORIES",
                    severity="MEDIUM",
                    description="All visible public repositories are forks with no original source repositories.",
                    evidence_detail={"total_repos": total_repos, "forked_repos": len(forked_repos)},
                )
            )
            recommendations.append("Add original projects you authored to demonstrate independent engineering work.")

        empty_repos = [r.get("name") for r in source_repos if (r.get("size") or 0) == 0]
        if len(empty_repos) >= 4:
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="MULTIPLE_EMPTY_REPOSITORIES",
                    severity="LOW",
                    description=f"Detected {len(empty_repos)} empty source repositories (0 KB), reducing repository quality signal.",
                    evidence_detail={"empty_repo_count": len(empty_repos)},
                )
            )

        creation_dates = Counter(
            str(r.get("created_at") or "")[:10] for r in source_repos if r.get("created_at")
        )
        burst_dates = {d: c for d, c in creation_dates.items() if c >= 6}
        if burst_dates:
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="REPOSITORY_CREATION_BURST",
                    severity="MEDIUM",
                    description="High number of repositories created on a single day; requires T&P context review.",
                    evidence_detail={"burst_dates": burst_dates},
                )
            )

        if source_repos and test_ratio == 0:
            recommendations.append("Include automated unit tests (e.g., tests/ directory) in top repositories.")
        if source_repos and doc_ratio < 0.5:
            recommendations.append("Improve README documentation with setup steps, architecture, and usage examples.")

        activity = {
            "public_repos_reported": user.get("public_repos"),
            "sampled_repos": total_repos,
            "source_repos": len(source_repos),
            "forked_repos": len(forked_repos),
            "original_ratio": round(original_ratio, 3),
            "languages": dict(langs),
            "description_ratio": round(desc_ratio, 3),
            "recent_active_repos_90d": recent_pushes,
            "recent_public_events": len(push_events),
            "avg_readme_length": round(avg_readme_len, 1),
            "test_coverage_ratio": round(test_ratio, 3),
            "documentation_ratio": round(doc_ratio, 3),
            "security_indicator_ratio": round(sec_ratio, 3),
            "account_created_at": user.get("created_at"),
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
        has_user = bool(context.get("user"))
        has_repos = "repos" in context
        has_events = "events" in context
        has_inspections = bool(context.get("repo_inspections"))

        # 1. Ownership verification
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

        # 2. Repository quality
        if has_repos:
            src_count = activity["source_repos"]
            desc_ratio = activity["description_ratio"]
            stars = sum((r.get("stargazers_count") or 0) for r in context.get("repos", []))
            repo_score = min(100.0, (min(src_count, 8) / 8.0) * 65.0 + desc_ratio * 25.0 + min(stars, 10))
            metrics.append(
                CollectedMetric(
                    metric_name="repository_quality",
                    metric_value=float(src_count),
                    metric_unit="source_repos",
                    normalized_score=round(repo_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_rest_api_repos",
                    evidence_url=url,
                    confidence=0.95,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="repository_quality",
                    metric_value=None,
                    metric_unit="source_repos",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_rest_api_repos",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # 3. Contribution consistency
        if has_events and has_user:
            ev_count = activity["recent_public_events"]
            contrib_score = min(100.0, (ev_count / 15.0) * 75.0 + min(activity["recent_active_repos_90d"], 4) * 6.25)
            metrics.append(
                CollectedMetric(
                    metric_name="contribution_consistency",
                    metric_value=float(ev_count),
                    metric_unit="public_events",
                    normalized_score=round(contrib_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_rest_api_events",
                    evidence_url=url,
                    confidence=0.85,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="contribution_consistency",
                    metric_value=None,
                    metric_unit="public_events",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_rest_api_events",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # 4. Code originality indicators (evidence-based, non-accusatory)
        if has_repos:
            non_empty_src = [
                r for r in context.get("repos", []) if not r.get("fork") and (r.get("size") or 0) > 10
            ]
            orig_ratio = activity["original_ratio"]
            lang_diversity = min(len(activity["languages"]), 4) / 4.0
            orig_score = min(100.0, orig_ratio * 60.0 + (min(len(non_empty_src), 5) / 5.0) * 25.0 + lang_diversity * 15.0)
            metrics.append(
                CollectedMetric(
                    metric_name="code_originality_indicators",
                    metric_value=round(orig_ratio * 100.0, 2),
                    metric_unit="percent_original_repos",
                    normalized_score=round(orig_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_repo_authorship_signals",
                    evidence_url=url,
                    confidence=0.8,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="code_originality_indicators",
                    metric_value=None,
                    metric_unit="percent_original_repos",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_repo_authorship_signals",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # 5. Documentation & testing
        if has_inspections:
            doc_test_score = activity["documentation_ratio"] * 50.0 + activity["test_coverage_ratio"] * 50.0
            metrics.append(
                CollectedMetric(
                    metric_name="documentation_and_testing",
                    metric_value=round(doc_test_score, 2),
                    metric_unit="index_0_100",
                    normalized_score=round(doc_test_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_repo_contents_and_readme",
                    evidence_url=url,
                    confidence=0.9,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="documentation_and_testing",
                    metric_value=None,
                    metric_unit="index_0_100",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_repo_contents_and_readme",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # 6. Activity consistency
        if has_repos:
            act_score = min(100.0, (activity["recent_active_repos_90d"] / 4.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="activity_consistency",
                    metric_value=float(activity["recent_active_repos_90d"]),
                    metric_unit="active_repos_90d",
                    normalized_score=round(act_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_repo_push_timestamps",
                    evidence_url=url,
                    confidence=0.95,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="activity_consistency",
                    metric_value=None,
                    metric_unit="active_repos_90d",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_repo_push_timestamps",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # 7. Security indicators
        if has_inspections:
            sec_score = activity["security_indicator_ratio"] * 100.0
            metrics.append(
                CollectedMetric(
                    metric_name="security_indicators",
                    metric_value=round(sec_score, 2),
                    metric_unit="index_0_100",
                    normalized_score=round(sec_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="github_manifests_ci_security_files",
                    evidence_url=url,
                    confidence=0.85,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="security_indicators",
                    metric_value=None,
                    metric_unit="index_0_100",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="github_manifests_ci_security_files",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        return metrics
