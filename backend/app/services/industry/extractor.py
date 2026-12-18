from __future__ import annotations

import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
import re
from typing import Any, Optional
import zipfile

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.industry_models import (
    IndustryJobPosting,
    IndustryJobPostingVersion,
    IndustryJobSkill,
    IndustrySkillAlias,
    IndustrySkillReviewItem,
)
from app.models.skill_models import Skill
from app.services.gap.jd_parser import JobIngestionError, sanitize_untrusted_jd_text
from app.services.skills.dictionaries import (
    CANONICAL_SKILLS,
    ensure_skill_catalog_seeded,
    extract_skills_from_text,
    get_or_create_skill,
    slugify,
)
from app.services.skills.resume_parser import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    ResumeValidationError,
    extract_text_from_docx,
    extract_text_from_pdf,
)

# Extra recognized soft skills mapped deterministically into soft-skills category
EXTRA_SOFT_SKILL_PATTERNS: dict[str, tuple[str, ...]] = {
    "Problem Solving": ("problem solving", "problem-solving", "troubleshooting"),
    "Analytical Thinking": ("analytical thinking", "analytical skills", "critical thinking"),
    "Adaptability": ("adaptability", "fast learner", "willingness to learn"),
}

_STOP_WORDS_UPPER = {
    "THE", "AND", "FOR", "WITH", "YOU", "ARE", "OUR", "THIS", "THAT", "WILL",
    "WHO", "WHAT", "REQUIRED", "PREFERRED", "SKILLS", "EXPERIENCE", "BTECH",
    "MTECH", "BS", "MS", "BA", "MA", "USA", "INDIA", "REMOTE", "HYBRID",
    "ONSITE", "FULL", "TIME", "PART", "WORK", "TEAM", "ROLE", "JOB", "UTC",
    "PDF", "DOCX", "HTTP", "HTTPS", "HTML", "CSS",  # HTML/CSS already canonical
}

_TECH_CANDIDATE_PATTERN = re.compile(
    r"(?:skills?\s*(?:required|preferred|include|:)|stack\s*:|technologies?\s*:|experience\s+(?:with|in))\s*([^\n.;]{4,220})",
    flags=re.IGNORECASE,
)


class _VisibleTextHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._in_jsonld = False
        self.chunks: list[str] = []
        self.jsonld_blocks: list[str] = []
        self._current_jsonld: list[str] = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        attr_map = dict(attrs)
        if t == "script" and (attr_map.get("type") or "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._current_jsonld = []
            return
        if t in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_blocks.append("".join(self._current_jsonld))
            self._current_jsonld = []
            return
        if t in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._in_jsonld:
            self._current_jsonld.append(data)
        elif self._skip_depth == 0 and data.strip():
            self.chunks.append(data.strip())


def extract_text_and_jsonld_from_html(raw_html: str) -> tuple[str, dict[str, Any]]:
    parser = _VisibleTextHTMLParser()
    parser.feed(raw_html or "")
    parser.close()
    text_out = "\n".join(parser.chunks)
    job_meta: dict[str, Any] = {}
    for block in parser.jsonld_blocks:
        try:
            loaded = json.loads(block)
            items = loaded if isinstance(loaded, list) else [loaded]
            for it in items:
                if isinstance(it, dict) and it.get("@type") == "JobPosting":
                    job_meta = it
                    break
        except Exception:
            continue
    return text_out, job_meta


def validate_and_extract_jd_document(
    filename: str, content_type: str | None, file_bytes: bytes
) -> str:
    """Validate uploaded PDF/DOCX/TXT job description safely and extract text."""
    settings = get_settings()
    if not filename:
        raise JobIngestionError("Filename is required.")
    lower_name = filename.strip().lower()
    if lower_name.endswith(".txt"):
        if not file_bytes:
            raise JobIngestionError("Uploaded text file is empty.")
        if len(file_bytes) > settings.MAX_RESUME_BYTES:
            raise JobIngestionError("Uploaded file exceeds size limit.")
        return file_bytes.decode("utf-8", errors="replace")

    if not any(lower_name.endswith(ext) for ext in ALLOWED_EXTENSIONS):
        raise JobIngestionError(
            "Unsupported job description file type. Upload PDF, DOCX, or TXT."
        )

    try:
        ext, _ = _validate_pdf_or_docx(filename, content_type, file_bytes)
        if ext == ".pdf":
            txt = extract_text_from_pdf(file_bytes)
        else:
            txt = extract_text_from_docx(file_bytes)
    except (ResumeValidationError, zipfile.BadZipFile, Exception) as exc:
        raise JobIngestionError(f"Invalid or unreadable job description file: {exc}") from exc

    if not txt or len(txt.strip()) < 20:
        raise JobIngestionError("Could not extract sufficient readable text from document.")
    return txt


def _validate_pdf_or_docx(filename: str, content_type: str | None, file_bytes: bytes) -> tuple[str, str]:
    settings = get_settings()
    lower = filename.strip().lower()
    ext = ".pdf" if lower.endswith(".pdf") else ".docx"
    if not file_bytes:
        raise ResumeValidationError("Uploaded file is empty.")
    if len(file_bytes) > settings.MAX_RESUME_BYTES:
        raise ResumeValidationError("File exceeds maximum allowed size.")
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime and mime not in ALLOWED_MIME_TYPES:
        raise ResumeValidationError(f"Unsupported MIME type '{mime}'.")
    if ext == ".pdf":
        if not file_bytes.lstrip().startswith(b"%PDF-"):
            raise ResumeValidationError("Corrupt or non-PDF binary signature.")
        return ext, "application/pdf"
    with zipfile.ZipFile(BytesIO(file_bytes), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ResumeValidationError("Invalid DOCX structure.")
    return ext, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def compute_posting_content_hash(company_name: str, title: str, cleaned_text: str) -> str:
    norm_comp = re.sub(r"\s+", " ", (company_name or "").strip().lower())
    norm_title = re.sub(r"\s+", " ", (title or "").strip().lower())
    norm_body = re.sub(r"\s+", " ", (cleaned_text or "").strip().lower())[:2500]
    payload = f"{norm_comp}|{norm_title}|{norm_body}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def detect_experience_level(title: str, cleaned_text: str) -> str:
    combined = f"{title} {cleaned_text}".lower()
    if any(k in combined for k in ("intern", "fresher", "graduate engineer", "entry level", "entry-level", "0-1 year", "0-2 year")):
        return "FRESHER"
    if re.search(r"\b(?:5|6|7|8|9|10)\+?\s*years?\b", combined) or "senior " in combined or "staff " in combined or "principal " in combined:
        return "SENIOR"
    if re.search(r"\b(?:3|4)\s*(?:\+|-|\s*to\s*)\s*\d*\s*years?\b", combined) or "mid-level" in combined:
        return "MID"
    if re.search(r"\b(?:1|2)\s*(?:\+|-|\s*to\s*)\s*\d*\s*years?\b", combined):
        return "EARLY_CAREER"
    return "UNSPECIFIED"


def _detect_explicit_proficiency(sentence: str) -> Optional[str]:
    s = sentence.lower()
    if any(k in s for k in ("expert", "deep expertise", "mastery")):
        return "EXPERT"
    if any(k in s for k in ("advanced", "strong proficiency", "highly proficient")):
        return "ADVANCED"
    if any(k in s for k in ("intermediate", "working knowledge", "solid experience")):
        return "INTERMEDIATE"
    if any(k in s for k in ("beginner", "basic knowledge", "familiarity", "exposure")):
        return "BEGINNER"
    return None


def _detect_language(cleaned_text: str) -> str:
    if not cleaned_text:
        return "unknown"
    ascii_chars = sum(1 for ch in cleaned_text[:1000] if ord(ch) < 128)
    ratio = ascii_chars / max(1, len(cleaned_text[:1000]))
    if ratio >= 0.85:
        return "en"
    return "other"


def extract_industry_skills_and_metadata(
    db: Session,
    *,
    institution_id: str,
    title: str,
    raw_text: str,
) -> dict[str, Any]:
    """
    Deterministically process an untrusted job description:
    - Sanitize HTML/scripts/prompt injections
    - Extract experience/education/language
    - Classify MANDATORY | PREFERRED | OPTIONAL | INFERRED
    - Normalize against SkillBridge taxonomy + institution custom aliases
    - Surface unknown skill candidates instead of discarding them silently
    - Preserve explicit proficiency only (None if unstated)
    """
    ensure_skill_catalog_seeded(db)
    cleaned, injection_warnings = sanitize_untrusted_jd_text(raw_text)

    exp_match = re.search(
        r"(\d+\s*(?:\+|\-\s*\d+)?\s*years?\s+(?:of\s+)?experience[^\n.]{0,80})",
        cleaned,
        flags=re.IGNORECASE,
    )
    edu_match = re.search(
        r"((?:b\.?\s?tech|b\.?\s?e\.?|bachelor|master|m\.?\s?tech|degree\s+in)[^\n.]{0,100})",
        cleaned,
        flags=re.IGNORECASE,
    )

    skills_by_name = {s.canonical_name.lower(): s for s in db.query(Skill).all()}
    alias_rows = (
        db.query(IndustrySkillAlias)
        .filter(IndustrySkillAlias.institution_id == institution_id)
        .all()
    )
    custom_aliases = {a.alias_lower: a.skill_id for a in alias_rows}
    skills_by_id = {s.id: s for s in skills_by_name.values()}

    extracted: dict[str, dict[str, Any]] = {}
    section_req_type = "INFERRED"

    for line in cleaned.splitlines():
        line_str = line.strip()
        if not line_str:
            continue
        low_line = line_str.lower()
        if len(line_str) <= 70:
            if any(h in low_line for h in ("optional", "bonus")):
                section_req_type = "OPTIONAL"
            elif any(h in low_line for h in ("preferred", "nice to have", "good to have", "desired", "plus")):
                section_req_type = "PREFERRED"
            elif any(h in low_line for h in ("required", "requirements", "must have", "mandatory", "qualifications", "technical skills")):
                section_req_type = "MANDATORY"

        for chunk in re.split(r"(?<=[.;])\s+", line_str):
            chunk = chunk.strip()
            if not chunk:
                continue
            chunk_low = chunk.lower()
            line_req = section_req_type
            if any(h in chunk_low for h in ("optional:", "bonus:")):
                line_req = "OPTIONAL"
            elif any(h in chunk_low for h in ("preferred", "nice to have", "good to have", "desired")):
                line_req = "PREFERRED"
            elif any(h in chunk_low for h in ("required", "must have", "mandatory", "essential")):
                line_req = "MANDATORY"

            explicit_prof = _detect_explicit_proficiency(chunk)

            # 1. Canonical skills match
            for canonical_name, cat_slug in extract_skills_from_text(chunk):
                sk_obj = skills_by_name.get(canonical_name.lower())
                if sk_obj is None:
                    sk_obj = get_or_create_skill(db, canonical_name, preferred_category_slug=cat_slug)
                    skills_by_name[canonical_name.lower()] = sk_obj
                    skills_by_id[sk_obj.id] = sk_obj

                orig_term = canonical_name
                for sd in CANONICAL_SKILLS:
                    if sd.name == canonical_name:
                        for cand in (sd.name, *sd.aliases):
                            m = re.search(r"(?<![a-z0-9+#.])" + re.escape(cand.lower()) + r"(?![a-z0-9+#.])", chunk_low)
                            if m:
                                orig_term = chunk[m.start() : m.end()]
                                break
                        break

                conf = 0.92 if line_req in {"MANDATORY", "PREFERRED"} else 0.68
                key = f"skill:{sk_obj.id}"
                if key not in extracted:
                    extracted[key] = {
                        "skill_id": sk_obj.id,
                        "original_text": orig_term,
                        "canonical_name_candidate": sk_obj.canonical_name,
                        "category_slug": cat_slug,
                        "is_soft_skill": cat_slug == "soft-skills",
                        "requirement_type": line_req,
                        "explicit_proficiency": explicit_prof,
                        "extraction_method": "TAXONOMY_DICTIONARY",
                        "confidence": conf,
                        "mapping_confidence": 0.98,
                        "evidence_snippet": chunk[:350],
                        "review_status": "PENDING_REVIEW" if line_req == "INFERRED" else "AUTO_MAPPED",
                        "review_reason": "INFERRED_REQUIREMENT" if line_req == "INFERRED" else None,
                    }
                else:
                    if line_req == "MANDATORY" and extracted[key]["requirement_type"] != "MANDATORY":
                        extracted[key]["requirement_type"] = "MANDATORY"
                        extracted[key]["confidence"] = 0.92
                        extracted[key]["review_status"] = "AUTO_MAPPED"
                        extracted[key]["review_reason"] = None
                    if explicit_prof and not extracted[key]["explicit_proficiency"]:
                        extracted[key]["explicit_proficiency"] = explicit_prof

            # 2. Extra soft skills
            for soft_name, patterns in EXTRA_SOFT_SKILL_PATTERNS.items():
                if any(re.search(r"\b" + re.escape(p) + r"\b", chunk_low) for p in patterns):
                    sk_obj = get_or_create_skill(db, soft_name, preferred_category_slug="soft-skills")
                    key = f"skill:{sk_obj.id}"
                    if key not in extracted:
                        extracted[key] = {
                            "skill_id": sk_obj.id,
                            "original_text": soft_name,
                            "canonical_name_candidate": sk_obj.canonical_name,
                            "category_slug": "soft-skills",
                            "is_soft_skill": True,
                            "requirement_type": line_req,
                            "explicit_proficiency": None,
                            "extraction_method": "SOFT_SKILL_LEXICON",
                            "confidence": 0.85,
                            "mapping_confidence": 0.95,
                            "evidence_snippet": chunk[:350],
                            "review_status": "AUTO_MAPPED",
                            "review_reason": None,
                        }

            # 3. Institution custom aliases
            for alias_low, sk_id in custom_aliases.items():
                if re.search(r"(?<![a-z0-9])" + re.escape(alias_low) + r"(?![a-z0-9])", chunk_low):
                    sk_obj = skills_by_id.get(sk_id)
                    if sk_obj:
                        key = f"skill:{sk_obj.id}"
                        if key not in extracted:
                            extracted[key] = {
                                "skill_id": sk_obj.id,
                                "original_text": alias_low,
                                "canonical_name_candidate": sk_obj.canonical_name,
                                "category_slug": "other-technical",
                                "is_soft_skill": False,
                                "requirement_type": line_req,
                                "explicit_proficiency": explicit_prof,
                                "extraction_method": "CUSTOM_ALIAS",
                                "confidence": 0.88,
                                "mapping_confidence": 0.95,
                                "evidence_snippet": chunk[:350],
                                "review_status": "AUTO_MAPPED",
                                "review_reason": None,
                            }

            # 4. Unknown skill candidates inside explicit skill lists (never silently discard!)
            for m in _TECH_CANDIDATE_PATTERN.finditer(chunk):
                segment = m.group(1)
                parts = [
                    re.sub(r"\s+(?:preferred|required|optional)$", "", p.strip(" .:()[]"), flags=re.IGNORECASE).strip()
                    for p in re.split(r"(?:,|/|\||(?:\s+(?:and|or|&)\s+))", segment, flags=re.IGNORECASE)
                ]
                for part in parts:
                    if not (2 <= len(part) <= 32):
                        continue
                    low_p = part.lower()
                    if any(w in low_p for w in ("and ", "or ", "with ", "years", "experience", "knowledge", "strong", "good")):
                        continue
                    if part.upper() in _STOP_WORDS_UPPER:
                        continue
                    if any(k == low_p or low_p in getattr(sd, "aliases", ()) for sd in CANONICAL_SKILLS for k in (sd.name.lower(),)):
                        continue
                    if low_p in custom_aliases:
                        continue
                    if any(low_p in v["canonical_name_candidate"].lower() or low_p in v["original_text"].lower() for v in extracted.values()):
                        continue
                    # Heuristic: CamelCase, ALLCAPS tech acronym, or single capitalized proper noun like Kafka / Terraform / Grafana
                    if re.match(r"^(?:[A-Z][a-zA-Z0-9.+#-]{1,28}|[A-Z]{2,10})$", part):
                        unk_key = f"unknown:{low_p}"
                        if unk_key not in extracted:
                            extracted[unk_key] = {
                                "skill_id": None,
                                "original_text": part,
                                "canonical_name_candidate": part,
                                "category_slug": "other-technical",
                                "is_soft_skill": False,
                                "requirement_type": line_req,
                                "explicit_proficiency": explicit_prof,
                                "extraction_method": "UNMAPPED_CANDIDATE",
                                "confidence": 0.55,
                                "mapping_confidence": 0.0,
                                "evidence_snippet": chunk[:350],
                                "review_status": "PENDING_REVIEW",
                                "review_reason": "UNKNOWN_SKILL",
                            }

    items = list(extracted.values())
    avg_conf = round(sum(i["confidence"] for i in items) / len(items), 3) if items else 0.0

    return {
        "cleaned_text": cleaned,
        "injection_warnings": injection_warnings,
        "language": _detect_language(cleaned),
        "experience_level": detect_experience_level(title, cleaned),
        "experience_text": exp_match.group(1).strip() if exp_match else None,
        "education_text": edu_match.group(1).strip() if edu_match else None,
        "skills": items,
        "extraction_confidence": avg_conf,
    }


def persist_industry_posting(
    db: Session,
    *,
    institution_id: str,
    title: str,
    company_name: str,
    role_name: str,
    raw_text: str,
    source_type: str,
    source_id: Optional[str] = None,
    source_url: Optional[str] = None,
    source_reliability: str = "HIGH",
    company_id: Optional[str] = None,
    job_role_id: Optional[str] = None,
    job_description_id: Optional[str] = None,
    placement_drive_id: Optional[str] = None,
    industry: Optional[str] = None,
    location: Optional[str] = None,
    experience_level_override: Optional[str] = None,
    submitted_by_user_id: Optional[str] = None,
    submitted_by_role: str = "tnp_admin",
    posted_at: Optional[Any] = None,
    expires_at: Optional[Any] = None,
    external_posting_key: Optional[str] = None,
    approval_status: str = "APPROVED",
    requirement_overrides: Optional[list[dict[str, Any]]] = None,
) -> tuple[IndustryJobPosting, bool]:
    """
    Create or deduplicate an IndustryJobPosting and persist IndustryJobSkill + ReviewQueue items.
    Returns (posting, created_new: bool).
    """
    parsed = extract_industry_skills_and_metadata(
        db,
        institution_id=institution_id,
        title=title,
        raw_text=raw_text,
    )
    content_hash = compute_posting_content_hash(company_name, title, parsed["cleaned_text"])

    existing = (
        db.query(IndustryJobPosting)
        .filter(
            IndustryJobPosting.institution_id == institution_id,
            IndustryJobPosting.content_hash == content_hash,
        )
        .first()
    )
    if existing is not None:
        return existing, False

    if not location:
        loc_m = re.search(
            r"(?:location|based\s+in)\s*[:\-]?\s*([A-Za-z][A-Za-z\s,]{2,40})",
            parsed["cleaned_text"],
            flags=re.IGNORECASE,
        )
        if loc_m:
            location = loc_m.group(1).strip(" ,.\n")

    posting = IndustryJobPosting(
        institution_id=institution_id,
        source_id=source_id,
        company_id=company_id,
        job_role_id=job_role_id,
        job_description_id=job_description_id,
        placement_drive_id=placement_drive_id,
        external_posting_key=external_posting_key,
        content_hash=content_hash,
        title=title.strip(),
        company_name=company_name.strip(),
        role_name=(role_name or title).strip(),
        industry=industry,
        location=location,
        experience_level=experience_level_override or parsed["experience_level"],
        experience_text=parsed["experience_text"],
        education_text=parsed["education_text"],
        source_type=source_type,
        source_url=source_url,
        source_reliability=source_reliability,
        submitted_by_user_id=submitted_by_user_id,
        submitted_by_role=submitted_by_role,
        raw_text=raw_text,
        cleaned_text=parsed["cleaned_text"],
        language=parsed["language"],
        extraction_confidence=parsed["extraction_confidence"],
        current_version=1,
        approval_status=approval_status,
        posting_status="ACTIVE",
        is_active=True,
        posted_at=posted_at,
        expires_at=expires_at,
    )
    db.add(posting)
    db.flush()

    db.add(
        IndustryJobPostingVersion(
            posting_id=posting.id,
            version_number=1,
            cleaned_text_snapshot=parsed["cleaned_text"],
            extraction_summary={
                "skills_extracted": len(parsed["skills"]),
                "injection_warnings": parsed["injection_warnings"],
                "extraction_confidence": parsed["extraction_confidence"],
            },
            created_by_user_id=submitted_by_user_id,
        )
    )

    override_map = {
        str(o.get("canonical_name") or "").lower(): o for o in (requirement_overrides or [])
    }

    for item in parsed["skills"]:
        req_type = item["requirement_type"]
        ov = override_map.get(item["canonical_name_candidate"].lower())
        if ov and ov.get("requirement_type") in {"MANDATORY", "PREFERRED", "OPTIONAL"}:
            req_type = ov["requirement_type"]

        js = IndustryJobSkill(
            posting_id=posting.id,
            institution_id=institution_id,
            skill_id=item["skill_id"],
            original_text=item["original_text"],
            canonical_name_candidate=item["canonical_name_candidate"],
            category_slug=item["category_slug"],
            is_soft_skill=item["is_soft_skill"],
            requirement_type=req_type,
            explicit_proficiency=item["explicit_proficiency"],
            extraction_method=item["extraction_method"],
            confidence=item["confidence"],
            mapping_confidence=item["mapping_confidence"],
            evidence_snippet=item["evidence_snippet"],
            review_status=item["review_status"],
        )
        db.add(js)
        db.flush()

        if item["review_status"] == "PENDING_REVIEW":
            db.add(
                IndustrySkillReviewItem(
                    institution_id=institution_id,
                    posting_id=posting.id,
                    job_skill_id=js.id,
                    reason=item.get("review_reason") or "LOW_CONFIDENCE_EXTRACTION",
                    proposed_term=item["original_text"],
                    suggested_skill_id=item["skill_id"],
                    proposed_requirement_type=req_type,
                    status="PENDING",
                )
            )

    db.flush()
    return posting, True
