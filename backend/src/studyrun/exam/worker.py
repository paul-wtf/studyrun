from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from studyrun.ai.clock import local_day_bounds
from studyrun.ai.llm import LLM
from studyrun.config import Settings
from studyrun.exam.extract import extract_blueprint, pending_blueprints
from studyrun.exam.generate import generate_task, generating_tasks, refill_stock
from studyrun.exam.grade import (
    GRADING_FAILED,
    claim_answer,
    gradable_answers,
    grade_answer,
    recover_grading,
    settle_exam,
)
from studyrun.exam.practice import recommendable_subjects
from studyrun.models.db import ExamAnswer, ExamAnswerStatus

log = logging.getLogger(__name__)

Factory = async_sessionmaker[AsyncSession]
Clock = Callable[[], datetime]
Tick = Callable[[Factory, LLM, Settings, Clock], Awaitable[None]]


async def _extract(factory: Factory, llm: LLM, blueprint_id: int, now: datetime) -> None:
    try:
        async with factory() as session:
            await extract_blueprint(session, llm, blueprint_id, now)
            await session.commit()
    except Exception:
        log.exception("could not extract blueprint %s", blueprint_id)


async def _generate(factory: Factory, llm: LLM, task_id: int, now: datetime) -> None:
    try:
        async with factory() as session:
            await generate_task(session, llm, task_id, now)
            await session.commit()
    except Exception:
        log.exception("could not generate exam task %s", task_id)


async def build_tick(factory: Factory, llm: LLM, settings: Settings, clock: Clock) -> None:
    now = clock()
    async with factory() as session:
        blueprints = await pending_blueprints(
            session, local_day_bounds(now, settings.timezone)[0], now
        )
    for blueprint_id in blueprints:
        await _extract(factory, llm, blueprint_id, clock())
    async with factory() as session:
        now = clock()
        await refill_stock(session, now, await recommendable_subjects(session, settings, now))
        await session.commit()
        tasks = await generating_tasks(session, local_day_bounds(now, settings.timezone)[0], now)
    for task_id in tasks:
        await _generate(factory, llm, task_id, clock())


async def _give_up(factory: Factory, answer_id: int) -> None:
    try:
        async with factory() as session:
            exam_id = await session.scalar(
                update(ExamAnswer)
                .where(ExamAnswer.id == answer_id, ExamAnswer.status == ExamAnswerStatus.grading)
                .values(
                    status=ExamAnswerStatus.failed,
                    error=GRADING_FAILED,
                    waiting_reason=None,
                    waiting_since=None,
                    retry_at=None,
                )
                .returning(ExamAnswer.practice_exam_id)
            )
            if exam_id is not None:
                await settle_exam(session, exam_id)
            await session.commit()
    except Exception:
        log.exception("could not mark exam answer %s as failed", answer_id)


async def _grade(
    factory: Factory, llm: LLM, settings: Settings, answer_id: int, now: datetime
) -> None:
    try:
        async with factory() as session:
            if not await claim_answer(session, answer_id):
                return
            await session.commit()
            await grade_answer(session, llm, settings, answer_id, now)
            await session.commit()
    except Exception:
        log.exception("could not grade exam answer %s", answer_id)
        await _give_up(factory, answer_id)


async def grade_tick(factory: Factory, llm: LLM, settings: Settings, clock: Clock) -> None:
    now = clock()
    async with factory() as session:
        answers = await gradable_answers(session, local_day_bounds(now, settings.timezone)[0], now)
    for answer_id in answers:
        await _grade(factory, llm, settings, answer_id, clock())


async def _recover(factory: Factory) -> bool:
    try:
        async with factory() as session:
            await recover_grading(session)
            await session.commit()
    except Exception:
        log.exception("could not hand interrupted exam gradings back to the queue")
        return False
    return True


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def _loop(
    name: str,
    tick: Callable[[], Tick],
    factory: Factory,
    llm: LLM,
    stop: asyncio.Event,
    poll_seconds: float,
    settings: Settings,
    clock: Clock,
) -> None:
    while not stop.is_set():
        try:
            await tick()(factory, llm, settings, clock)
        except Exception:
            log.exception("exam %s tick failed", name)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)


async def run_exam_workers(
    factory: Factory,
    llm: LLM,
    stop: asyncio.Event,
    *,
    build_poll_seconds: float = 30,
    grade_poll_seconds: float = 5,
    settings: Settings | None = None,
    clock: Clock = _utcnow,
) -> None:
    settings = settings or Settings()
    recovered = await _recover(factory)

    async def grade(factory: Factory, llm: LLM, settings: Settings, clock: Clock) -> None:
        nonlocal recovered
        recovered = recovered or await _recover(factory)
        if recovered:
            await grade_tick(factory, llm, settings, clock)

    await asyncio.gather(
        _loop("build", lambda: build_tick, factory, llm, stop, build_poll_seconds, settings, clock),
        _loop("grade", lambda: grade, factory, llm, stop, grade_poll_seconds, settings, clock),
    )
