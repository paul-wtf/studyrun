from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLM, LLMBusy, LLMUnavailable
from studyrun.config import Settings
from studyrun.exam import prompts
from studyrun.exam.generate import blueprint_task
from studyrun.exam.schemas import (
    BlueprintTask,
    Criterion,
    CriterionGrade,
    ErrorTextGrading,
    WrittenGrading,
)
from studyrun.exam.waiting import BUSY_RETRY, BUSY_TOO_LONG, busy_since
from studyrun.models.db import (
    ExamAnswer,
    ExamAnswerImage,
    ExamAnswerStatus,
    ExamBlueprint,
    ExamTask,
    Feature,
    PracticeExam,
)

log = logging.getLogger(__name__)

GRADING_FAILED = "Unerwarteter Fehler bei der Bewertung."
GRADING_MISMATCH = "Die Bewertung passte nicht zu den Kriterien der Aufgabe."
WAITING_FOR_API = "Claude ist gerade ausgelastet, die Bewertung wird gleich wiederholt."
WAITING_FOR_BUDGET = "Das Tagesbudget für Prüfungsbewertungen ist erreicht, es geht morgen weiter."
NO_ANSWER = "Keine Antwort abgegeben."

ERROR_TEXT_EFFORT = "low"
ERROR_TEXT_MAX_TOKENS = 8_000
# Photographed answers come back with a full transcript of every page.
WRITTEN_MAX_TOKENS = 32_000

_OPEN = (ExamAnswerStatus.submitted, ExamAnswerStatus.grading)


def _half_points(value: float, maximum: float) -> float:
    return min(max(round(value * 2) / 2, 0.0), maximum)


def _total(values: Sequence[float]) -> float:
    return round(sum(values), 1)


def _criteria(payload: dict[str, Any]) -> list[Criterion]:
    return [Criterion.model_validate(c) for c in payload["criteria"]]


def _known_errors(payload: dict[str, Any], corrected: set[int]) -> list[dict[str, Any]]:
    return [
        {**error, "corrected": number in corrected}
        for number, error in enumerate(payload.get("errors", []), start=1)
    ]


def _scored(criteria: list[Criterion], grades: Sequence[CriterionGrade]) -> dict[str, Any]:
    scored = [
        {
            "criterion": c.criterion,
            "max": c.points,
            "awarded": _half_points(g.awarded, c.points),
            "comment": g.comment,
        }
        for c, g in zip(criteria, grades, strict=True)
    ]
    return {
        "criteria": scored,
        "points": _total([_half_points(g.awarded, c.points) for c, g in zip(criteria, grades)]),
        "max_points": _total([c.points for c in criteria]),
    }


def empty_result(spec: BlueprintTask, payload: dict[str, Any]) -> dict[str, Any]:
    criteria = _criteria(payload)
    result = {
        **_scored(criteria, [CriterionGrade(awarded=0, comment="") for _ in criteria]),
        "marked_errors": [],
        "transcript": None,
        "feedback": NO_ANSWER,
    }
    if spec.kind == "error_text":
        result["known_errors"] = _known_errors(payload, set())
    return result


def _error_text_result(payload: dict[str, Any], grading: ErrorTextGrading) -> dict[str, Any]:
    corrected = {check.number for check in grading.errors if check.corrected}
    known = _known_errors(payload, corrected)
    missed = [
        {"quote": e["wrong"], "correction": e["right"], "kind": e["kind"]}
        for e in known
        if not e["corrected"]
    ]
    return {
        **_scored(_criteria(payload), grading.criteria),
        "marked_errors": missed + [m.model_dump() for m in grading.introduced],
        "transcript": None,
        "feedback": grading.feedback,
        "known_errors": known,
    }


def _written_result(
    payload: dict[str, Any], grading: WrittenGrading, *, photographed: bool
) -> dict[str, Any]:
    return {
        **_scored(_criteria(payload), grading.criteria),
        "marked_errors": [m.model_dump() for m in grading.marked_errors],
        "transcript": grading.transcript if photographed else None,
        "feedback": grading.feedback,
    }


async def recover_grading(session: AsyncSession) -> None:
    await session.execute(
        update(ExamAnswer)
        .where(ExamAnswer.status == ExamAnswerStatus.grading)
        .values(status=ExamAnswerStatus.submitted)
    )


async def gradable_answers(session: AsyncSession, day_start: datetime, now: datetime) -> list[int]:
    ids = await session.scalars(
        select(ExamAnswer.id)
        .outerjoin(PracticeExam, PracticeExam.id == ExamAnswer.practice_exam_id)
        .where(
            ExamAnswer.status == ExamAnswerStatus.submitted,
            or_(ExamAnswer.practice_exam_id.is_(None), PracticeExam.finished_at.is_not(None)),
            or_(
                ExamAnswer.waiting_since.is_(None),
                ExamAnswer.waiting_since < day_start,
                ExamAnswer.waiting_reason == WAITING_FOR_API,
            ),
            or_(ExamAnswer.retry_at.is_(None), ExamAnswer.retry_at <= now),
        )
        .order_by(ExamAnswer.id)
    )
    return list(ids)


async def claim_answer(session: AsyncSession, answer_id: int) -> bool:
    answer = await session.scalar(
        select(ExamAnswer)
        .where(ExamAnswer.id == answer_id, ExamAnswer.status == ExamAnswerStatus.submitted)
        .with_for_update()
    )
    if answer is None:
        return False
    answer.status = ExamAnswerStatus.grading
    await session.flush()
    return True


async def _images(session: AsyncSession, answer_id: int) -> list[tuple[str, bytes]]:
    rows = await session.scalars(
        select(ExamAnswerImage)
        .where(ExamAnswerImage.answer_id == answer_id)
        .order_by(ExamAnswerImage.position)
        .options(undefer(ExamAnswerImage.data))
    )
    return [(row.mime, row.data) for row in rows]


async def _grade(
    session: AsyncSession,
    llm: LLM,
    settings: Settings,
    answer: ExamAnswer,
    spec: BlueprintTask,
    payload: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    if spec.kind == "error_text":
        await session.commit()
        grading = await llm.structured(
            session=session,
            feature=Feature.exam,
            system=prompts.ERROR_TEXT_GRADING_SYSTEM,
            content=prompts.error_text_grading_request(
                spec.title, spec.points, payload, answer.lines or []
            ),
            schema=ErrorTextGrading,
            now=now,
            model=settings.model_verify,
            effort=ERROR_TEXT_EFFORT,
            max_tokens=ERROR_TEXT_MAX_TOKENS,
        )
        if len(grading.criteria) != len(payload["criteria"]):
            raise _Mismatch
        return _error_text_result(payload, grading)
    images = await _images(session, answer.id)
    await session.commit()
    written = await llm.structured(
        session=session,
        feature=Feature.exam,
        system=prompts.WRITTEN_GRADING_SYSTEM,
        content=prompts.written_grading_request(
            spec.title, spec.points, payload, answer.text, images
        ),
        schema=WrittenGrading,
        now=now,
        max_tokens=WRITTEN_MAX_TOKENS,
    )
    if len(written.criteria) != len(payload["criteria"]):
        raise _Mismatch
    return _written_result(payload, written, photographed=bool(images))


class _Mismatch(Exception):
    pass


def _finish(answer: ExamAnswer, status: ExamAnswerStatus, error: str | None) -> None:
    answer.status = status
    answer.error = error
    answer.waiting_reason = None
    answer.waiting_since = None
    answer.retry_at = None


async def grade_answer(
    session: AsyncSession, llm: LLM, settings: Settings, answer_id: int, now: datetime
) -> None:
    loaded = (
        await session.execute(
            select(ExamAnswer, ExamTask, ExamBlueprint)
            .join(ExamTask, ExamTask.id == ExamAnswer.task_id)
            .join(ExamBlueprint, ExamBlueprint.id == ExamTask.blueprint_id)
            .where(ExamAnswer.id == answer_id, ExamAnswer.status.in_(_OPEN))
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if loaded is None:
        return
    answer, task, blueprint = loaded
    exam_id = answer.practice_exam_id
    try:
        spec = blueprint_task(blueprint, task.task_key)
        if spec is None:
            raise LookupError(task.task_key)
        result = await _grade(session, llm, settings, answer, spec, task.payload, now)
    except BudgetExceeded:
        answer.status = ExamAnswerStatus.submitted
        answer.waiting_reason = WAITING_FOR_BUDGET
        answer.waiting_since = now
        answer.retry_at = None
        await session.flush()
        return
    except LLMBusy:
        since = busy_since(answer.waiting_reason, answer.waiting_since, WAITING_FOR_API, now)
        if since is not None:
            answer.status = ExamAnswerStatus.submitted
            answer.waiting_reason = WAITING_FOR_API
            answer.waiting_since = since
            answer.retry_at = now + BUSY_RETRY
            await session.flush()
            return
        outcome: tuple[str | None, dict[str, Any] | None] = (BUSY_TOO_LONG, None)
    except LLMUnavailable as error:
        outcome = (error.reason, None)
    except _Mismatch:
        outcome = (GRADING_MISMATCH, None)
    except Exception:
        log.exception("could not grade exam answer %s", answer_id)
        outcome = (GRADING_FAILED, None)
    else:
        outcome = (None, result)

    try:
        async with session.begin_nested():
            _apply(answer, *outcome, now)
            await session.flush()
            if exam_id is not None:
                await settle_exam(session, exam_id)
    except Exception:
        log.exception("could not store the grading of exam answer %s", answer_id)
        async with session.begin_nested():
            _apply(answer, GRADING_FAILED, None, now)
            await session.flush()
        if exam_id is not None:
            try:
                async with session.begin_nested():
                    await settle_exam(session, exam_id)
            except Exception:
                log.exception("could not settle practice exam %s", exam_id)


def _apply(
    answer: ExamAnswer, error: str | None, result: dict[str, Any] | None, now: datetime
) -> None:
    if result is None:
        _finish(answer, ExamAnswerStatus.failed, error)
        return
    _finish(answer, ExamAnswerStatus.graded, None)
    answer.result = result
    answer.graded_at = now


def _decimal(value: float) -> Decimal:
    return Decimal(str(round(value, 1)))


async def settle_exam(session: AsyncSession, exam_id: int) -> None:
    exam = await session.scalar(
        select(PracticeExam)
        .where(PracticeExam.id == exam_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if exam is None or exam.finished_at is None:
        return
    answers = {
        a.task_id: a
        for a in await session.scalars(
            select(ExamAnswer)
            .where(ExamAnswer.practice_exam_id == exam_id)
            .execution_options(populate_existing=True)
        )
    }
    entries = [answers.get(entry["task_id"]) for entry in exam.entries]
    if not entries or any(a is None or a.status in _OPEN for a in entries):
        exam.points = exam.max_points = exam.passed = None
        await session.flush()
        return
    blueprint = await session.get(ExamBlueprint, exam.blueprint_id)
    assert blueprint is not None
    specs = [blueprint_task(blueprint, entry["task_key"]) for entry in exam.entries]
    max_points = _total([spec.points for spec in specs if spec is not None])
    points = _total([a.result["points"] for a in entries if a is not None and a.result is not None])
    exam.points = _decimal(points)
    exam.max_points = _decimal(max_points)
    failed = any(a is not None and a.status == ExamAnswerStatus.failed for a in entries)
    exam.passed = None if failed else points * 100 >= exam.pass_mark * max_points
    await session.flush()
