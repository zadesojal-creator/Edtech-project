from dataclasses import dataclass
from urllib.parse import urlparse
from app.core.ssrf import validate_and_normalize_url, UnsafeURLError


@dataclass(frozen=True)
class PlatformDetectionResult:
    submitted_url: str
    normalized_url: str
    domain: str
    platform: str
    username: str | None
    supported: bool
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "submitted_url": self.submitted_url,
            "normalized_url": self.normalized_url,
            "domain": self.domain,
            "platform": self.platform,
            "username": self.username,
            "supported": self.supported,
            "reason": self.reason,
        }


_GITHUB_RESERVED = {
    "about", "account", "apps", "blog", "business", "collections", "contact",
    "customer-stories", "enterprise", "events", "explore", "features", "gist",
    "issues", "login", "marketplace", "new", "notifications", "orgs", "pricing",
    "pulls", "search", "security", "settings", "signup", "sponsors", "topics",
    "trending", "users",
}

_LEETCODE_RESERVED = {
    "accounts", "contest", "discuss", "explore", "interview", "jobs",
    "problem-list", "problems", "problemset", "store", "studyplan", "submissions",
}

_KAGGLE_RESERVED = {
    "code", "competitions", "datasets", "discussion", "docs", "learn",
    "models", "rankings", "search", "work",
}

_HACKERRANK_RESERVED = {
    "about-us", "auth", "challenges", "companies", "contests", "dashboard",
    "domains", "interview", "jobs", "leaderboard", "products", "skills-verification",
}


def _clean_segments(path: str) -> list[str]:
    return [seg.strip() for seg in path.split("/") if seg.strip()]


def _host_matches(host: str, base_domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in base_domains)


def detect_platform(raw_url: str, resolve_dns: bool = False) -> PlatformDetectionResult:
    """
    Validate, normalize, extract domain safely, identify platform by exact/subdomain
    hostname match (never naive substring matching), and extract username/handle.
    """
    normalized = validate_and_normalize_url(raw_url, resolve_dns=resolve_dns)
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    segments = _clean_segments(parsed.path)

    # Personal portfolio on *.github.io -> generic website
    if host.endswith(".github.io"):
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=normalized,
            domain=host,
            platform="generic",
            username=None,
            supported=False,
            reason="Personal GitHub Pages site routed to Generic Website verifier.",
        )

    # 1. GitHub
    if host in ("github.com", "www.github.com"):
        if not segments:
            raise UnsafeURLError("GitHub URL must point to a specific user profile (e.g., https://github.com/username).")
        candidate = segments[0]
        if candidate.lower() in _GITHUB_RESERVED:
            raise UnsafeURLError(f"GitHub path '/{candidate}' is not a user profile URL.")
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://github.com/{candidate}",
            domain="github.com",
            platform="github",
            username=candidate,
            supported=True,
        )

    # 2. Codeforces
    if _host_matches(host, ("codeforces.com", "codeforces.ml")):
        username = None
        if len(segments) >= 2 and segments[0].lower() in ("profile", "submissions"):
            username = segments[1]
        elif len(segments) == 1 and segments[0].lower() not in ("contests", "problemset", "gyms", "ratings", "api"):
            username = segments[0]
        if not username:
            raise UnsafeURLError("Codeforces URL must include a handle (e.g., https://codeforces.com/profile/handle).")
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://codeforces.com/profile/{username}",
            domain="codeforces.com",
            platform="codeforces",
            username=username,
            supported=True,
        )

    # 3. LeetCode
    if _host_matches(host, ("leetcode.com", "leetcode.cn")):
        username = None
        if len(segments) >= 2 and segments[0].lower() in ("u", "profile"):
            username = segments[1]
        elif len(segments) >= 1 and segments[0].lower() not in _LEETCODE_RESERVED:
            username = segments[0]
        if not username:
            raise UnsafeURLError("LeetCode URL must include a username (e.g., https://leetcode.com/u/username).")
        base_domain = "leetcode.cn" if host.endswith("leetcode.cn") else "leetcode.com"
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://{base_domain}/u/{username}",
            domain=base_domain,
            platform="leetcode",
            username=username,
            supported=True,
        )

    # 4. Kaggle
    if host in ("kaggle.com", "www.kaggle.com"):
        if not segments or segments[0].lower() in _KAGGLE_RESERVED:
            raise UnsafeURLError("Kaggle URL must point to a user profile (e.g., https://www.kaggle.com/username).")
        username = segments[0]
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://www.kaggle.com/{username}",
            domain="kaggle.com",
            platform="kaggle",
            username=username,
            supported=True,
        )

    # 5. CodeChef
    if host in ("codechef.com", "www.codechef.com"):
        username = None
        if len(segments) >= 2 and segments[0].lower() == "users":
            username = segments[1]
        if not username:
            raise UnsafeURLError("CodeChef URL must point to a user profile (e.g., https://www.codechef.com/users/handle).")
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://www.codechef.com/users/{username}",
            domain="codechef.com",
            platform="codechef",
            username=username,
            supported=True,
        )

    # 6. HackerRank
    if host in ("hackerrank.com", "www.hackerrank.com"):
        username = None
        if len(segments) >= 2 and segments[0].lower() == "profile":
            username = segments[1]
        elif len(segments) == 1 and segments[0].lower() not in _HACKERRANK_RESERVED:
            username = segments[0]
        if not username:
            raise UnsafeURLError("HackerRank URL must point to a user profile (e.g., https://www.hackerrank.com/profile/username).")
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://www.hackerrank.com/profile/{username}",
            domain="hackerrank.com",
            platform="hackerrank",
            username=username,
            supported=True,
        )

    # 7. LinkedIn
    if _host_matches(host, ("linkedin.com",)):
        username = None
        if len(segments) >= 2 and segments[0].lower() in ("in", "pub"):
            username = segments[1]
        if not username:
            raise UnsafeURLError("LinkedIn URL must point to a member profile (e.g., https://www.linkedin.com/in/username).")
        return PlatformDetectionResult(
            submitted_url=raw_url,
            normalized_url=f"https://www.linkedin.com/in/{username}",
            domain="linkedin.com",
            platform="linkedin",
            username=username,
            supported=True,
        )

    # 8. Generic / Unsupported Website
    return PlatformDetectionResult(
        submitted_url=raw_url,
        normalized_url=normalized,
        domain=host,
        platform="generic",
        username=None,
        supported=False,
        reason=f"Platform '{host}' is not a dedicated integrated platform; routed to Generic Website verifier.",
    )
