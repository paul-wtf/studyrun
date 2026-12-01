from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from studyrun.ai.clock import local_day_bounds
from studyrun.ai.llm import LLM
from studyrun.config import Settings
from studyrun.exam.extract import extract_blueprint, pending_blueprints

log = logging.getLogger(__name__)

Factory = async_sessionmaker[AsyncSession]
Tick = Callable[[Factory, LLM, Settings, datetime], Awaitable[None]]


async def _extract(factory: Factory, llm: LLM, blueprint_id: int, now: datetime) -> None:
    try:
        async with factory() as session:
            await extract_blueprint(session, llm, blueprint_id, now)
            await session.commit()
    except Exception:
        log.exception("could not extract blueprint %s", blueprint_id)


async def build_tick(factory: Factory, llm: LLM, settings: Settings, now: datetime) -> None:
    day_start, _ = local_day_bounds(now, settings.timezone)
    async with factory() as session:
        blueprints = await pending_blueprints(session, day_start)
    for blueprint_id in blueprints:
        await _extract(factory, llm, blueprint_id, now)


async def grade_tick(factory: Factory, llm: LLM, settings: Settings, now: datetime) -> None:
    return None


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
    clock: Callable[[], datetime],
) -> None:
    while not stop.is_set():
        try:
            await tick()(factory, llm, settings, clock())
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
    clock: Callable[[], datetime] = _utcnow,
) -> None:
    settings = settings or Settings()
    await asyncio.gather(
        _loop("build", lambda: build_tick, factory, llm, stop, build_poll_seconds, settings, clock),
        _loop("grade", lambda: grade_tick, factory, llm, stop, grade_poll_seconds, settings, clock),
    )
