from datetime import datetime, timedelta, timezone
from typing import Any
import httpx
import numpy as np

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


class CodeforcesAdapter(BasePlatformAdapter):
    platform_name = "codeforces"
    display_name = "Codeforces"
    supports_official_api = True
    supports_ownership_challenge = True

    async def _cf_get(
        self,
        client: httpx.AsyncClient,
        method_name: str,
        params: dict[str, Any],
        cache_key: str,
        bypass_cache: bool = False,
    ) -> tuple[bool, Any | None, str | None]:
        if not bypass_cache:
            cached = api_response_cache.get(cache_key)
            if cached is not None:
                return True, cached, None

        settings = get_settings()
        url = f"https://codeforces.com/api/{method_name}"
        try:
            resp = await request_with_retry(
                lambda: safe_http_get(
                    client,
                    url,
                    headers={"User-Agent": "SkillBridge-AI-Verifier/1.0"},
                    params=params,
                    max_bytes=settings.MAX_RESPONSE_BYTES,
                    resolve_dns=False,
                )
            )
        except RateLimitError as exc:
            return False, None, str(exc)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return False, None, f"Codeforces API request failed: {exc}"
        except Exception as exc:
            return False, None, f"Unexpected Codeforces error: {exc}"

        try:
            payload = resp.json()
        except Exception:
            return False, None, f"Codeforces returned non-JSON response (HTTP {resp.status_code})."

        if payload.get("status") == "OK":
            result = payload.get("result")
            api_response_cache.set(cache_key, result, settings.EVIDENCE_CACHE_TTL_SECONDS)
            return True, result, None

        comment = str(payload.get("comment") or f"HTTP {resp.status_code}")
        return False, None, comment

    async def validate_profile(
        self,
        detection: PlatformDetectionResult,
        client: httpx.AsyncClient,
    ) -> tuple[bool | None, str | None]:
        handle = detection.username
        if not handle:
            return False, "Missing Codeforces handle."
        ok, data, err = await self._cf_get(
            client,
            "user.info",
            {"handles": handle},
            f"cf:info:{handle.lower()}",
        )
        if ok and isinstance(data, list) and len(data) > 0:
            return True, None
        if err and ("not found" in err.lower() or "handles:" in err.lower()):
            return False, f"Codeforces handle '{handle}' not found."
        return None, err or "Unable to verify Codeforces handle."

    async def collect_evidence(
        self,
        detection: PlatformDetectionResult,
        account_record: Any,
        client: httpx.AsyncClient,
    ) -> tuple[list[EvidenceItem], dict[str, Any], str | None]:
        handle = detection.username or ""
        evidence_items: list[EvidenceItem] = []
        context: dict[str, Any] = {"handle": handle}
        errors: list[str] = []

        needs_live_challenge_check = bool(
            getattr(account_record, "ownership_challenge_token", None)
            and getattr(account_record, "ownership_status", "") not in ("VERIFIED", "MANUAL_VERIFIED")
        )

        # 1. user.info
        ok_info, info_res, err_info = await self._cf_get(
            client,
            "user.info",
            {"handles": handle},
            f"cf:info:{handle.lower()}",
            bypass_cache=needs_live_challenge_check,
        )
        if ok_info and isinstance(info_res, list) and info_res:
            user = info_res[0]
            context["user"] = user
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_user_info",
                    source_url=f"https://codeforces.com/profile/{handle}",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={
                        "handle": user.get("handle"),
                        "rating": user.get("rating"),
                        "maxRating": user.get("maxRating"),
                        "rank": user.get("rank"),
                        "maxRank": user.get("maxRank"),
                        "contribution": user.get("contribution"),
                        "firstName": user.get("firstName"),
                        "lastName": user.get("lastName"),
                        "organization": user.get("organization"),
                    },
                )
            )
        else:
            errors.append(err_info or "Failed to load user.info")
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_user_info",
                    source_url=f"https://codeforces.com/profile/{handle}",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=err_info,
                )
            )

        # 2. user.rating
        ok_rat, rat_res, err_rat = await self._cf_get(
            client, "user.rating", {"handle": handle}, f"cf:rating:{handle.lower()}"
        )
        if ok_rat and isinstance(rat_res, list):
            context["ratings"] = rat_res
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_rating_history",
                    source_url=f"https://codeforces.com/contests/with/{handle}",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={
                        "contest_count": len(rat_res),
                        "recent_contests": rat_res[-10:],
                    },
                )
            )
        else:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_rating_history",
                    source_url=f"https://codeforces.com/contests/with/{handle}",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=err_rat,
                )
            )

        # 3. user.status (last 100 submissions)
        ok_sub, sub_res, err_sub = await self._cf_get(
            client,
            "user.status",
            {"handle": handle, "from": 1, "count": 100},
            f"cf:status:{handle.lower()}",
        )
        if ok_sub and isinstance(sub_res, list):
            context["submissions"] = sub_res
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_submission_history",
                    source_url=f"https://codeforces.com/submissions/{handle}",
                    reliability="HIGH",
                    collected_successfully=True,
                    raw_payload={"sampled_submissions": len(sub_res)},
                )
            )
        else:
            evidence_items.append(
                EvidenceItem(
                    platform=self.platform_name,
                    evidence_type="codeforces_submission_history",
                    source_url=f"https://codeforces.com/submissions/{handle}",
                    reliability="LOW",
                    collected_successfully=False,
                    error_detail=err_sub,
                )
            )

        return evidence_items, context, ("; ".join(errors) if errors and not context.get("user") else None)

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
                explanation="Codeforces handle ownership manually verified by T&P administrator.",
            )

        token = getattr(account_record, "ownership_challenge_token", None)
        user = (context or {}).get("user") or {}
        if token:
            searchable = " ".join(
                str(user.get(field) or "")
                for field in ("firstName", "lastName", "organization", "city")
            )
            if token in searchable:
                return OwnershipCheckResult(
                    ownership_status="VERIFIED",
                    method="PUBLIC_PROFILE_TOKEN",
                    verified=True,
                    evidence_ref=f"https://codeforces.com/profile/{detection.username}",
                    explanation="Challenge token verified in Codeforces public profile metadata.",
                )
            return OwnershipCheckResult(
                ownership_status="CHALLENGE_PENDING",
                method="PUBLIC_PROFILE_TOKEN",
                verified=False,
                explanation=f"Place challenge token '{token}' in your Codeforces First Name or Organization field to confirm ownership.",
            )

        return OwnershipCheckResult(
            ownership_status="UNVERIFIED",
            method="CHALLENGE_NOT_INITIATED",
            verified=False,
            explanation="Generate a challenge token and temporarily add it to your Codeforces profile settings.",
        )

    def analyze_activity(
        self,
        context: dict[str, Any],
        account_record: Any,
    ) -> tuple[dict[str, Any], list[AnomalyFinding], list[str]]:
        user = context.get("user") or {}
        ratings = context.get("ratings") or []
        submissions = context.get("submissions") or []

        contest_count = len(ratings)
        current_rating = user.get("rating")
        max_rating = user.get("maxRating")

        accepted = [s for s in submissions if s.get("verdict") == "OK"]
        unique_solved = set()
        problem_ratings = []
        active_days = set()
        submission_times = []

        now = datetime.now(timezone.utc)
        cutoff_90 = now - timedelta(days=90)
        recent_subs = 0

        for sub in submissions:
            ts = sub.get("creationTimeSeconds")
            if ts:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                active_days.add(dt.date().isoformat())
                submission_times.append(ts)
                if dt >= cutoff_90:
                    recent_subs += 1
            prob = sub.get("problem") or {}
            if sub.get("verdict") == "OK":
                key = f"{prob.get('contestId')}-{prob.get('index')}"
                unique_solved.add(key)
                if isinstance(prob.get("rating"), (int, float)):
                    problem_ratings.append(float(prob["rating"]))

        avg_prob_rating = float(np.mean(problem_ratings)) if problem_ratings else None
        hard_solved = sum(1 for r in problem_ratings if r >= 1400)

        rating_gain = None
        if len(ratings) >= 2:
            rating_gain = ratings[-1].get("newRating", 0) - ratings[0].get("oldRating", 0)

        anomalies: list[AnomalyFinding] = []
        recommendations: list[str] = []

        if contest_count == 0 and submissions:
            recommendations.append("Participate in rated Codeforces contests to establish verified contest progression.")
        if recent_subs == 0 and "submissions" in context:
            recommendations.append("No submissions observed in the last 90 days; solve recent practice or contest problems.")

        # Check unusual rating jump across very few contests
        if len(ratings) >= 1 and len(ratings) <= 2 and (current_rating or 0) >= 1900:
            anomalies.append(
                AnomalyFinding(
                    anomaly_code="HIGH_RATING_LOW_CONTEST_COUNT",
                    severity="MEDIUM",
                    description="High rating achieved across very few rated contests; flagged for T&P context review.",
                    evidence_detail={"contest_count": contest_count, "current_rating": current_rating},
                )
            )

        # Check burst of identical-window accepted submissions
        if len(submission_times) >= 10:
            diffs = np.diff(sorted(submission_times))
            rapid_pairs = int(np.sum(diffs < 15))
            if rapid_pairs >= 8:
                anomalies.append(
                    AnomalyFinding(
                        anomaly_code="RAPID_SUBMISSION_BURST",
                        severity="LOW",
                        description=f"Detected {rapid_pairs} submission intervals under 15 seconds; may reflect batch testing or requires review.",
                        evidence_detail={"rapid_intervals": rapid_pairs},
                    )
                )

        activity = {
            "current_rating": current_rating,
            "max_rating": max_rating,
            "rank": user.get("rank"),
            "contest_count": contest_count,
            "rating_gain": rating_gain,
            "sampled_submissions": len(submissions),
            "accepted_submissions": len(accepted),
            "unique_solved_sampled": len(unique_solved),
            "avg_problem_rating": round(avg_prob_rating, 1) if avg_prob_rating is not None else None,
            "hard_problems_1400_plus": hard_solved,
            "active_days_sampled": len(active_days),
            "recent_submissions_90d": recent_subs,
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
        has_ratings = "ratings" in context
        has_subs = "submissions" in context

        own_score = 100.0 if ownership.verified else 0.0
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

        # Contest participation
        if has_ratings:
            cnt = activity["contest_count"]
            c_score = min(100.0, (cnt / 12.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="contest_participation",
                    metric_value=float(cnt),
                    metric_unit="contests",
                    normalized_score=round(c_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_rating",
                    evidence_url=url,
                    confidence=1.0,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="contest_participation",
                    metric_value=None,
                    metric_unit="contests",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_rating",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # Rating progression
        cur = activity.get("current_rating")
        if cur is not None:
            r_score = min(100.0, max(10.0, ((float(cur) - 800.0) / 1200.0) * 100.0))
            metrics.append(
                CollectedMetric(
                    metric_name="rating_progression",
                    metric_value=float(cur),
                    metric_unit="rating",
                    normalized_score=round(r_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_info",
                    evidence_url=url,
                    confidence=1.0,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="rating_progression",
                    metric_value=None,
                    metric_unit="rating",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_info",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # Submission consistency
        if has_subs:
            days = activity["active_days_sampled"]
            s_score = min(100.0, (days / 20.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="submission_consistency",
                    metric_value=float(days),
                    metric_unit="active_days",
                    normalized_score=round(s_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.95,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="submission_consistency",
                    metric_value=None,
                    metric_unit="active_days",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # Difficulty distribution
        avg_diff = activity.get("avg_problem_rating")
        if has_subs and avg_diff is not None:
            d_score = min(100.0, max(15.0, ((avg_diff - 800.0) / 900.0) * 100.0))
            metrics.append(
                CollectedMetric(
                    metric_name="difficulty_distribution",
                    metric_value=float(avg_diff),
                    metric_unit="avg_problem_rating",
                    normalized_score=round(d_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.9,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="difficulty_distribution",
                    metric_value=None,
                    metric_unit="avg_problem_rating",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        # Recent activity
        if has_subs:
            rec = activity["recent_submissions_90d"]
            rec_score = min(100.0, (rec / 25.0) * 100.0)
            metrics.append(
                CollectedMetric(
                    metric_name="recent_activity",
                    metric_value=float(rec),
                    metric_unit="submissions_90d",
                    normalized_score=round(rec_score, 2),
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.95,
                    collected_successfully=True,
                )
            )
        else:
            metrics.append(
                CollectedMetric(
                    metric_name="recent_activity",
                    metric_value=None,
                    metric_unit="submissions_90d",
                    normalized_score=None,
                    source_platform=self.platform_name,
                    evidence_source="codeforces_api_user_status",
                    evidence_url=url,
                    confidence=0.0,
                    collected_successfully=False,
                )
            )

        return metrics
