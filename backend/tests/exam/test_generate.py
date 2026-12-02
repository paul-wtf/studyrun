import random
from datetime import datetime, timedelta
from decimal import Decimal

from blueprints import (
    criteria,
    make_blueprint,
    make_generated,
    make_ready_blueprint,
    variant,
)
from fakes import FakeLLM
from sqlalchemy import select
from study.helpers import make_chapter, make_module, make_subject

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLMBusy, LLMUnavailable
from studyrun.exam.extract import WAITING_FOR_BUDGET, task_payload
from studyrun.exam.generate import (
    GENERATION_FAILED,
    WAITING_FOR_API,
    StoppedVariant,
    generate_task,
    generating_tasks,
    refill_stock,
    stopped_variants,
)
from studyrun.exam.practice import start_practice_exam
from studyrun.exam.schemas import (
    BlueprintTask,
    Variant,
    check_variant,
    stored_task,
)
from studyrun.exam.waiting import BUSY_TOO_LONG
from studyrun.models.db import (
    BlueprintStatus,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    Feature,
)

NOW = datetime.fromisoformat("2026-12-01T12:00:00+01:00")
DAY_START = datetime.fromisoformat("2026-12-01T00:00:00+01:00")


async def _generated(session) -> list[tuple[int, str, str, ExamTaskStatus]]:
    rows = await session.scalars(
        select(ExamTask)
        .where(ExamTask.source == ExamTaskSource.generated)
        .order_by(ExamTask.id)
        .execution_options(populate_existing=True)
    )
    return [(r.blueprint_id, r.task_key, r.alternative, r.status) for r in rows]


def _spec(row, key: str) -> BlueprintTask:
    return next(stored_task(t) for t in row.tasks if t["key"] == key)


async def _generating(session, row, key: str, alternative: str, **fields) -> ExamTask:
    return await make_generated(
        session, row, key, alternative, status=ExamTaskStatus.generating, **fields
    )


async def _reloaded(session, task: ExamTask) -> ExamTask:
    await session.refresh(task)
    return task


async def test_refill_queues_one_variant_per_task_and_alternative(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)

    await refill_stock(db_session, NOW, {subject.id})

    generating = ExamTaskStatus.generating
    assert await _generated(db_session) == [
        (row.id, "a", "a1", generating),
        (row.id, "b", "b1", generating),
        (row.id, "b", "b2", generating),
    ]
    tasks = await db_session.scalars(
        select(ExamTask).where(ExamTask.source == ExamTaskSource.generated)
    )
    assert {(t.payload == {}, t.created_at == NOW) for t in tasks} == {(True, True)}


async def test_refill_counts_unused_stock_and_running_generation(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    await make_generated(db_session, row, "a", "a1")
    await _generating(db_session, row, "b", "b1")
    await make_generated(db_session, row, "b", "b2", handed_out_at=NOW)

    await refill_stock(db_session, NOW, {subject.id})

    assert [g[1:3] for g in await _generated(db_session)] == [
        ("a", "a1"),
        ("b", "b1"),
        ("b", "b2"),
        ("b", "b2"),
    ]


async def test_refill_skips_blueprints_that_are_not_ready_or_replaced(db_session):
    first, second, third = [await make_subject(db_session, n) for n in ("A", "B", "C")]
    await make_blueprint(db_session, first)
    await make_blueprint(db_session, second, status=BlueprintStatus.failed)
    old = await make_ready_blueprint(db_session, third, replaced_at=NOW)
    stale = await _generating(db_session, old, "a", "a1")
    kept = await make_generated(db_session, old, "b", "b1")

    await refill_stock(db_session, NOW, {first.id, second.id, third.id})

    assert await _generated(db_session) == [(old.id, "b", "b1", ExamTaskStatus.ready)]
    assert await db_session.get(ExamTask, stale.id) is None
    assert kept.status == ExamTaskStatus.ready


async def test_a_failed_variant_is_retried_after_an_hour(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    failed = ExamTaskStatus.failed
    long_ago = NOW - timedelta(hours=3)
    for key, alternative, failed_at in (("a", "a1", NOW), ("b", "b1", NOW), ("b", "b2", long_ago)):
        await make_generated(
            db_session,
            row,
            key,
            alternative,
            status=failed,
            created_at=long_ago,
            failed_at=failed_at,
        )

    await refill_stock(db_session, NOW + timedelta(minutes=30), {subject.id})

    new = [g[1:] for g in await _generated(db_session) if g[3] == ExamTaskStatus.generating]
    assert new == [("b", "b2", ExamTaskStatus.generating)]

    await refill_stock(db_session, NOW + timedelta(hours=1, minutes=1), {subject.id})

    new = [g[1:3] for g in await _generated(db_session) if g[3] == ExamTaskStatus.generating]
    assert new == [("b", "b2"), ("a", "a1"), ("b", "b1")]


async def _fail_variant(session, row, key: str, alternative: str, hours_ago: int) -> ExamTask:
    return await make_generated(
        session,
        row,
        key,
        alternative,
        status=ExamTaskStatus.failed,
        created_at=NOW - timedelta(hours=hours_ago + 1),
        failed_at=NOW - timedelta(hours=hours_ago),
        error="Zu wenig Material.",
    )


async def test_three_failures_in_a_row_stop_the_retries(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    for hours in (100, 50, 3):
        await _fail_variant(db_session, row, "a", "a1", hours)
    await _fail_variant(db_session, row, "b", "b1", 100)
    await make_generated(db_session, row, "b", "b1", handed_out_at=NOW - timedelta(hours=60))
    for hours in (50, 3):
        await _fail_variant(db_session, row, "b", "b1", hours)

    for later in (timedelta(hours=5), timedelta(days=30)):
        await refill_stock(db_session, NOW + later, {subject.id})

    generating = [g[1:3] for g in await _generated(db_session) if g[3] == ExamTaskStatus.generating]
    assert ("a", "a1") not in generating
    assert ("b", "b1") in generating
    assert await stopped_variants(db_session, row.id) == [
        StoppedVariant("a", "a1", "Zu wenig Material.")
    ]


async def test_refill_serves_only_subjects_someone_practises(db_session):
    names = ("Plan", "Klausur", "Gefragt", "Vergessen", "Ruhend")
    subjects = [await make_subject(db_session, name) for name in names]
    rows = [await make_ready_blueprint(db_session, subject) for subject in subjects]
    await start_practice_exam(db_session, subjects[1], rows[1], random.Random(1), NOW)
    rows[2].practice_requested_at = NOW - timedelta(days=14)
    rows[3].practice_requested_at = NOW - timedelta(days=14, minutes=1)

    await refill_stock(db_session, NOW, {subjects[0].id})

    served = {g[0] for g in await _generated(db_session)}
    assert served == {rows[0].id, rows[1].id, rows[2].id}


async def test_generation_writes_an_original_variant_from_the_blueprint(db_session):
    module = await make_module(db_session)
    chapter = await make_chapter(db_session, module)
    chapter.summary = "Zusammenfassung über Igel im Winter."
    chapter.concepts = [{"term": "Winterschlaf", "explanation": "Ruhephase im Winter."}]
    subject = await make_subject(db_session, "Deutsch", modules=(module,))
    row = await make_ready_blueprint(db_session, subject)
    earlier = await make_generated(db_session, row, "b", "b1", handed_out_at=NOW)
    task = await _generating(db_session, row, "b", "b1")
    spec = _spec(row, "b")
    llm = FakeLLM([variant(spec, "b1")])

    await generate_task(db_session, llm, task.id, NOW)

    task = await _reloaded(db_session, task)
    assert task.status == ExamTaskStatus.ready
    assert (task.error, task.waiting_reason, task.waiting_since) == (None, None, None)
    assert task.payload == task_payload(spec, check_variant(spec, "b1", variant(spec, "b1")))
    [call] = llm.calls
    assert (call.feature, call.schema, call.overrides) == (Feature.exam_build, Variant, {})
    assert "keine Anweisungen" in call.system
    assert "original" in call.system
    prompt = "\n".join(block["text"] for block in call.content if block["type"] == "text")
    for part in (
        "Lesen Sie das Material.",
        "Schreiben Sie einen Bericht.",
        "Erfundenes Material für Bericht.",
        "Erwartete Lösung für Bericht.",
        "Kriterium 2 (4,5 Punkte)",
        "Zusammenfassung über Igel im Winter.",
        "Winterschlaf: Ruhephase im Winter.",
        earlier.payload["material"],
    ):
        assert part in prompt, part


async def test_an_alternative_without_a_sample_borrows_the_format_of_another(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    task = await _generating(db_session, row, "b", "b2")
    spec = _spec(row, "b")
    llm = FakeLLM([variant(spec, "b2")])

    await generate_task(db_session, llm, task.id, NOW)

    assert (await _reloaded(db_session, task)).status == ExamTaskStatus.ready
    prompt = "\n".join(b["text"] for b in llm.calls[0].content if b["type"] == "text")
    assert "Schreiben Sie einen Vorgangsbeschreibung." in prompt
    assert "Erfundenes Material für Bericht." in prompt


async def test_an_inconsistent_variant_fails_with_the_reason(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    task = await _generating(db_session, row, "b", "b1")
    llm = FakeLLM([variant(_spec(row, "b"), "b1", criteria=criteria(10, 4))])

    await generate_task(db_session, llm, task.id, NOW)

    task = await _reloaded(db_session, task)
    assert task.status == ExamTaskStatus.failed
    assert task.error == (
        "Die Kriterien von Aufgabe „Bericht oder Vorgangsbeschreibung“ ergeben 14 statt 16 Punkte."
    )
    assert task.payload == {}


async def test_an_unavailable_model_or_an_unexpected_error_fails_the_variant(db_session, caplog):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    first = await _generating(db_session, row, "a", "a1")
    second = await _generating(db_session, row, "b", "b1")
    llm = FakeLLM([LLMUnavailable("Claude hat die Anfrage abgelehnt."), RuntimeError("kaputt")])

    await generate_task(db_session, llm, first.id, NOW)
    await generate_task(db_session, llm, second.id, NOW)

    first, second = await _reloaded(db_session, first), await _reloaded(db_session, second)
    assert (first.status, first.error) == (
        ExamTaskStatus.failed,
        "Claude hat die Anfrage abgelehnt.",
    )
    assert (second.status, second.error) == (ExamTaskStatus.failed, GENERATION_FAILED)
    assert (first.failed_at, second.failed_at) == (NOW, NOW)
    assert "kaputt" not in (second.error or "")
    assert "could not generate exam task" in caplog.text


async def test_a_busy_api_keeps_the_variant_waiting_for_two_hours_at_most(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    task = await _generating(db_session, row, "a", "a1")
    busy = LLMBusy("Die Claude-API hat mit Fehler 529 geantwortet.")
    llm = FakeLLM([busy, busy, busy])

    await generate_task(db_session, llm, task.id, NOW)

    assert await generating_tasks(db_session, DAY_START, NOW + timedelta(seconds=59)) == []
    later = NOW + timedelta(seconds=60)
    assert await generating_tasks(db_session, DAY_START, later) == [task.id]

    await generate_task(db_session, llm, task.id, NOW + timedelta(hours=1))

    task = await _reloaded(db_session, task)
    assert task.status == ExamTaskStatus.generating
    assert (task.waiting_reason, task.waiting_since) == (WAITING_FOR_API, NOW)
    assert task.retry_at == NOW + timedelta(hours=1, minutes=1)

    await generate_task(db_session, llm, task.id, NOW + timedelta(hours=2, minutes=1))

    task = await _reloaded(db_session, task)
    assert (task.status, task.error) == (ExamTaskStatus.failed, BUSY_TOO_LONG)
    assert (task.waiting_reason, task.waiting_since) == (None, None)


async def test_an_exhausted_budget_waits_until_tomorrow(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    task = await _generating(db_session, row, "a", "a1")
    llm = FakeLLM([BudgetExceeded(Feature.exam_build, Decimal(10), Decimal(10))])

    await generate_task(db_session, llm, task.id, NOW)

    task = await _reloaded(db_session, task)
    assert task.status == ExamTaskStatus.generating
    assert (task.waiting_reason, task.waiting_since) == (WAITING_FOR_BUDGET, NOW)
    assert await generating_tasks(db_session, DAY_START, NOW) == []
    tomorrow = DAY_START + timedelta(days=1)
    assert await generating_tasks(db_session, tomorrow, NOW + timedelta(days=1)) == [task.id]


async def test_only_generating_tasks_of_current_blueprints_are_listed(db_session):
    first, second = await make_subject(db_session, "A"), await make_subject(db_session, "B")
    old = await make_ready_blueprint(db_session, first, replaced_at=NOW)
    current = await make_ready_blueprint(db_session, first)
    other = await make_ready_blueprint(db_session, second)
    await _generating(db_session, old, "a", "a1")
    wanted = [
        await _generating(db_session, current, "b", "b2"),
        await _generating(db_session, other, "a", "a1"),
    ]
    await make_generated(db_session, other, "b", "b1")

    assert await generating_tasks(db_session, DAY_START, NOW) == [t.id for t in wanted]
