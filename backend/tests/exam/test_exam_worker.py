import asyncio
from datetime import datetime

import pytest
from blueprints import blueprint, make_blueprint
from fakes import FakeLLM
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from study.helpers import make_subject

from studyrun.ai.llm import LLMUnavailable
from studyrun.config import Settings
from studyrun.exam import worker
from studyrun.exam.extract import WAITING_FOR_BUDGET
from studyrun.exam.worker import build_tick, run_exam_workers
from studyrun.models.db import BlueprintStatus, ExamBlueprint

NOW = datetime.fromisoformat("2026-12-01T12:00:00+01:00")


@pytest.fixture
def factory(db_session):
    return async_sessionmaker(bind=db_session.bind, expire_on_commit=False)


async def _status(session, row: ExamBlueprint) -> BlueprintStatus:
    return await session.scalar(
        select(ExamBlueprint.status)
        .where(ExamBlueprint.id == row.id)
        .execution_options(populate_existing=True)
    )


async def test_build_tick_extracts_each_pending_blueprint(db_session, factory, monkeypatch, caplog):
    names = ("Deutsch", "Recht", "Kunst", "Musik")
    subjects = [await make_subject(db_session, name) for name in names]
    rows = [await make_blueprint(db_session, subject) for subject in subjects[:3]]
    waiting = await make_blueprint(
        db_session, subjects[3], waiting_reason=WAITING_FOR_BUDGET, waiting_since=NOW
    )
    broken = rows[0].id
    real = worker.extract_blueprint

    async def flaky(session, llm, blueprint_id, now):
        if blueprint_id == broken:
            raise RuntimeError("Datenbank weg")
        await real(session, llm, blueprint_id, now)

    monkeypatch.setattr(worker, "extract_blueprint", flaky)
    llm = FakeLLM([blueprint(), LLMUnavailable("Claude hat die Anfrage abgelehnt.")])

    await build_tick(factory, llm, Settings(), NOW)

    assert [await _status(db_session, row) for row in rows] == [
        BlueprintStatus.pending,
        BlueprintStatus.ready,
        BlueprintStatus.failed,
    ]
    assert await _status(db_session, waiting) == BlueprintStatus.pending
    assert len(llm.calls) == 2
    assert sum("blueprint" in r.getMessage() for r in caplog.records if r.exc_info) == 1


async def test_building_and_grading_run_side_by_side(monkeypatch, factory):
    builds = asyncio.Event()
    grades = 0

    async def slow_build(factory, llm, settings, now):
        await builds.wait()

    async def grade(factory, llm, settings, now):
        nonlocal grades
        grades += 1
        if grades == 3:
            builds.set()

    monkeypatch.setattr(worker, "build_tick", slow_build)
    monkeypatch.setattr(worker, "grade_tick", grade)
    stop = asyncio.Event()

    task = asyncio.create_task(
        run_exam_workers(
            factory,
            FakeLLM([]),
            stop,
            build_poll_seconds=0.01,
            grade_poll_seconds=0.01,
            settings=Settings(),
            clock=lambda: NOW,
        )
    )
    await asyncio.wait_for(builds.wait(), timeout=2)
    stop.set()
    await asyncio.wait_for(task, timeout=2)
    assert grades >= 3


async def test_a_failing_tick_does_not_end_the_loop(monkeypatch, factory, caplog):
    calls = 0
    stop = asyncio.Event()

    async def flaky(*args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("Datenbank weg")
        stop.set()

    monkeypatch.setattr(worker, "build_tick", flaky)
    await asyncio.wait_for(
        run_exam_workers(
            factory,
            FakeLLM([]),
            stop,
            build_poll_seconds=0.01,
            grade_poll_seconds=0.01,
            settings=Settings(),
        ),
        timeout=2,
    )
    assert calls == 2
    assert "exam build tick failed" in caplog.text
