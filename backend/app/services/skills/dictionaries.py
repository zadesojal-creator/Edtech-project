import re
from dataclasses import dataclass
from sqlalchemy.orm import Session

from app.models.skill_models import Skill, SkillCategory


SKILL_CATEGORIES: list[dict] = [
    {"slug": "programming-languages", "name": "Programming Languages", "order": 1, "description": "Core programming and scripting languages."},
    {"slug": "dsa", "name": "Data Structures and Algorithms", "order": 2, "description": "Algorithmic problem solving and competitive programming."},
    {"slug": "cs-fundamentals", "name": "Computer Science Fundamentals", "order": 3, "description": "OS, DBMS, Computer Networks, OOP, System Design."},
    {"slug": "web-development", "name": "Web Development", "order": 4, "description": "HTML, CSS, Web APIs, Full-Stack web architecture."},
    {"slug": "backend-development", "name": "Backend Development", "order": 5, "description": "Server frameworks, APIs, authentication, microservices."},
    {"slug": "frontend-development", "name": "Frontend Development", "order": 6, "description": "UI frameworks, state management, responsive design."},
    {"slug": "database-management", "name": "Database Management", "order": 7, "description": "SQL, relational databases, NoSQL, ORM modeling."},
    {"slug": "machine-learning", "name": "Machine Learning", "order": 8, "description": "Supervised/unsupervised ML, Scikit-learn, TensorFlow, PyTorch."},
    {"slug": "artificial-intelligence", "name": "Artificial Intelligence", "order": 9, "description": "LLM apps, NLP, Computer Vision, Agentic systems."},
    {"slug": "data-science", "name": "Data Science", "order": 10, "description": "Pandas, NumPy, data visualization, statistical analysis."},
    {"slug": "cloud-devops", "name": "Cloud and DevOps", "order": 11, "description": "Docker, Kubernetes, AWS, GCP, CI/CD pipelines."},
    {"slug": "cybersecurity", "name": "Cybersecurity", "order": 12, "description": "Application security, OWASP, cryptography, network security."},
    {"slug": "mobile-development", "name": "Mobile Development", "order": 13, "description": "Android, iOS, React Native, Flutter."},
    {"slug": "software-tools", "name": "Software Engineering Tools", "order": 14, "description": "Git, testing frameworks, Linux, build tools."},
    {"slug": "other-technical", "name": "Other Technical Skills", "order": 15, "description": "Additional technical domains and specialized tooling."},
    {"slug": "soft-skills", "name": "Soft Skills", "order": 16, "description": "Communication, leadership, teamwork, problem ownership."},
]


@dataclass(frozen=True)
class CanonicalSkillDef:
    name: str
    category_slug: str
    aliases: tuple[str, ...]


CANONICAL_SKILLS: list[CanonicalSkillDef] = [
    # Programming Languages
    CanonicalSkillDef("Python", "programming-languages", ("python", "python3", "py")),
    CanonicalSkillDef("C++", "programming-languages", ("c++", "cpp", "cplusplus", "c plus plus")),
    CanonicalSkillDef("C", "programming-languages", ("c language", "ansi c")),
    CanonicalSkillDef("Java", "programming-languages", ("java", "java 8", "java 17", "jdk")),
    CanonicalSkillDef("JavaScript", "programming-languages", ("javascript", "js", "ecmascript", "es6")),
    CanonicalSkillDef("TypeScript", "programming-languages", ("typescript", "ts")),
    CanonicalSkillDef("Go", "programming-languages", ("golang", "go language")),
    CanonicalSkillDef("Rust", "programming-languages", ("rust", "rustlang")),
    CanonicalSkillDef("SQL", "database-management", ("sql", "structured query language", "t-sql", "pl/sql")),
    CanonicalSkillDef("Kotlin", "mobile-development", ("kotlin",)),
    CanonicalSkillDef("Swift", "mobile-development", ("swift",)),
    # DSA & CS Fundamentals
    CanonicalSkillDef(
        "Data Structures and Algorithms",
        "dsa",
        ("data structures and algorithms", "data structures & algorithms", "data structures", "algorithms", "dsa", "competitive programming"),
    ),
    CanonicalSkillDef("Dynamic Programming", "dsa", ("dynamic programming",)),
    CanonicalSkillDef("Graph Algorithms", "dsa", ("graph algorithms", "graphs and trees")),
    CanonicalSkillDef("DBMS", "cs-fundamentals", ("dbms", "database management systems", "database systems")),
    CanonicalSkillDef("Operating Systems", "cs-fundamentals", ("operating systems", "os internals")),
    CanonicalSkillDef("Computer Networks", "cs-fundamentals", ("computer networks", "networking", "tcp/ip")),
    CanonicalSkillDef("Object-Oriented Programming", "cs-fundamentals", ("object-oriented programming", "object oriented programming", "oop", "oops")),
    CanonicalSkillDef("System Design", "cs-fundamentals", ("system design", "distributed systems")),
    # Web / Frontend / Backend
    CanonicalSkillDef("HTML", "web-development", ("html", "html5")),
    CanonicalSkillDef("CSS", "web-development", ("css", "css3")),
    CanonicalSkillDef("Tailwind CSS", "frontend-development", ("tailwind", "tailwind css", "tailwindcss")),
    CanonicalSkillDef("React", "frontend-development", ("react", "reactjs", "react.js")),
    CanonicalSkillDef("Next.js", "frontend-development", ("next.js", "nextjs")),
    CanonicalSkillDef("Vue.js", "frontend-development", ("vue", "vue.js", "vuejs")),
    CanonicalSkillDef("Angular", "frontend-development", ("angular", "angularjs")),
    CanonicalSkillDef("Node.js", "backend-development", ("node.js", "nodejs", "node js", "node")),
    CanonicalSkillDef("Express", "backend-development", ("express", "express.js", "expressjs")),
    CanonicalSkillDef("FastAPI", "backend-development", ("fastapi", "fast api")),
    CanonicalSkillDef("Flask", "backend-development", ("flask",)),
    CanonicalSkillDef("Django", "backend-development", ("django", "django rest framework", "drf")),
    CanonicalSkillDef("Spring Boot", "backend-development", ("spring boot", "springboot")),
    CanonicalSkillDef("REST API Development", "backend-development", ("rest api", "rest apis", "restful api", "restful apis", "rest api development")),
    CanonicalSkillDef("GraphQL", "backend-development", ("graphql",)),
    # Databases
    CanonicalSkillDef("PostgreSQL", "database-management", ("postgresql", "postgresql db", "postgres", "psql")),
    CanonicalSkillDef("MySQL", "database-management", ("mysql", "mysql db")),
    CanonicalSkillDef("MongoDB", "database-management", ("mongodb", "mongo", "mongoose")),
    CanonicalSkillDef("Redis", "database-management", ("redis",)),
    CanonicalSkillDef("SQLite", "database-management", ("sqlite", "sqlite3")),
    CanonicalSkillDef("SQLAlchemy", "database-management", ("sqlalchemy",)),
    CanonicalSkillDef("Database Management", "database-management", ("database management", "relational databases")),
    CanonicalSkillDef("Frontend Development", "frontend-development", ("frontend development", "front-end development")),
    CanonicalSkillDef("Backend Development", "backend-development", ("backend development", "back-end development")),
    CanonicalSkillDef("Web Development", "web-development", ("web development", "full stack", "full-stack")),
    # ML / AI / Data Science
    CanonicalSkillDef("Machine Learning", "machine-learning", ("machine learning", "ml")),
    CanonicalSkillDef("Deep Learning", "machine-learning", ("deep learning", "dl", "neural networks")),
    CanonicalSkillDef("Scikit-learn", "machine-learning", ("scikit-learn", "sklearn", "scikit learn")),
    CanonicalSkillDef("TensorFlow", "machine-learning", ("tensorflow", "tf")),
    CanonicalSkillDef("PyTorch", "machine-learning", ("pytorch", "torch")),
    CanonicalSkillDef("Artificial Intelligence", "artificial-intelligence", ("artificial intelligence", "ai", "generative ai", "gen ai")),
    CanonicalSkillDef("Natural Language Processing", "artificial-intelligence", ("natural language processing", "nlp")),
    CanonicalSkillDef("Computer Vision", "artificial-intelligence", ("computer vision", "opencv")),
    CanonicalSkillDef("LLM Integration", "artificial-intelligence", ("llm", "large language models", "langchain", "rag")),
    CanonicalSkillDef("Data Science", "data-science", ("data science", "data analytics", "exploratory data analysis")),
    CanonicalSkillDef("Pandas", "data-science", ("pandas",)),
    CanonicalSkillDef("NumPy", "data-science", ("numpy",)),
    CanonicalSkillDef("Matplotlib", "data-science", ("matplotlib", "seaborn")),
    # Cloud & DevOps
    CanonicalSkillDef("Docker", "cloud-devops", ("docker", "dockerfile")),
    CanonicalSkillDef("Kubernetes", "cloud-devops", ("kubernetes", "k8s")),
    CanonicalSkillDef("AWS", "cloud-devops", ("aws", "amazon web services", "ec2", "s3")),
    CanonicalSkillDef("Google Cloud", "cloud-devops", ("gcp", "google cloud", "google cloud platform")),
    CanonicalSkillDef("CI/CD", "cloud-devops", ("ci/cd", "github actions", "jenkins", "gitlab ci")),
    CanonicalSkillDef("Linux", "cloud-devops", ("linux", "ubuntu", "bash", "shell scripting")),
    # Cybersecurity & Mobile
    CanonicalSkillDef("Application Security", "cybersecurity", ("application security", "owasp", "cybersecurity", "web security")),
    CanonicalSkillDef("Flutter", "mobile-development", ("flutter", "dart")),
    CanonicalSkillDef("React Native", "mobile-development", ("react native",)),
    CanonicalSkillDef("Android Development", "mobile-development", ("android", "android studio")),
    # Tools
    CanonicalSkillDef("Git", "software-tools", ("git", "version control")),
    CanonicalSkillDef("Automated Testing", "software-tools", ("pytest", "jest", "vitest", "unit testing", "automated testing", "selenium")),
    # Soft Skills
    CanonicalSkillDef("Technical Communication", "soft-skills", ("communication", "technical communication", "presentation")),
    CanonicalSkillDef("Team Leadership", "soft-skills", ("leadership", "team leadership", "mentoring")),
    CanonicalSkillDef("Teamwork & Collaboration", "soft-skills", ("teamwork", "collaboration", "agile", "scrum")),
]

_ALIAS_LOOKUP: dict[str, CanonicalSkillDef] = {}
for _item in CANONICAL_SKILLS:
    _ALIAS_LOOKUP[_item.name.lower()] = _item
    for _al in _item.aliases:
        _ALIAS_LOOKUP[_al.lower()] = _item


def slugify(text: str) -> str:
    s = text.strip().lower().replace("c++", "cpp").replace("c#", "csharp")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "skill"


def normalize_skill_name(raw_name: str) -> tuple[str, str]:
    """
    Normalize a raw skill or technology name into (canonical_name, category_slug).
    """
    cleaned = re.sub(r"\s+", " ", (raw_name or "").strip())
    if not cleaned:
        return "", "other-technical"
    key = cleaned.lower()
    if key in _ALIAS_LOOKUP:
        found = _ALIAS_LOOKUP[key]
        return found.name, found.category_slug
    # Strip trailing "db" or "framework" variants
    stripped = re.sub(r"\s+(db|framework|library|language)$", "", key).strip()
    if stripped in _ALIAS_LOOKUP:
        found = _ALIAS_LOOKUP[stripped]
        return found.name, found.category_slug
    # Preserve clean title case for unknown skills
    return cleaned, "other-technical"


def extract_skills_from_text(text: str) -> list[tuple[str, str]]:
    """
    Deterministically extract normalized (canonical_name, category_slug) pairs
    from free-form text using alias boundary matching without false positives.
    """
    if not text:
        return []
    lowered = text.lower()
    found: dict[str, str] = {}

    for alias, skill_def in _ALIAS_LOOKUP.items():
        if len(alias) <= 1:
            continue
        # Special handling for symbols like C++
        if alias in ("c++", "c#", "ci/cd"):
            pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
        else:
            pattern = r"(?<![a-z0-9+#])" + re.escape(alias) + r"(?![a-z0-9+#]|\.[a-z0-9])"
        if re.search(pattern, lowered):
            found[skill_def.name] = skill_def.category_slug

    # Standalone 'C' language check only in explicit programming contexts
    if re.search(r"(?<![a-z0-9+#.])c(?:\s*/\s*c\+\+|\s+programming|\s*,\s*c\+\+|\s*,\s*python)", lowered):
        found["C"] = "programming-languages"

    return list(found.items())


def ensure_skill_catalog_seeded(db: Session) -> None:
    existing_cats = {c.slug: c for c in db.query(SkillCategory).all()}
    for cat in SKILL_CATEGORIES:
        if cat["slug"] not in existing_cats:
            c = SkillCategory(
                slug=cat["slug"],
                name=cat["name"],
                display_order=cat["order"],
                description=cat["description"],
                is_custom=False,
            )
            db.add(c)
            db.flush()
            existing_cats[c.slug] = c

    existing_skills = {s.canonical_name.lower(): s for s in db.query(Skill).all()}
    for sd in CANONICAL_SKILLS:
        if sd.name.lower() not in existing_skills:
            cat_obj = existing_cats.get(sd.category_slug) or existing_cats["other-technical"]
            sk = Skill(
                canonical_name=sd.name,
                slug=slugify(sd.name),
                category_id=cat_obj.id,
                aliases=list(sd.aliases),
            )
            db.add(sk)
            existing_skills[sd.name.lower()] = sk
    db.flush()


def get_or_create_skill(
    db: Session,
    raw_name: str,
    preferred_category_slug: str | None = None,
) -> Skill:
    ensure_skill_catalog_seeded(db)
    canonical_name, default_cat_slug = normalize_skill_name(raw_name)
    cat_slug = preferred_category_slug or default_cat_slug

    existing = db.query(Skill).filter(Skill.canonical_name == canonical_name).first()
    if existing:
        return existing

    slug = slugify(canonical_name)
    by_slug = db.query(Skill).filter(Skill.slug == slug).first()
    if by_slug:
        return by_slug

    cat = db.query(SkillCategory).filter(SkillCategory.slug == cat_slug).first()
    if not cat:
        cat = db.query(SkillCategory).filter(SkillCategory.slug == "other-technical").first()

    skill = Skill(
        canonical_name=canonical_name,
        slug=slug,
        category_id=cat.id,
        aliases=[raw_name.strip().lower()],
    )
    db.add(skill)
    db.flush()
    return skill
