from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLM, LLMUnavailable, pdf_block
from studyrun.exam import prompts
from studyrun.exam.schemas import (
    Alternative,
    Blueprint,
    BlueprintInvalid,
    BlueprintTask,
    check_blueprint,
)
from studyrun.models.db import BlueprintStatus, ExamBlueprint, ExamTask, ExamTaskSource, Feature

log = logging.getLogger(__name__)

UNEXPECTED_ERROR = "Unerwarteter Fehler bei der Auswertung der Musterklausur."

_CURRENT_PENDING = (
    ExamBlueprint.status == BlueprintStatus.pending,
    ExamBlueprint.replaced_at.is_(None),
)


async def pending_blueprints(session: AsyncSession) -> list[int]:
    ids = await session.scalars(
        select(ExamBlueprint.id).where(*_CURRENT_PENDING).order_by(ExamBlueprint.id)
    )
    return list(ids)


def _document(data: bytes, title: str) -> dict[str, Any]:
    return {**pdf_block(data), "title": title}


def _task_json(task: BlueprintTask) -> dict[str, Any]:
    if task.kind == "error_text":
        return task.model_dump(mode="json")
    return task.model_dump(mode="json", exclude={"alternatives": {"__all__": {"lines", "errors"}}})


def _sample_payload(task: BlueprintTask, alternative: Alternative) -> dict[str, Any]:
    fields = {"material", "expected", "criteria"}
    if task.kind == "error_text":
        fields |= {"lines", "errors"}
    return {
        "instructions": task.instructions,
        **alternative.model_dump(mode="json", include=fields),
    }


async def _current_pending(session: AsyncSession, blueprint_id: int) -> ExamBlueprint | None:
    return await session.scalar(
        select(ExamBlueprint)
        .where(ExamBlueprint.id == blueprint_id, *_CURRENT_PENDING)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _fail(session: AsyncSession, blueprint_id: int, message: str) -> None:
    row = await _current_pending(session, blueprint_id)
    if row is not None:
        row.status = BlueprintStatus.failed
        row.error = message
        await session.flush()


async def _store(
    session: AsyncSession, row: ExamBlueprint, blueprint: Blueprint, *, estimated: bool
) -> None:
    row.status = BlueprintStatus.ready
    row.error = None
    row.duration_minutes = blueprint.duration_minutes
    row.total_points = Decimal(str(round(blueprint.total_points, 1)))
    row.estimated_criteria = estimated
    row.tasks = [_task_json(task) for task in blueprint.tasks]
    for task in blueprint.tasks:
        for alternative in task.alternatives:
            session.add(
                ExamTask(
                    blueprint_id=row.id,
                    task_key=task.key,
                    alternative=alternative.key,
                    source=ExamTaskSource.sample,
                    payload=_sample_payload(task, alternative),
                )
            )
    await session.flush()


async def extract_blueprint(
    session: AsyncSession, llm: LLM, blueprint_id: int, now: datetime
) -> None:
    documents = (
        await session.execute(
            select(ExamBlueprint.exam_pdf, ExamBlueprint.guide_pdf).where(
                ExamBlueprint.id == blueprint_id, *_CURRENT_PENDING
            )
        )
    ).one_or_none()
    if documents is None:
        return
    exam_pdf, guide_pdf = documents
    content = [_document(exam_pdf, "Musterklausur")]
    if guide_pdf is not None:
        content.append(_document(guide_pdf, "Bewertungshinweise"))
    content.append(
        {"type": "text", "text": prompts.extraction_request(has_guide=guide_pdf is not None)}
    )
    try:
        extracted = check_blueprint(
            await llm.structured(
                session=session,
                feature=Feature.exam,
                system=prompts.EXTRACTION_SYSTEM,
                content=content,
                schema=Blueprint,
                now=now,
            )
        )
    except BudgetExceeded:
        return
    except LLMUnavailable as error:
        await _fail(session, blueprint_id, error.reason)
        return
    except BlueprintInvalid as error:
        await _fail(session, blueprint_id, error.message_de)
        return
    except Exception:
        log.exception("could not extract blueprint %s", blueprint_id)
        await _fail(session, blueprint_id, UNEXPECTED_ERROR)
        return

    row = await _current_pending(session, blueprint_id)
    if row is None:
        return
    await _store(
        session, row, extracted, estimated=guide_pdf is None or extracted.estimated_criteria
    )
