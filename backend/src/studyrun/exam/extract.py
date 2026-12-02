from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLM, LLMBusy, LLMUnavailable, pdf_block
from studyrun.exam import prompts
from studyrun.exam.schemas import (
    Alternative,
    Blueprint,
    BlueprintInvalid,
    BlueprintTask,
    check_blueprint,
)
from studyrun.exam.waiting import BUSY_RETRY, BUSY_TOO_LONG, busy_since
from studyrun.models.db import (
    BlueprintStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    Feature,
)

log = logging.getLogger(__name__)

UNEXPECTED_ERROR = "Unerwarteter Fehler bei der Auswertung der Musterklausur."
WAITING_FOR_BUDGET = "Das Tagesbudget für die Erzeugung ist erreicht, es geht morgen weiter."
WAITING_FOR_API = "Claude ist gerade ausgelastet, die Auswertung wird gleich wiederholt."

_CURRENT_PENDING = (
    ExamBlueprint.status == BlueprintStatus.pending,
    ExamBlueprint.replaced_at.is_(None),
)


async def pending_blueprints(
    session: AsyncSession, day_start: datetime, now: datetime
) -> list[int]:
    ids = await session.scalars(
        select(ExamBlueprint.id)
        .where(
            *_CURRENT_PENDING,
            or_(
                ExamBlueprint.waiting_since.is_(None),
                ExamBlueprint.waiting_since < day_start,
                ExamBlueprint.waiting_reason == WAITING_FOR_API,
            ),
            or_(ExamBlueprint.retry_at.is_(None), ExamBlueprint.retry_at <= now),
        )
        .order_by(ExamBlueprint.id)
    )
    return list(ids)


def _document(data: bytes, title: str) -> dict[str, Any]:
    return {**pdf_block(data), "title": title}


def _task_json(task: BlueprintTask) -> dict[str, Any]:
    if task.kind == "error_text":
        return task.model_dump(mode="json")
    return task.model_dump(mode="json", exclude={"alternatives": {"__all__": {"lines", "errors"}}})


def task_payload(task: BlueprintTask, alternative: Alternative) -> dict[str, Any]:
    fields = {"instructions", "material", "expected", "criteria"}
    if task.kind == "error_text":
        fields |= {"lines", "errors"}
    return {"intro": task.instructions, **alternative.model_dump(mode="json", include=fields)}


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
        row.waiting_reason = None
        row.waiting_since = None
        row.retry_at = None
        await session.flush()


async def _wait(
    session: AsyncSession,
    blueprint_id: int,
    reason: str,
    since: datetime | None,
    retry_at: datetime | None = None,
) -> None:
    row = await _current_pending(session, blueprint_id)
    if row is not None:
        row.waiting_reason = reason
        row.waiting_since = since
        row.retry_at = retry_at
        await session.flush()


async def _busy(session: AsyncSession, blueprint_id: int, now: datetime) -> None:
    row = await _current_pending(session, blueprint_id)
    if row is None:
        return
    since = busy_since(row.waiting_reason, row.waiting_since, WAITING_FOR_API, now)
    if since is None:
        await _fail(session, blueprint_id, BUSY_TOO_LONG)
    else:
        await _wait(session, blueprint_id, WAITING_FOR_API, since, now + BUSY_RETRY)


async def store_blueprint(
    session: AsyncSession, row: ExamBlueprint, blueprint: Blueprint, *, estimated: bool
) -> None:
    row.status = BlueprintStatus.ready
    row.error = None
    row.waiting_reason = None
    row.waiting_since = None
    row.retry_at = None
    row.duration_minutes = blueprint.duration_minutes
    row.total_points = Decimal(str(round(blueprint.total_points, 1)))
    row.estimated_criteria = estimated
    row.tasks = [_task_json(task) for task in blueprint.tasks]
    for task in blueprint.tasks:
        for alternative in task.alternatives:
            if not alternative.has_material:
                continue
            session.add(
                ExamTask(
                    blueprint_id=row.id,
                    task_key=task.key,
                    alternative=alternative.key,
                    source=ExamTaskSource.sample,
                    status=ExamTaskStatus.ready,
                    payload=task_payload(task, alternative),
                )
            )
    await session.flush()


async def _request(
    session: AsyncSession, llm: LLM, blueprint_id: int, now: datetime
) -> tuple[Blueprint, bool] | None:
    documents = (
        await session.execute(
            select(ExamBlueprint.exam_pdf, ExamBlueprint.guide_pdf).where(
                ExamBlueprint.id == blueprint_id, *_CURRENT_PENDING
            )
        )
    ).one_or_none()
    if documents is None:
        return None
    exam_pdf, guide_pdf = documents
    content = [_document(exam_pdf, "Musterklausur")]
    if guide_pdf is not None:
        content.append(_document(guide_pdf, "Bewertungshinweise"))
    content.append(
        {"type": "text", "text": prompts.extraction_request(has_guide=guide_pdf is not None)}
    )
    await session.commit()
    extracted = await llm.structured(
        session=session,
        feature=Feature.exam_build,
        system=prompts.EXTRACTION_SYSTEM,
        content=content,
        schema=Blueprint,
        now=now,
    )
    return extracted, guide_pdf is None


async def extract_blueprint(
    session: AsyncSession, llm: LLM, blueprint_id: int, now: datetime
) -> None:
    try:
        requested = await _request(session, llm, blueprint_id, now)
    except BudgetExceeded:
        await _wait(session, blueprint_id, WAITING_FOR_BUDGET, now)
        return
    except LLMBusy:
        await _busy(session, blueprint_id, now)
        return
    except LLMUnavailable as error:
        await _fail(session, blueprint_id, error.reason)
        return
    except Exception:
        log.exception("could not extract blueprint %s", blueprint_id)
        await _fail(session, blueprint_id, UNEXPECTED_ERROR)
        return
    if requested is None:
        return
    extracted, without_guide = requested

    try:
        check_blueprint(extracted)
        async with session.begin_nested():
            row = await _current_pending(session, blueprint_id)
            if row is not None:
                await store_blueprint(
                    session,
                    row,
                    extracted,
                    estimated=without_guide or extracted.estimated_criteria,
                )
    except BlueprintInvalid as error:
        await _fail(session, blueprint_id, error.message_de)
    except Exception:
        log.exception("could not store blueprint %s", blueprint_id)
        await _fail(session, blueprint_id, UNEXPECTED_ERROR)
