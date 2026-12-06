"""Explainable gap prioritization, prerequisite ordering, and study schedule engine."""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any

from sqlalchemy.orm import Session

from app.models.gap_models import JobRequiredSkill, JobRequirementVersion, SkillGapResult
from app.models.learning_models import LearningAssessment, StudentLearningPreference

CANONICAL_STAGES = [
    ("Foundation", 1),
    ("Core concepts", 2),
    ("Practical implementation", 3),
    ("Advanced application", 4),
    ("Project development", 5),
    ("Assessment and revision", 6),
]

# Directed prerequisite DAG (canonical skill name -> list of prerequisite canonical skill names)
SKILL_PREREQUISITES: dict[str, list[str]] = {
    "FastAPI": ["Python", "SQL"],
    "Django": ["Python", "SQL"],
    "Flask": ["Python"],
    "SQLAlchemy": ["Python", "SQL"],
    "PyTorch": ["Python", "Data Structures"],
    "TensorFlow": ["Python", "Data Structures"],
    "Scikit-learn": ["Python"],
    "Pandas": ["Python"],
    "NumPy": ["Python"],
    "Machine Learning": ["Python", "SQL"],
    "Deep Learning": ["Python", "Machine Learning"],
    "React": ["JavaScript", "HTML", "CSS"],
    "Next.js": ["React", "TypeScript"],
    "TypeScript": ["JavaScript"],
    "Node.js": ["JavaScript"],
    "Express": ["Node.js"],
    "Tailwind CSS": ["CSS", "HTML"],
    "PostgreSQL": ["SQL"],
    "MySQL": ["SQL"],
    "Docker": ["Linux", "Git"],
    "Kubernetes": ["Docker", "Linux"],
    "CI/CD": ["Git", "Docker"],
    "AWS": ["Linux", "Networking"],
    "System Design": ["REST APIs", "SQL"],
    "GraphQL": ["REST APIs"],
}


def compute_skill_demand_counts(db: Session) -> dict[str, int]:
    """Count how many active job requirement versions reference each skill_id."""
    rows = (
        db.query(JobRequiredSkill.skill_id)
        .join(
            JobRequirementVersion,
            JobRequirementVersion.id == JobRequiredSkill.version_id,
        )
        .all()
    )
    counts: dict[str, int] = {}
    for (skill_id,) in rows:
        counts[skill_id] = counts.get(skill_id, 0) + 1
    return counts


def compute_assessment_weaknesses(db: Session, student_id: str) -> dict[str, list[LearningAssessment]]:
    """Return failed or low-scoring (<70%) assessments keyed by skill_id."""
    rows = (
        db.query(LearningAssessment)
        .filter(LearningAssessment.student_id == student_id)
        .all()
    )
    weaknesses: dict[str, list[LearningAssessment]] = {}
    for row in rows:
        if row.score is None:
            continue
        pct = (row.score / max(row.max_score, 1.0)) * 100.0
        if row.passed is False or pct < 70.0:
            weaknesses.setdefault(row.skill_id, []).append(row)
    return weaknesses


def compute_objective_priority(
    gap_result: SkillGapResult,
    demand_count: int,
    prerequisite_of_count: int,
    has_weak_assessment: bool,
    skill_name: str,
) -> tuple[float, str, str]:
    """
    Explainable weighted priority formula (0-100 scale):
    - Mandatory vs Preferred weight (35 vs 14)
    - Proficiency gap magnitude (up to 30; INSUFFICIENT_EVIDENCE gets 22)
    - Active industry demand count across stored JDs (up to 15)
    - Prerequisite leverage (up to 10 if other gaps depend on this skill)
    - Weak/failed assessment bonus (+10)
    """
    mandatory_pts = 35.0 if gap_result.requirement_type == "MANDATORY" else 14.0

    if gap_result.gap_category == "INSUFFICIENT_EVIDENCE":
        gap_pts = 22.0
        gap_desc = "insufficient verified evidence"
    elif gap_result.gap_category in {"MISSING", "MISSING_REQUIRED", "MISSING_PREFERRED"}:
        if gap_result.requirement_type == "MANDATORY":
            gap_pts = min(30.0, 12.0 + gap_result.required_level * 4.5)
            gap_desc = f"missing mandatory target level {gap_result.required_label}"
        else:
            gap_pts = min(22.0, 8.0 + gap_result.required_level * 3.5)
            gap_desc = f"missing preferred target level {gap_result.required_label}"
    else:
        raw_gap = max(0, gap_result.proficiency_gap or (gap_result.required_level - (gap_result.actual_level or 0)))
        gap_pts = min(28.0, raw_gap * 9.0)
        gap_desc = f"proficiency gap from {gap_result.actual_label} to {gap_result.required_label}"

    demand_pts = min(15.0, float(demand_count) * 4.0)
    prereq_pts = min(10.0, float(prerequisite_of_count) * 5.0)
    assessment_pts = 10.0 if has_weak_assessment else 0.0

    total = round(min(100.0, mandatory_pts + gap_pts + demand_pts + prereq_pts + assessment_pts), 1)
    if total >= 65.0 or (
        gap_result.requirement_type == "MANDATORY"
        and gap_result.gap_category in {"MISSING", "MISSING_REQUIRED"}
    ):
        label = "HIGH"
    elif total >= 40.0:
        label = "MEDIUM"
    else:
        label = "LOW"

    reasons = [
        f"{gap_result.requirement_type.lower()} requirement ({int(mandatory_pts)} pts)",
        f"{gap_desc} ({round(gap_pts, 1)} pts)",
    ]
    if demand_pts > 0:
        reasons.append(f"requested in {demand_count} stored JD(s) (+{round(demand_pts, 1)} pts)")
    if prereq_pts > 0:
        reasons.append(f"prerequisite for {prerequisite_of_count} target gap skill(s) (+{round(prereq_pts, 1)} pts)")
    if assessment_pts > 0:
        reasons.append("prior weak assessment score (+10 pts)")

    rationale = f"{skill_name} scored {total}/100 ({label}): " + "; ".join(reasons) + "."
    return total, label, rationale


def topologically_order_skills(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Order skill gap items so prerequisites appear before dependent skills,
    breaking ties by priority_score descending.
    """
    by_name = {item["skill_name"]: item for item in items}
    in_degree: dict[str, int] = {name: 0 for name in by_name}
    dependents: dict[str, list[str]] = {name: [] for name in by_name}

    for name in by_name:
        for prereq in SKILL_PREREQUISITES.get(name, []):
            if prereq in by_name and prereq != name:
                in_degree[name] += 1
                dependents[prereq].append(name)

    ready = [by_name[name] for name, deg in in_degree.items() if deg == 0]
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    while ready:
        ready.sort(key=lambda x: (-x["priority_score"], x["skill_name"]))
        current = ready.pop(0)
        name = current["skill_name"]
        if name in visited:
            continue
        visited.add(name)
        ordered.append(current)
        for dep in dependents.get(name, []):
            in_degree[dep] -= 1
            if in_degree[dep] <= 0 and dep not in visited:
                ready.append(by_name[dep])

    # Safety fallback in case of unexpected cycle
    remaining = [item for item in items if item["skill_name"] not in visited]
    remaining.sort(key=lambda x: (-x["priority_score"], x["skill_name"]))
    ordered.extend(remaining)
    return ordered


def classify_stage_for_objective(gap_result: SkillGapResult, skill_name: str, is_prereq_for_others: bool) -> str:
    """Assign each gap item to the most appropriate stage out of CANONICAL_STAGES."""
    actual = gap_result.actual_level or 0
    required = gap_result.required_level

    if gap_result.gap_category in {"INSUFFICIENT_EVIDENCE", "WEAK_EVIDENCE"}:
        return "Assessment and revision"
    if actual == 0 and (is_prereq_for_others or skill_name in {"Python", "SQL", "JavaScript", "Git", "HTML", "CSS", "Linux"}):
        return "Foundation"
    if actual == 0 or required <= 2:
        return "Core concepts"
    if actual == 1 and required >= 3:
        return "Practical implementation"
    if actual >= 2 and required >= 3:
        return "Advanced application"
    return "Core concepts"


def estimate_objective_hours(
    gap_result: SkillGapResult,
    academic_workload_level: str | None = None,
) -> float:
    """Estimate realistic study hours dynamically from proficiency delta and gap category."""
    if gap_result.gap_category in {"INSUFFICIENT_EVIDENCE", "WEAK_EVIDENCE"}:
        base_hours = 4.0
    else:
        actual = gap_result.actual_level or 0
        delta = max(1, gap_result.required_level - actual)
        req_bonus = 2.0 if gap_result.requirement_type == "MANDATORY" else 1.0
        base_hours = delta * 5.0 + req_bonus

    # Slightly modulate buffer for high academic workload
    if academic_workload_level and academic_workload_level.upper() == "HIGH":
        base_hours = round(base_hours * 1.1, 1)
    return round(base_hours, 1)


def build_weekly_schedule(
    objectives: list[dict[str, Any]],
    preference: StudentLearningPreference | None,
) -> list[dict[str, Any]]:
    """
    Distribute ordered learning objectives across weekly study blocks.
    Respects student's weekly_study_hours when set, or marks schedule as default paced.
    """
    if not objectives:
        return []

    weekly_hours = preference.weekly_study_hours if (preference and preference.weekly_study_hours) else None
    workload = (preference.academic_workload_level or "").upper() if preference else ""
    effective_weekly_hours = weekly_hours or (4.0 if workload == "HIGH" else 6.0)
    effective_weekly_hours = max(2.0, float(effective_weekly_hours))
    pace_source = "STUDENT_PREFERENCE" if weekly_hours else "DEFAULT_ESTIMATE_UNSET_PREFERENCE"

    target_weeks_cap: int | None = None
    deadline_note: str | None = None
    if preference and preference.target_completion_date:
        try:
            target_dt = datetime.fromisoformat(preference.target_completion_date.replace("Z", "+00:00"))
            if target_dt.tzinfo is None:
                target_dt = target_dt.replace(tzinfo=timezone.utc)
            days_left = max(7, (target_dt - datetime.now(timezone.utc)).days)
            target_weeks_cap = max(1, math.ceil(days_left / 7))
            total_hrs = sum(float(o["estimated_hours"]) for o in objectives)
            needed_per_week = round(total_hrs / target_weeks_cap, 1)
            if needed_per_week > effective_weekly_hours:
                deadline_note = (
                    f"Target date implies ~{needed_per_week} hrs/week; exceeds configured "
                    f"{effective_weekly_hours} hrs/week capacity."
                )
        except ValueError:
            deadline_note = None

    schedule: list[dict[str, Any]] = []
    week_idx = 1
    week_remaining = effective_weekly_hours
    current_items: list[dict[str, Any]] = []

    for obj in objectives:
        remaining_obj_hours = float(obj["estimated_hours"])
        while remaining_obj_hours > 0.01:
            if week_remaining <= 0.01:
                schedule.append(
                    {
                        "week": week_idx,
                        "allocated_hours": round(effective_weekly_hours - week_remaining, 1),
                        "capacity_hours": round(effective_weekly_hours, 1),
                        "pace_source": pace_source,
                        "deadline_warning": deadline_note,
                        "items": current_items,
                    }
                )
                week_idx += 1
                week_remaining = effective_weekly_hours
                current_items = []

            slice_hours = min(week_remaining, remaining_obj_hours)
            current_items.append(
                {
                    "skill_name": obj["skill_name"],
                    "stage_name": obj["stage_name"],
                    "hours": round(slice_hours, 1),
                    "priority_label": obj["priority_label"],
                }
            )
            week_remaining -= slice_hours
            remaining_obj_hours -= slice_hours

    if current_items:
        schedule.append(
            {
                "week": week_idx,
                "allocated_hours": round(effective_weekly_hours - week_remaining, 1),
                "capacity_hours": round(effective_weekly_hours, 1),
                "pace_source": pace_source,
                "deadline_warning": deadline_note,
                "items": current_items,
            }
        )

    return schedule
