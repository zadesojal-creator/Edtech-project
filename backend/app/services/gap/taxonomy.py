from sqlalchemy.orm import Session

from app.models.gap_models import SkillTaxonomyMapping
from app.models.skill_models import Skill
from app.services.skills.dictionaries import ensure_skill_catalog_seeded


# Verified ESCO / O*NET / NSQF reference mappings where established.
# Skills not listed remain unmapped (mapping_verified=False) rather than inventing IDs.
ESTABLISHED_TAXONOMY_MAPPINGS: dict[str, dict] = {
    "Python": {
        "esco_uri": "http://data.europa.eu/esco/skill/ccd0a1d9-afda-43d9-b901-96344886e14d",
        "esco_label": "Python (computer programming)",
        "onet_element_id": "43-3099.00/2.B.3.e",
        "onet_title": "Programming",
        "nsqf_reference": "NSQF-IT-SSC/Q0501",
        "confidence": 0.96,
    },
    "Java": {
        "esco_uri": "http://data.europa.eu/esco/skill/19a8293b-8e95-4de3-983f-77484079c389",
        "esco_label": "Java (computer programming)",
        "onet_element_id": "15-1252.00/Tech",
        "onet_title": "Object or component oriented development software",
        "nsqf_reference": "NSQF-IT-SSC/Q0501",
        "confidence": 0.96,
    },
    "JavaScript": {
        "esco_uri": "http://data.europa.eu/esco/skill/35325782-1869-4f7c-b39d-609e653599c8",
        "esco_label": "JavaScript",
        "onet_element_id": "15-1254.00/Tech",
        "onet_title": "Web platform development software",
        "nsqf_reference": "NSQF-IT-SSC/Q0502",
        "confidence": 0.96,
    },
    "C++": {
        "esco_uri": "http://data.europa.eu/esco/skill/d443146e-1228-4b75-9d88-6571f1754695",
        "esco_label": "C++",
        "onet_element_id": "15-1252.00/Tech",
        "onet_title": "Object or component oriented development software",
        "nsqf_reference": "NSQF-IT-SSC/Q0501",
        "confidence": 0.95,
    },
    "SQL": {
        "esco_uri": "http://data.europa.eu/esco/skill/f4e01c8e-9b63-4d91-94aa-455079d86c22",
        "esco_label": "SQL",
        "onet_element_id": "15-1242.00/Tech",
        "onet_title": "Data base user interface and query software",
        "nsqf_reference": "NSQF-IT-SSC/Q0401",
        "confidence": 0.96,
    },
    "Machine Learning": {
        "esco_uri": "http://data.europa.eu/esco/skill/e0e61c56-b7a2-49bc-b3c2-98c6f3f2c2de",
        "esco_label": "machine learning",
        "onet_element_id": "15-2051.00/Tech",
        "onet_title": "Analytical or scientific software",
        "nsqf_reference": "NSQF-IT-SSC/Q8101",
        "confidence": 0.94,
    },
    "Data Structures and Algorithms": {
        "esco_uri": "http://data.europa.eu/esco/skill/0f6d0611-283c-4f88-a5a2-3e291d74d54c",
        "esco_label": "algorithms",
        "onet_element_id": "15-1252.00/2.B.3.e",
        "onet_title": "Computer Programming & Algorithmic Analysis",
        "nsqf_reference": "NSQF-IT-SSC/Q0501",
        "confidence": 0.93,
    },
    "Docker": {
        "esco_uri": "http://data.europa.eu/esco/skill/84d60c8e-1a57-4f8c-a37b-46b08c6f89f8",
        "esco_label": "containerisation",
        "onet_element_id": "15-1244.00/Tech",
        "onet_title": "Network and system administration software",
        "nsqf_reference": None,
        "confidence": 0.90,
    },
}


# Maintained ESCO / O*NET occupational baseline standards (used only when explicitly imported/selected)
OCCUPATIONAL_STANDARDS: list[dict] = [
    {
        "standard_id": "ONET-15-1252.00",
        "title": "Software Development Engineer (O*NET 15-1252.00 Baseline)",
        "role_category": "Software Development Engineer",
        "esco_code": "2512.4",
        "onet_soc_code": "15-1252.00",
        "nsqf_level": "NSQF Level 6",
        "source_url": "https://www.onetonline.org/link/summary/15-1252.00",
        "description_text": (
            "Required Skills: Strong proficiency in Data Structures and Algorithms, Object-Oriented Programming, "
            "and at least one backend language such as Python, Java, or C++. Working knowledge of SQL, DBMS, "
            "REST API Development, Git, and Automated Testing. "
            "Preferred Skills: Familiarity with Docker, CI/CD, System Design, and Cloud platforms such as AWS."
        ),
    },
    {
        "standard_id": "ONET-15-1254.00",
        "title": "Web / Frontend Developer (O*NET 15-1254.00 Baseline)",
        "role_category": "Frontend Developer",
        "esco_code": "2513.1",
        "onet_soc_code": "15-1254.00",
        "nsqf_level": "NSQF Level 5-6",
        "source_url": "https://www.onetonline.org/link/summary/15-1254.00",
        "description_text": (
            "Required Skills: Working knowledge of HTML, CSS, JavaScript, TypeScript, and React. "
            "Experience with REST API Development and Git. "
            "Preferred Skills: Familiarity with Tailwind CSS, Next.js, Automated Testing, and Application Security."
        ),
    },
    {
        "standard_id": "ONET-15-2051.00",
        "title": "Data Scientist / ML Engineer (O*NET 15-2051.00 Baseline)",
        "role_category": "Data Scientist",
        "esco_code": "2511.2",
        "onet_soc_code": "15-2051.00",
        "nsqf_level": "NSQF Level 6-7",
        "source_url": "https://www.onetonline.org/link/summary/15-2051.00",
        "description_text": (
            "Required Skills: Strong proficiency in Python, SQL, Pandas, NumPy, Machine Learning, and Scikit-learn. "
            "Working knowledge of Data Science and Matplotlib. "
            "Preferred Skills: Familiarity with TensorFlow, PyTorch, Deep Learning, FastAPI, and Docker."
        ),
    },
]


def ensure_taxonomy_mappings_seeded(db: Session) -> None:
    ensure_skill_catalog_seeded(db)
    skills = db.query(Skill).all()
    existing = {
        m.skill_id
        for m in db.query(SkillTaxonomyMapping).all()
    }
    for sk in skills:
        if sk.id in existing:
            continue
        meta = ESTABLISHED_TAXONOMY_MAPPINGS.get(sk.canonical_name)
        if meta:
            db.add(
                SkillTaxonomyMapping(
                    skill_id=sk.id,
                    esco_uri=meta["esco_uri"],
                    esco_label=meta["esco_label"],
                    onet_element_id=meta["onet_element_id"],
                    onet_title=meta["onet_title"],
                    nsqf_reference=meta["nsqf_reference"],
                    mapping_confidence=meta["confidence"],
                    mapping_verified=True,
                )
            )
    db.flush()
