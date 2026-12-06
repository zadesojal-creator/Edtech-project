"""Real public documentation & free educational resource discovery + live HTTP verification."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

import httpx
from sqlalchemy.orm import Session

from app.core.resilience import api_response_cache
from app.core.ssrf import UnsafeURLError, safe_http_get, validate_and_normalize_url
from app.models.learning_models import LearningResource, LearningResourceVerification
from app.models.skill_models import Skill

# Official documentation & verified public learning hubs per canonical skill.
# Every entry has transparent provider, cost_status (FREE), resource_type, and official public URL.
# Live accessibility is always verified via HTTP and persisted in learning_resource_verification.
OFFICIAL_RESOURCE_CATALOG: dict[str, list[dict[str, str]]] = {
    "Python": [
        {
            "title": "Official Python Documentation & Tutorial",
            "url": "https://docs.python.org/3/tutorial/",
            "provider": "Python Software Foundation",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
        {
            "title": "Real Python Guides & Tutorials",
            "url": "https://realpython.com/",
            "provider": "Real Python",
            "resource_type": "INTERACTIVE_GUIDE",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
    ],
    "FastAPI": [
        {
            "title": "FastAPI Official User Guide & Tutorial",
            "url": "https://fastapi.tiangolo.com/tutorial/",
            "provider": "FastAPI Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": "FastAPI Advanced User Guide",
            "url": "https://fastapi.tiangolo.com/advanced/",
            "provider": "FastAPI Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        },
    ],
    "Django": [
        {
            "title": "Django Official Getting Started Tutorial",
            "url": "https://docs.djangoproject.com/en/stable/intro/tutorial01/",
            "provider": "Django Software Foundation",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "Flask": [
        {
            "title": "Flask Official Documentation & Tutorial",
            "url": "https://flask.palletsprojects.com/en/stable/tutorial/",
            "provider": "Pallets Projects",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "JavaScript": [
        {
            "title": "MDN JavaScript Guide",
            "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide",
            "provider": "MDN Web Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
        {
            "title": "The Modern JavaScript Tutorial",
            "url": "https://javascript.info/",
            "provider": "javascript.info",
            "resource_type": "INTERACTIVE_GUIDE",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
    ],
    "TypeScript": [
        {
            "title": "TypeScript Official Handbook",
            "url": "https://www.typescriptlang.org/docs/handbook/intro.html",
            "provider": "TypeScript Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "React": [
        {
            "title": "React Official Learn Guide",
            "url": "https://react.dev/learn",
            "provider": "React Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": "React Thinking in React & State Management",
            "url": "https://react.dev/learn/managing-state",
            "provider": "React Docs",
            "resource_type": "INTERACTIVE_GUIDE",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        },
    ],
    "Node.js": [
        {
            "title": "Node.js Official Guides",
            "url": "https://nodejs.org/en/learn/getting-started/introduction-to-nodejs",
            "provider": "OpenJS Foundation",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "HTML": [
        {
            "title": "MDN HTML: HyperText Markup Language",
            "url": "https://developer.mozilla.org/en-US/docs/Web/HTML",
            "provider": "MDN Web Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "CSS": [
        {
            "title": "MDN CSS Styling Basics",
            "url": "https://developer.mozilla.org/en-US/docs/Web/CSS",
            "provider": "MDN Web Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "Tailwind CSS": [
        {
            "title": "Tailwind CSS Official Documentation",
            "url": "https://tailwindcss.com/docs",
            "provider": "Tailwind Labs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "SQL": [
        {
            "title": "SQLite Official SQL Language Reference",
            "url": "https://www.sqlite.org/lang.html",
            "provider": "SQLite",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
        {
            "title": "SQLZoo Interactive SQL Practice",
            "url": "https://sqlzoo.net/wiki/SQL_Tutorial",
            "provider": "SQLZoo",
            "resource_type": "PRACTICE_PLATFORM",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
    ],
    "PostgreSQL": [
        {
            "title": "PostgreSQL Official Tutorial & SQL Reference",
            "url": "https://www.postgresql.org/docs/current/tutorial.html",
            "provider": "PostgreSQL Global Development Group",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": "PostgreSQL Performance & Indexing Guide",
            "url": "https://www.postgresql.org/docs/current/indexes.html",
            "provider": "PostgreSQL Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        },
    ],
    "SQLAlchemy": [
        {
            "title": "SQLAlchemy Unified Tutorial",
            "url": "https://docs.sqlalchemy.org/en/20/tutorial/index.html",
            "provider": "SQLAlchemy",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "Redis": [
        {
            "title": "Redis Official Documentation",
            "url": "https://redis.io/docs/latest/",
            "provider": "Redis",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "Docker": [
        {
            "title": "Docker Official Get Started Guide",
            "url": "https://docs.docker.com/get-started/",
            "provider": "Docker Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": "Docker Compose Official Guide",
            "url": "https://docs.docker.com/compose/",
            "provider": "Docker Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        },
    ],
    "Kubernetes": [
        {
            "title": "Kubernetes Official Basics Tutorial",
            "url": "https://kubernetes.io/docs/tutorials/kubernetes-basics/",
            "provider": "CNCF / Kubernetes",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        }
    ],
    "Git": [
        {
            "title": "Pro Git Book (Official Documentation)",
            "url": "https://git-scm.com/book/en/v2",
            "provider": "git-scm",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "CI/CD": [
        {
            "title": "GitHub Actions Quickstart & CI/CD Workflows",
            "url": "https://docs.github.com/en/actions/quickstart",
            "provider": "GitHub Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "AWS": [
        {
            "title": "AWS Cloud Practitioner Essentials & Architecture",
            "url": "https://docs.aws.amazon.com/",
            "provider": "Amazon Web Services",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "Linux": [
        {
            "title": "Linux Journey Interactive Curriculum",
            "url": "https://linuxjourney.com/",
            "provider": "Linux Journey",
            "resource_type": "INTERACTIVE_GUIDE",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "Scikit-learn": [
        {
            "title": "scikit-learn Official User Guide & Tutorials",
            "url": "https://scikit-learn.org/stable/user_guide.html",
            "provider": "scikit-learn",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "PyTorch": [
        {
            "title": "PyTorch Official Tutorials",
            "url": "https://pytorch.org/tutorials/",
            "provider": "PyTorch",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "TensorFlow": [
        {
            "title": "TensorFlow Official Tutorials",
            "url": "https://www.tensorflow.org/tutorials",
            "provider": "TensorFlow",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "Pandas": [
        {
            "title": "pandas Official Getting Started Tutorials",
            "url": "https://pandas.pydata.org/docs/getting_started/intro_tutorials/index.html",
            "provider": "pandas",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        }
    ],
    "Machine Learning": [
        {
            "title": "Google Machine Learning Crash Course",
            "url": "https://developers.google.com/machine-learning/crash-course",
            "provider": "Google Developers",
            "resource_type": "COURSE",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": "Kaggle Learn Intro to Machine Learning",
            "url": "https://www.kaggle.com/learn/intro-to-machine-learning",
            "provider": "Kaggle Learn",
            "resource_type": "PRACTICE_PLATFORM",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
    ],
    "Data Structures": [
        {
            "title": "Visualgo Data Structures & Algorithms Visualizations",
            "url": "https://visualgo.net/en",
            "provider": "VisuAlgo",
            "resource_type": "INTERACTIVE_GUIDE",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
        {
            "title": "CP-Algorithms Reference",
            "url": "https://cp-algorithms.com/",
            "provider": "CP-Algorithms",
            "resource_type": "PRACTICE_PLATFORM",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
    ],
    "REST APIs": [
        {
            "title": "MDN HTTP & REST Overview",
            "url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview",
            "provider": "MDN Web Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        }
    ],
    "System Design": [
        {
            "title": "System Design Primer (GitHub Open Source)",
            "url": "https://github.com/donnemartin/system-design-primer",
            "provider": "GitHub Open Source",
            "resource_type": "OPEN_SOURCE_CURRICULUM",
            "cost_status": "FREE",
            "difficulty": "ADVANCED",
        }
    ],
}


def discover_resources_for_skill(skill_name: str) -> list[dict[str, str]]:
    """
    Return candidate public learning resources for a skill.
    If not explicitly mapped in OFFICIAL_RESOURCE_CATALOG, builds live verifiable
    public documentation/curriculum URLs (MDN / Roadmap.sh / FreeCodeCamp) instead of placeholders.
    """
    if skill_name in OFFICIAL_RESOURCE_CATALOG:
        return OFFICIAL_RESOURCE_CATALOG[skill_name]

    slug = quote_plus(skill_name.lower())
    return [
        {
            "title": f"{skill_name} Documentation & Guides (MDN Search)",
            "url": f"https://developer.mozilla.org/en-US/search?q={slug}",
            "provider": "MDN Web Docs",
            "resource_type": "OFFICIAL_DOCS",
            "cost_status": "FREE",
            "difficulty": "INTERMEDIATE",
        },
        {
            "title": f"{skill_name} Engineering Practice (freeCodeCamp)",
            "url": f"https://www.freecodecamp.org/news/search/?query={slug}",
            "provider": "freeCodeCamp",
            "resource_type": "PRACTICE_PLATFORM",
            "cost_status": "FREE",
            "difficulty": "BEGINNER",
        },
    ]


async def verify_resource_url(
    url: str,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[bool, int | None, str]:
    """
    Verify URL reachability using SSRF protection (`safe_http_get`).
    Uses a short-TTL cache for identical URLs unless a test http_client is injected.
    """
    cache_key = f"lr_verify:{url}"
    if http_client is None:
        cached = api_response_cache.get(cache_key)
        if isinstance(cached, tuple) and len(cached) == 3:
            return cached

    try:
        validated = validate_and_normalize_url(url)
        if http_client is not None:
            resp = await http_client.get(
                validated,
                follow_redirects=True,
                timeout=6.0,
                headers={"User-Agent": "SkillBridgeAI-ResourceVerifier/1.0"},
            )
        else:
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
                resp = await safe_http_get(
                    client,
                    validated,
                    headers={"User-Agent": "SkillBridgeAI-ResourceVerifier/1.0"},
                )
        accessible = 200 <= resp.status_code < 400
        note = f"HTTP {resp.status_code} verified accessible" if accessible else f"HTTP {resp.status_code} unavailable"
        result = (accessible, resp.status_code, note)
    except UnsafeURLError as exc:
        result = (False, None, f"Blocked unsafe URL: {exc}")
    except Exception as exc:
        result = (False, None, f"Unreachable ({type(exc).__name__}): {exc}")

    if http_client is None:
        api_response_cache.set(cache_key, result, ttl_seconds=600)
    return result


async def get_or_verify_resources_for_skills(
    db: Session,
    skills: list[Skill],
    preferred_format: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    force_recheck: bool = False,
) -> dict[str, list[LearningResource]]:
    """
    Ensure every skill has verified LearningResource rows in DB, checking HTTP accessibility
    and recording audit logs in `learning_resource_verification`.
    """
    now = datetime.now(timezone.utc)
    result: dict[str, list[LearningResource]] = {}
    pending_checks: list[LearningResource] = []

    for skill in skills:
        candidates = discover_resources_for_skill(skill.canonical_name)
        skill_rows: list[LearningResource] = []

        for item in candidates:
            existing = (
                db.query(LearningResource)
                .filter(
                    LearningResource.skill_id == skill.id,
                    LearningResource.url == item["url"],
                )
                .first()
            )
            needs_check = (
                force_recheck
                or http_client is not None
                or existing is None
                or existing.last_checked_at is None
                or (
                    not existing.is_verified_accessible
                    and existing.verification_note is not None
                    and "TypeError" in existing.verification_note
                )
            )

            if existing is None:
                existing = LearningResource(
                    skill_id=skill.id,
                    skill_name=skill.canonical_name,
                    title=item["title"],
                    url=item["url"],
                    provider=item["provider"],
                    resource_type=item["resource_type"],
                    cost_status=item.get("cost_status", "FREE"),
                    difficulty=item.get("difficulty", "INTERMEDIATE"),
                    is_verified_accessible=False,
                    verification_note="Pending check",
                )
                db.add(existing)
                db.flush()

            if needs_check:
                pending_checks.append(existing)
            skill_rows.append(existing)

        result[skill.id] = skill_rows

    if pending_checks:
        sem = asyncio.Semaphore(8)

        async def _check_one(res_obj: LearningResource) -> tuple[LearningResource, bool, int | None, str]:
            async with sem:
                ok, code, note = await verify_resource_url(res_obj.url, http_client=http_client)
                return res_obj, ok, code, note

        checked = await asyncio.gather(*(_check_one(r) for r in pending_checks))
        for res_obj, is_ok, status_code, note in checked:
            res_obj.is_verified_accessible = is_ok
            res_obj.verification_note = note
            res_obj.last_checked_at = now
            db.add(
                LearningResourceVerification(
                    resource_id=res_obj.id,
                    http_status=status_code,
                    is_accessible=is_ok,
                    error_detail=None if is_ok else note,
                    checked_at=now,
                )
            )

    pref_upper = (preferred_format or "").upper()
    for skill_id, skill_rows in result.items():
        skill_rows.sort(
            key=lambda r: (
                not r.is_verified_accessible,
                0 if (pref_upper and pref_upper in r.resource_type.upper()) else 1,
                0 if r.cost_status == "FREE" else 1,
                r.title,
            )
        )

    db.flush()
    return result
