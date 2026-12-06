"""Schema validation and deterministic operator definitions for Placement Eligibility Rules."""
from __future__ import annotations

import re
from typing import Any

ALLOWED_OPERATORS = {
    "EQUALS",
    "NOT_EQUALS",
    "GREATER_THAN",
    "GREATER_THAN_OR_EQUAL",
    "LESS_THAN",
    "LESS_THAN_OR_EQUAL",
    "IN",
    "NOT_IN",
    "EXISTS",
    "NOT_EXISTS",
}

ALLOWED_CATEGORIES = {
    "ACADEMIC",
    "ACADEMIC_HISTORY",
    "TECHNICAL",
    "ASSESSMENT",
    "EXPERIENCE",
    "ADMINISTRATIVE",
}

# Field registry mapping canonical field_key -> (expected_type, category, display_label)
ALLOWED_FIELD_CATALOG: dict[str, tuple[str, str, str]] = {
    "cgpa": ("number", "ACADEMIC", "CGPA"),
    "percentage": ("number", "ACADEMIC", "Degree Percentage"),
    "graduation_year": ("number", "ACADEMIC", "Graduation Year"),
    "branch": ("string", "ACADEMIC", "Branch / Department"),
    "degree": ("string", "ACADEMIC", "Degree"),
    "tenth_percentage": ("number", "ACADEMIC", "10th Percentage"),
    "twelfth_percentage": ("number", "ACADEMIC", "12th Percentage"),
    "active_backlogs": ("number", "ACADEMIC_HISTORY", "Active Backlogs"),
    "historical_backlogs": ("number", "ACADEMIC_HISTORY", "Historical Backlogs"),
    "required_skills": ("list_or_string", "TECHNICAL", "Required Skills"),
    "min_skill_proficiency": ("skill_prof", "TECHNICAL", "Minimum Skill Proficiency"),
    "mandatory_certifications": ("list_or_string", "TECHNICAL", "Mandatory Certifications"),
    "verified_platforms": ("number", "TECHNICAL", "Verified External Platforms"),
    "aptitude_score": ("number", "ASSESSMENT", "Aptitude Score (/30)"),
    "aptitude_pct": ("number", "ASSESSMENT", "Aptitude Percentage"),
    "coding_score": ("number", "ASSESSMENT", "Coding Assessment Score (/100)"),
    "interview_score": ("number", "ASSESSMENT", "Technical Interview Score (/10)"),
    "internship_count": ("number", "EXPERIENCE", "Internship Count"),
    "project_count": ("number", "EXPERIENCE", "Completed Projects Count"),
    "verified_documents": ("list_or_string", "ADMINISTRATIVE", "Required Documents"),
}

_FORBIDDEN_EXPR_PATTERNS = [
    r"\b(SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b",
    r"\b(__import__|eval|exec|compile|lambda)\b",
    r";\s*--",
]


def _scan_safe_value(val: Any) -> None:
    if isinstance(val, str):
        for pat in _FORBIDDEN_EXPR_PATTERNS:
            if re.search(pat, val, flags=re.IGNORECASE):
                raise ValueError("Unsafe SQL/Python expression fragment is not permitted inside eligibility rules.")
    elif isinstance(val, list):
        for x in val:
            _scan_safe_value(x)
    elif isinstance(val, dict):
        for v in val.values():
            _scan_safe_value(v)


def validate_rule_spec(rule: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a single configurable eligibility rule."""
    field_key = str(rule.get("field_key") or "").strip().lower()
    if field_key not in ALLOWED_FIELD_CATALOG:
        raise ValueError(
            f"Unsupported field_key '{field_key}'. Allowed keys: {', '.join(sorted(ALLOWED_FIELD_CATALOG.keys()))}"
        )

    expected_kind, default_cat, default_label = ALLOWED_FIELD_CATALOG[field_key]
    category = str(rule.get("category") or default_cat).strip().upper()
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"Unsupported category '{category}'.")

    operator = str(rule.get("operator") or "").strip().upper()
    if operator not in ALLOWED_OPERATORS:
        raise ValueError(f"Unsupported operator '{operator}'.")

    target_value = rule.get("target_value")
    _scan_safe_value(target_value)

    if operator in {"IN", "NOT_IN"} and not isinstance(target_value, list):
        raise ValueError(f"Operator '{operator}' requires a list target_value.")
    if operator in {"GREATER_THAN", "GREATER_THAN_OR_EQUAL", "LESS_THAN", "LESS_THAN_OR_EQUAL"}:
        if expected_kind == "number":
            try:
                float(target_value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Field '{field_key}' with operator '{operator}' requires a numeric target_value.") from exc

    rule_code = str(rule.get("rule_code") or f"{category}_{field_key}".upper()).strip()
    criterion_label = str(rule.get("criterion_label") or default_label).strip()

    return {
        "rule_code": rule_code[:80],
        "group_key": (str(rule["group_key"]).strip()[:64] if rule.get("group_key") else None),
        "category": category,
        "criterion_label": criterion_label[:200],
        "field_key": field_key,
        "operator": operator,
        "target_value": target_value,
        "is_mandatory": bool(rule.get("is_mandatory", True)),
        "allow_conditional": bool(rule.get("allow_conditional", False)),
        "requires_verified": bool(rule.get("requires_verified", False)),
        "conditional_note": (str(rule["conditional_note"]).strip() if rule.get("conditional_note") else None),
        "source": str(rule.get("source") or "TNP_ADMIN").strip()[:48],
        "approval_status": str(rule.get("approval_status") or "APPROVED").strip().upper(),
    }


def format_requirement_display(operator: str, target_value: Any) -> str:
    op_map = {
        "EQUALS": "=",
        "NOT_EQUALS": "!=",
        "GREATER_THAN": ">",
        "GREATER_THAN_OR_EQUAL": ">=",
        "LESS_THAN": "<",
        "LESS_THAN_OR_EQUAL": "<=",
        "IN": "in",
        "NOT_IN": "not in",
        "EXISTS": "must exist",
        "NOT_EXISTS": "must not exist",
    }
    sym = op_map.get(operator, operator)
    if operator in {"EXISTS", "NOT_EXISTS"}:
        return sym
    if isinstance(target_value, list):
        return f"{sym} [{', '.join(str(x) for x in target_value)}]"
    return f"{sym} {target_value}"
