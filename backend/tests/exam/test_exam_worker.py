import asyncio
from datetime import datetime

import pytest
from blueprints import (
    blueprint,
    make_answer,
    make_blueprint,
    make_ready_blueprint,
    sample,
    variant,
)
from fakes import FakeLLM
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from study.helpers import make_subject

from studyrun.ai.llm import LLMUnavailable
from studyrun.config import Settings
from studyrun.exam import worker
from studyrun.exam.extract import WAITING_FOR_BUDGET
from studyrun.exam.schemas import Blueprint, CriterionGrade, WrittenGrading, stored_task
from studyrun.exam.worker import build_tick, grade_tick, run_exam_workers
from studyrun.models.db import (
    BlueprintStatus,
    ExamAnswer,
    ExamAnswerStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
)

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
    assert sum(call.schema is Blueprint for call in llm.calls) == 2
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


async def test_build_tick_fills_the_stock_of_ready_blueprints(db_session, factory):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    specs = {t["key"]: stored_task(t) for t in row.tasks}
    llm = FakeLLM([variant(specs["a"], "a1"), variant(specs["b"], "b1"), variant(specs["b"], "b2")])

    await build_tick(factory, llm, Settings(), NOW)

    tasks = await db_session.scalars(
        select(ExamTask)
        .where(ExamTask.source == ExamTaskSource.generated)
        .order_by(ExamTask.id)
        .execution_options(populate_existing=True)
    )
    assert [(t.task_key, t.alternative, t.status) for t in tasks] == [
        ("a", "a1", ExamTaskStatus.ready),
        ("b", "b1", ExamTaskStatus.ready),
        ("b", "b2", ExamTaskStatus.ready),
    ]
    assert llm.responses == []


class _WatchingLLM(FakeLLM):
    def __init__(self, responses, session, answer_id: int) -> None:
        super().__init__(responses)
        self.session = session
        self.answer_id = answer_id
        self.seen: list[ExamAnswerStatus] = []

    async def structured(self, **kwargs):
        self.seen.append(
            await self.session.scalar(
                select(ExamAnswer.status)
                .where(ExamAnswer.id == self.answer_id)
                .execution_options(populate_existing=True)
            )
        )
        return await super().structured(**kwargs)


async def _answer_status(session, answer: ExamAnswer) -> ExamAnswerStatus:
    return await session.scalar(
        select(ExamAnswer.status)
        .where(ExamAnswer.id == answer.id)
        .execution_options(populate_existing=True)
    )


async def test_grade_tick_marks_answers_as_grading_and_grades_them(
    db_session, factory, monkeypatch, caplog
):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    task = await sample(db_session, row, "b")
    broken = await make_answer(db_session, task, text="kaputt")
    answer = await make_answer(db_session, task, text="Mein Bericht.")
    real = worker.grade_answer

    async def flaky(session, llm, settings, answer_id, now):
        if answer_id == broken.id:
            raise RuntimeError("Datenbank weg")
        await real(session, llm, settings, answer_id, now)

    monkeypatch.setattr(worker, "grade_answer", flaky)
    grading = WrittenGrading(
        criteria=[CriterionGrade(awarded=p, comment="") for p in (10, 4.5, 1.5)],
        marked_errors=[],
        transcript="",
        feedback="Gut.",
    )
    llm = _WatchingLLM([grading], db_session, answer.id)

    await grade_tick(factory, llm, Settings(), NOW)

    assert llm.seen == [ExamAnswerStatus.grading]
    assert await _answer_status(db_session, answer) == ExamAnswerStatus.graded
    assert await _answer_status(db_session, broken) == ExamAnswerStatus.failed
    assert "could not grade exam answer" in caplog.text


async def test_the_workers_pick_up_gradings_cut_off_by_a_restart(db_session, factory):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    answer = await make_answer(
        db_session, await sample(db_session, row, "b"), text="x", status=ExamAnswerStatus.grading
    )
    stop = asyncio.Event()
    stop.set()

    await asyncio.wait_for(
        run_exam_workers(factory, FakeLLM([]), stop, settings=Settings(), clock=lambda: NOW),
        timeout=2,
    )

    assert await _answer_status(db_session, answer) == ExamAnswerStatus.submitted
