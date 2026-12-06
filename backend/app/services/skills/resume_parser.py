import hashlib
from io import BytesIO
import re
from typing import Any
import zipfile
import docx
import pdfplumber

from app.core.config import get_settings
from app.services.skills.dictionaries import extract_skills_from_text

ALLOWED_EXTENSIONS = {".pdf", ".docx"}
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/x-pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",  # Some browsers send generic octet-stream for .docx; magic bytes still verified
}


class ResumeValidationError(ValueError):
    """Raised when an uploaded resume fails extension, MIME, size, or signature checks."""


def validate_resume_upload(filename: str, content_type: str | None, file_bytes: bytes) -> tuple[str, str]:
    settings = get_settings()
    if not filename:
        raise ResumeValidationError("Filename is required.")

    lower_name = filename.strip().lower()
    ext = ".pdf" if lower_name.endswith(".pdf") else (".docx" if lower_name.endswith(".docx") else "")
    if ext not in ALLOWED_EXTENSIONS:
        raise ResumeValidationError("Unsupported file format. Only PDF and DOCX resumes are accepted.")

    if not file_bytes or len(file_bytes) == 0:
        raise ResumeValidationError("Uploaded resume file is empty.")

    if len(file_bytes) > settings.MAX_RESUME_BYTES:
        mb = round(settings.MAX_RESUME_BYTES / (1024 * 1024), 1)
        raise ResumeValidationError(f"Resume exceeds maximum allowed size ({mb} MB).")

    mime = (content_type or "").split(";")[0].strip().lower()
    if mime and mime not in ALLOWED_MIME_TYPES:
        raise ResumeValidationError(f"Invalid MIME type '{mime}' for resume upload.")

    # Verify magic bytes / file container structure safely
    if ext == ".pdf":
        if not file_bytes.lstrip().startswith(b"%PDF-"):
            raise ResumeValidationError("File signature does not match a valid PDF document.")
        resolved_mime = "application/pdf"
    else:
        try:
            with zipfile.ZipFile(BytesIO(file_bytes), "r") as zf:
                if "word/document.xml" not in zf.namelist():
                    raise ResumeValidationError("Invalid DOCX archive: missing word/document.xml.")
        except zipfile.BadZipFile as exc:
            raise ResumeValidationError("File signature does not match a valid DOCX document.") from exc
        resolved_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    return ext, resolved_mime


def extract_text_from_pdf(file_bytes: bytes) -> str:
    chunks: list[str] = []
    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        # Cap pages processed for free-tier compute safety
        for page in pdf.pages[:12]:
            txt = page.extract_text() or ""
            if txt.strip():
                chunks.append(txt)
    return "\n".join(chunks).strip()


def extract_text_from_docx(file_bytes: bytes) -> str:
    doc = docx.Document(BytesIO(file_bytes))
    lines: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            lines.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines).strip()


_SECTION_HEADERS = {
    "summary": ("summary", "objective", "profile", "about me"),
    "education": ("education", "academic background", "academics", "qualifications"),
    "skills": ("skills", "technical skills", "core competencies", "technologies", "tech stack"),
    "projects": ("projects", "academic projects", "personal projects", "key projects"),
    "experience": ("experience", "work experience", "internships", "internship", "employment"),
    "certifications": ("certifications", "certificates", "licenses & certifications", "courses"),
    "achievements": ("achievements", "honors", "awards", "accomplishments", "extracurricular"),
}


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        normalized_hdr = re.sub(r"[:\-–|]+$", "", line).strip().lower()
        matched_section = None
        if len(normalized_hdr) <= 45:
            for sec_key, aliases in _SECTION_HEADERS.items():
                if normalized_hdr in aliases:
                    matched_section = sec_key
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _extract_projects_from_lines(lines: list[str]) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    if not lines:
        return projects
    current_title: str | None = None
    buffer: list[str] = []

    def _flush():
        nonlocal current_title, buffer
        if current_title:
            desc = " ".join(buffer).strip()
            techs = [name for name, _ in extract_skills_from_text(f"{current_title} {desc}")]
            projects.append(
                {
                    "title": current_title[:160],
                    "description": desc[:600],
                    "technologies": techs,
                    "source": "resume",
                    "evidence_status": "STUDENT_PROVIDED",
                }
            )
        current_title = None
        buffer = []

    for line in lines:
        is_bullet = line.startswith(("•", "-", "*", "▪"))
        # Heuristic: non-bullet short line with title/tech separator often begins a project entry
        if not is_bullet and len(line) <= 110 and ("|" in line or "—" in line or " - " in line or not current_title):
            _flush()
            current_title = re.split(r"\s*[|—]\s*|\s+-\s+", line, maxsplit=1)[0].strip()
            remainder = line[len(current_title) :].strip(" |-—")
            if remainder:
                buffer.append(remainder)
        else:
            cleaned = line.lstrip("•-*▪ ").strip()
            if current_title:
                buffer.append(cleaned)
            else:
                current_title = cleaned[:120]
    _flush()
    return projects[:10]


def parse_resume_document(filename: str, content_type: str | None, file_bytes: bytes) -> dict[str, Any]:
    """
    Validate and parse a PDF or DOCX resume into structured, evidence-tagged fields.
    Confidence represents extraction confidence, never verified technical competence.
    """
    ext, resolved_mime = validate_resume_upload(filename, content_type, file_bytes)
    sha256 = hashlib.sha256(file_bytes).hexdigest()

    if ext == ".pdf":
        raw_text = extract_text_from_pdf(file_bytes)
    else:
        raw_text = extract_text_from_docx(file_bytes)

    if not raw_text:
        raise ResumeValidationError(
            "No extractable text found in the uploaded resume. Ensure the PDF is text-based (not a flat image scan)."
        )

    sections = _split_sections(raw_text)

    # Extract student contact & links
    emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
    urls = re.findall(r"https?://[^\s,)>]+", raw_text)
    cgpa_match = re.search(r"(?:cgpa|gpa)\s*[:\-]?\s*(\d(?:\.\d{1,2})?)\s*(?:/\s*(10|4)(?:\.0)?)?", raw_text, re.IGNORECASE)
    grad_match = re.search(r"\b(202[3-9]|203[0-2])\b", "\n".join(sections.get("education", [])) or raw_text)

    skills_section_text = "\n".join(sections.get("skills", []))
    explicit_skills = dict(extract_skills_from_text(skills_section_text))
    all_skills = dict(extract_skills_from_text(raw_text))

    extracted_skills: list[dict[str, Any]] = []
    for skill_name, cat_slug in all_skills.items():
        in_skills_section = skill_name in explicit_skills
        extracted_skills.append(
            {
                "skill": skill_name,
                "category_slug": cat_slug,
                "source": "resume",
                "evidence_status": "STUDENT_PROVIDED",
                "confidence": 0.9 if in_skills_section else 0.72,
                "context": "explicit_skills_section" if in_skills_section else "resume_body_text",
            }
        )

    projects = _extract_projects_from_lines(sections.get("projects", []))
    education = sections.get("education", [])[:8]
    experience = [l.lstrip("•-*▪ ").strip() for l in sections.get("experience", [])][:12]
    certifications = [l.lstrip("•-*▪ ").strip() for l in sections.get("certifications", [])][:12]
    achievements = [l.lstrip("•-*▪ ").strip() for l in sections.get("achievements", [])][:12]

    return {
        "file_extension": ext,
        "mime_type": resolved_mime,
        "file_size_bytes": len(file_bytes),
        "sha256_hash": sha256,
        "text_excerpt": raw_text[:4000],
        "full_text_length": len(raw_text),
        "student_info": {
            "emails": list(dict.fromkeys(emails))[:3],
            "links": list(dict.fromkeys(urls))[:10],
            "cgpa": float(cgpa_match.group(1)) if cgpa_match else None,
            "graduation_year": int(grad_match.group(1)) if grad_match else None,
        },
        "education": education,
        "skills": extracted_skills,
        "projects": projects,
        "experience": experience,
        "certifications": certifications,
        "achievements": achievements,
        "note": "Resume-extracted items represent STUDENT_PROVIDED claims, not independently verified competence.",
    }
