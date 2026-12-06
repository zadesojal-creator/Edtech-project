"""Bridge delegating Gap Analysis -> Personalized Learning Path Agent."""
from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.models.entities import User
from app.models.gap_models import SkillGapAnalysis
from app.services.learning.roadmap_engine import (
    generate_or_update_learning_path,
    serialize_learning_path,
)


async def generate_and_persist_learning_path(
    db: Session,
    student: User,
    analysis: SkillGapAnalysis,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """
    Delegate to the full Personalized Learning Path Agent while returning backward-compatible
    bridge fields (`plan_id`, `modules`, `summary`) alongside the complete multi-stage roadmap.
    """
    learning_path = await generate_or_update_learning_path(
        db=db,
        student=student,
        analysis=analysis,
        trigger_event="GAP_ANALYSIS_TRIGGERED",
        http_client=http_client,
    )
    return serialize_learning_path(db, learning_path)
