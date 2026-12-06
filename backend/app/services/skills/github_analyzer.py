import base64
from datetime import datetime, timezone
import json
import re
from typing import Any
import httpx
from sqlalchemy.orm import Session

from app.models.entities import StudentPlatformAccount, User
from app.models.skill_models import GitHubProjectAnalysis, GitHubRepositorySnapshot
from app.services.adapters.github_adapter import GitHubAdapter
from app.services.skills.dictionaries import extract_skills_from_text, normalize_skill_name


MANIFEST_FILES = {
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "go.mod",
    "pom.xml",
    "dockerfile",
}


def _parse_manifest_technologies(filename: str, content_text: str) -> list[str]:
    lower_name = filename.lower()
    detected: set[str] = set()

    if lower_name == "package.json":
        try:
            pkg = json.loads(content_text)
            deps = {}
            deps.update(pkg.get("dependencies") or {})
            deps.update(pkg.get("devDependencies") or {})
            for dep_name in deps.keys():
                norm, _ = normalize_skill_name(dep_name)
                if norm:
                    # Check against known extractable tech aliases
                    for sk, _ in extract_skills_from_text(dep_name):
                        detected.add(sk)
        except Exception:
            pass
    else:
        for line in content_text.splitlines()[:120]:
            cleaned = re.split(r"[=<>!~;\[]", line.strip(), maxsplit=1)[0].strip()
            if not cleaned or cleaned.startswith("#"):
                continue
            for sk, _ in extract_skills_from_text(cleaned):
                detected.add(sk)

    for sk, _ in extract_skills_from_text(content_text[:8000]):
        detected.add(sk)

    return sorted(detected)


def classify_project(
    languages: dict[str, int],
    technologies: list[str],
    topics: list[str],
    description: str,
    repo_name: str,
) -> tuple[str, float, list[str]]:
    """
    Explainable rule-based project classification linked directly to evidence.
    """
    tech_set = {t.lower() for t in technologies}
    topic_set = {t.lower() for t in topics}
    lang_set = {l.lower() for l in languages.keys()}
    text_blob = f"{repo_name} {description} {' '.join(topics)}".lower()

    evidence: list[str] = []

    if tech_set & {"llm integration", "natural language processing", "computer vision", "artificial intelligence"} or any(
        k in text_blob for k in ("llm", "agent", "nlp", "rag", "vision", "chatbot")
    ):
        evidence.append(f"AI signals detected in technologies/topics: {sorted(tech_set & {'llm integration', 'natural language processing', 'computer vision', 'artificial intelligence'}) or ['keywords']}")
        return "Artificial Intelligence", 0.88, evidence

    if tech_set & {"scikit-learn", "tensorflow", "pytorch", "machine learning", "deep learning"} or "machine-learning" in topic_set:
        evidence.append(f"ML frameworks detected: {sorted(tech_set & {'scikit-learn', 'tensorflow', 'pytorch', 'machine learning', 'deep learning'})}")
        return "Machine Learning", 0.88, evidence

    if tech_set & {"pandas", "numpy", "matplotlib", "data science"} or "data-science" in topic_set:
        evidence.append("Data analysis libraries (Pandas/NumPy/Matplotlib) detected.")
        return "Data Science", 0.84, evidence

    if tech_set & {"flutter", "react native", "android development", "kotlin", "swift"} or lang_set & {"kotlin", "swift", "dart"}:
        evidence.append(f"Mobile stack detected: {sorted(tech_set | lang_set)}")
        return "Mobile Development", 0.86, evidence

    if any(k in text_blob for k in ("competitive-programming", "leetcode", "codeforces", "dsa", "algorithms")) or (
        "c++" in lang_set and not (tech_set & {"react", "fastapi", "flask", "django", "express"})
    ):
        evidence.append("C++/algorithmic problem-solving indicators detected.")
        return "Competitive Programming", 0.80, evidence

    has_frontend = bool(tech_set & {"react", "next.js", "vue.js", "angular", "tailwind css", "html", "css"} or lang_set & {"typescript", "javascript"})
    has_backend = bool(tech_set & {"fastapi", "flask", "django", "node.js", "express", "spring boot", "rest api development"})
    has_db = bool(tech_set & {"postgresql", "mysql", "mongodb", "sqlite", "sqlalchemy", "redis", "sql"})

    if has_frontend and has_backend:
        evidence.append("Combined frontend UI framework and backend API stack detected.")
        return "Web Development", 0.88, evidence

    if has_backend:
        evidence.append(f"Backend framework/API stack detected: {sorted(tech_set & {'fastapi', 'flask', 'django', 'node.js', 'express', 'spring boot'})}")
        return "Backend Development", 0.85, evidence

    if has_frontend:
        evidence.append("Frontend web technologies detected.")
        return "Web Development", 0.82, evidence

    if has_db:
        evidence.append("Database technologies detected.")
        return "Database Applications", 0.80, evidence

    if lang_set & {"c", "c++", "rust", "go"}:
        evidence.append(f"Systems languages detected: {sorted(lang_set & {'c', 'c++', 'rust', 'go'})}")
        return "Systems Programming", 0.78, evidence

    return "Software Engineering", 0.65, ["General repository metadata analyzed."]


async def analyze_github_profile_for_skills(
    db: Session,
    student: User,
    github_username: str,
    http_client: httpx.AsyncClient,
    platform_account: StudentPlatformAccount | None = None,
) -> dict[str, Any]:
    """
    Reuse the existing GitHubAdapter REST connector to analyze permitted public
    repositories, language bytes, manifests, topics, and classify projects.
    """
    adapter = GitHubAdapter()
    r_code, repos_data, r_err = await adapter._fetch_json(
        http_client,
        f"https://api.github.com/users/{github_username}/repos",
        f"gh:skill_repos:{github_username.lower()}",
        params={"per_page": 20, "sort": "updated"},
    )
    if r_code != 200 or not isinstance(repos_data, list):
        raise RuntimeError(r_err or f"GitHub API unavailable (HTTP {r_code}).")

    # Prioritize non-fork repositories, bounded to 6 detailed inspections for free-tier safety
    non_forks = [r for r in repos_data if not r.get("fork")]
    inspect_list = (non_forks[:6] if non_forks else repos_data[:4])

    snapshots_out: list[dict[str, Any]] = []
    aggregate_languages: dict[str, int] = {}
    aggregate_techs: set[str] = set()

    for repo in inspect_list:
        repo_name = str(repo.get("name") or "")
        if not repo_name:
            continue

        # 1. Language bytes endpoint
        l_code, lang_data, _ = await adapter._fetch_json(
            http_client,
            f"https://api.github.com/repos/{github_username}/{repo_name}/languages",
            f"gh:langs:{github_username.lower()}:{repo_name.lower()}",
        )
        languages_bytes: dict[str, int] = lang_data if (l_code == 200 and isinstance(lang_data, dict)) else {}
        if not languages_bytes and repo.get("language"):
            languages_bytes = {str(repo["language"]): 1000}

        for lang_name, byte_cnt in languages_bytes.items():
            aggregate_languages[lang_name] = aggregate_languages.get(lang_name, 0) + int(byte_cnt or 0)
            norm_lang, _ = normalize_skill_name(lang_name)
            if norm_lang:
                aggregate_techs.add(norm_lang)

        # 2. Root contents + manifest inspection (bounded)
        c_code, contents_data, _ = await adapter._fetch_json(
            http_client,
            f"https://api.github.com/repos/{github_username}/{repo_name}/contents",
            f"gh:contents:{github_username.lower()}:{repo_name.lower()}",
        )
        has_readme = False
        has_tests = False
        manifest_techs: set[str] = set()

        if c_code == 200 and isinstance(contents_data, list):
            names_map = {str(item.get("name", "")).lower(): str(item.get("name", "")) for item in contents_data}
            has_readme = any(n.startswith("readme") for n in names_map)
            has_tests = any(
                n in names_map for n in ("tests", "test", "__tests__", "spec", "pytest.ini", "vitest.config.ts", "jest.config.js")
            )
            if ".github" in names_map:
                manifest_techs.add("CI/CD")
            if "dockerfile" in names_map:
                manifest_techs.add("Docker")

            # Fetch up to 2 dependency manifests for tech detection
            fetched_manifests = 0
            for mf in ("package.json", "requirements.txt", "pyproject.toml"):
                if mf in names_map and fetched_manifests < 2:
                    fetched_manifests += 1
                    m_code, m_data, _ = await adapter._fetch_json(
                        http_client,
                        f"https://api.github.com/repos/{github_username}/{repo_name}/contents/{names_map[mf]}",
                        f"gh:file:{github_username.lower()}:{repo_name.lower()}:{mf}",
                    )
                    if m_code == 200 and isinstance(m_data, dict) and m_data.get("content"):
                        try:
                            decoded = base64.b64decode(m_data["content"]).decode("utf-8", errors="ignore")[:32768]
                            for tech in _parse_manifest_technologies(mf, decoded):
                                manifest_techs.add(tech)
                        except Exception:
                            pass

        # 3. README & description + topics extraction
        rm_code, rm_data, _ = await adapter._fetch_json(
            http_client,
            f"https://api.github.com/repos/{github_username}/{repo_name}/readme",
            f"gh:readme:{github_username.lower()}:{repo_name.lower()}",
        )
        readme_text = ""
        if rm_code == 200 and isinstance(rm_data, dict) and rm_data.get("content"):
            has_readme = True
            try:
                readme_text = base64.b64decode(rm_data["content"]).decode("utf-8", errors="ignore")[:6000]
            except Exception:
                readme_text = ""

        description = str(repo.get("description") or "")
        topics = [str(t) for t in (repo.get("topics") or [])]
        for sk, _ in extract_skills_from_text(f"{description} {' '.join(topics)} {readme_text}"):
            manifest_techs.add(sk)

        all_repo_techs = sorted(manifest_techs | {normalize_skill_name(l)[0] for l in languages_bytes})
        aggregate_techs.update(all_repo_techs)

        category, cat_conf, cat_evidence = classify_project(
            languages_bytes, all_repo_techs, topics, description, repo_name
        )

        # Upsert GitHubRepositorySnapshot
        snap = (
            db.query(GitHubRepositorySnapshot)
            .filter(
                GitHubRepositorySnapshot.student_id == student.id,
                GitHubRepositorySnapshot.github_username == github_username,
                GitHubRepositorySnapshot.repo_name == repo_name,
            )
            .first()
        )
        now = datetime.now(timezone.utc)
        if not snap:
            snap = GitHubRepositorySnapshot(
                institution_id=student.institution_id,
                student_id=student.id,
                platform_account_id=platform_account.id if platform_account else None,
                github_username=github_username,
                repo_name=repo_name,
                repo_url=str(repo.get("html_url") or f"https://github.com/{github_username}/{repo_name}"),
            )
            db.add(snap)

        snap.platform_account_id = platform_account.id if platform_account else snap.platform_account_id
        snap.description = description or None
        snap.topics = topics
        snap.languages_bytes = languages_bytes
        snap.primary_language = repo.get("language")
        snap.is_fork = bool(repo.get("fork"))
        snap.is_private = bool(repo.get("private"))
        snap.stars_count = int(repo.get("stargazers_count") or 0)
        snap.forks_count = int(repo.get("forks_count") or 0)
        snap.has_readme = has_readme
        snap.has_license = bool(repo.get("license"))
        snap.has_tests = has_tests
        snap.manifest_technologies = sorted(manifest_techs)
        snap.repo_created_at = repo.get("created_at")
        snap.repo_pushed_at = repo.get("pushed_at")
        snap.captured_at = now
        db.flush()

        analysis = (
            db.query(GitHubProjectAnalysis)
            .filter(GitHubProjectAnalysis.snapshot_id == snap.id)
            .first()
        )
        contrib_signals = {
            "is_fork": snap.is_fork,
            "has_readme": has_readme,
            "has_tests": has_tests,
            "has_license": snap.has_license,
            "pushed_at": snap.repo_pushed_at,
        }
        if not analysis:
            analysis = GitHubProjectAnalysis(
                snapshot_id=snap.id,
                student_id=student.id,
                project_category=category,
                classification_confidence=cat_conf,
                classification_evidence=cat_evidence,
                detected_technologies=all_repo_techs,
                contribution_signals=contrib_signals,
                analyzed_at=now,
            )
            db.add(analysis)
        else:
            analysis.project_category = category
            analysis.classification_confidence = cat_conf
            analysis.classification_evidence = cat_evidence
            analysis.detected_technologies = all_repo_techs
            analysis.contribution_signals = contrib_signals
            analysis.analyzed_at = now

        snapshots_out.append(
            {
                "repo_name": repo_name,
                "repo_url": snap.repo_url,
                "primary_language": snap.primary_language,
                "languages_bytes": languages_bytes,
                "project_category": category,
                "classification_confidence": cat_conf,
                "classification_evidence": cat_evidence,
                "detected_technologies": all_repo_techs,
                "has_readme": has_readme,
                "has_tests": has_tests,
                "is_fork": snap.is_fork,
            }
        )

    db.commit()
    return {
        "github_username": github_username,
        "repositories_analyzed": len(snapshots_out),
        "aggregate_languages_bytes": aggregate_languages,
        "detected_technologies": sorted(aggregate_techs),
        "repositories": snapshots_out,
    }
