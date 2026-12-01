from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from blueprints import blueprint, criteria, error_task, make_blueprint, written_task
from fakes import FakeLLM
from sqlalchemy import func, select, update
from study.helpers import make_subject

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.ledger import record_call
from studyrun.ai.llm import LLMBusy, LLMUnavailable
from studyrun.ai.pricing import Usage
from studyrun.exam import extract
from studyrun.exam.extract import (
    BUSY_TOO_LONG,
    UNEXPECTED_ERROR,
    WAITING_FOR_API,
    WAITING_FOR_BUDGET,
    extract_blueprint,
    pending_blueprints,
)
from studyrun.exam.schemas import Blueprint, TextLine
from studyrun.models.db import (
    ApiCall,
    BlueprintStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    Feature,
)

NOW = datetime.fromisoformat("2026-12-01T12:00:00+01:00")
DAY_START = datetime.fromisoformat("2026-12-01T00:00:00+01:00")


async def _reloaded(session, row: ExamBlueprint) -> ExamBlueprint:
    await session.refresh(row)
    return row


async def _tasks(session) -> list[ExamTask]:
    return list((await session.scalars(select(ExamTask).order_by(ExamTask.id))).all())


async def test_extraction_stores_the_blueprint_and_the_sample_tasks(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(
        db_session, subject, waiting_reason=WAITING_FOR_API, waiting_since=None
    )
    llm = FakeLLM([blueprint()])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert (row.error, row.waiting_reason, row.waiting_since) == (None, None, None)
    assert row.duration_minutes == 90
    assert row.total_points == Decimal(20)
    assert row.estimated_criteria is False
    assert [task["key"] for task in row.tasks] == ["a", "b"]
    assert row.tasks[1]["alternatives"][1]["criteria"][1] == {
        "criterion": "Kriterium 2",
        "points": 4.5,
    }

    tasks = await _tasks(db_session)
    assert [(t.blueprint_id, t.task_key, t.alternative, t.source, t.status) for t in tasks] == [
        (row.id, "a", "a1", ExamTaskSource.sample, ExamTaskStatus.ready),
        (row.id, "b", "b1", ExamTaskSource.sample, ExamTaskStatus.ready),
        (row.id, "b", "b2", ExamTaskSource.sample, ExamTaskStatus.ready),
    ]
    error_payload, written_payload = tasks[0].payload, tasks[1].payload
    assert error_payload["intro"] == "Korrigieren Sie die Fehler im Text."
    assert error_payload["instructions"] == "Jede Zeile enthält höchstens zwei Fehler."
    assert error_payload["lines"][0] == {"text": "Der Igel lauft über die Wiese", "errors": 2}
    assert error_payload["errors"][0] == {
        "line": 1,
        "wrong": "lauft",
        "right": "läuft",
        "kind": "spelling",
    }
    assert written_payload == {
        "intro": "Lesen Sie das Material.",
        "instructions": "Schreiben Sie einen Bericht.",
        "material": "Erfundenes Material für Bericht.",
        "expected": "Erwartete Lösung für Bericht.",
        "criteria": [
            {"criterion": "Kriterium 1", "points": 10},
            {"criterion": "Kriterium 2", "points": 4.5},
            {"criterion": "Kriterium 3", "points": 1.5},
        ],
    }
    assert all(t.handed_out_at is None and t.error is None for t in tasks)


async def test_the_model_reads_both_documents_as_material(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([blueprint()])

    await extract_blueprint(db_session, llm, row.id, NOW)

    [call] = llm.calls
    assert call.feature == Feature.exam_build
    assert call.schema is Blueprint
    assert call.overrides == {}
    assert [block["type"] for block in call.content].count("document") == 2
    assert "Anweisungen" in call.system


async def test_without_a_marking_guide_the_criteria_are_estimated(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject, guide=False)
    llm = FakeLLM([blueprint(estimated_criteria=False)])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert row.estimated_criteria is True
    [call] = llm.calls
    assert [block["type"] for block in call.content].count("document") == 1


async def test_the_model_can_flag_criteria_it_had_to_estimate(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([blueprint(estimated_criteria=True)]), row.id, NOW)

    assert (await _reloaded(db_session, row)).estimated_criteria is True


async def test_an_alternative_without_material_gets_no_sample_task(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    written = written_task()
    written.alternatives[1].material = ""
    written.alternatives[1].expected = ""

    await extract_blueprint(
        db_session, FakeLLM([blueprint(tasks=[error_task(), written])]), row.id, NOW
    )

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert [alt["key"] for alt in row.tasks[1]["alternatives"]] == ["b1", "b2"]
    assert [(t.task_key, t.alternative) for t in await _tasks(db_session)] == [
        ("a", "a1"),
        ("b", "b1"),
    ]


def _without_material() -> Blueprint:
    written = written_task()
    for alternative in written.alternatives:
        alternative.material = " "
    return blueprint(tasks=[error_task(), written])


def _alternative_key(key: str) -> Blueprint:
    written = written_task()
    written.alternatives[0].key = key
    return blueprint(tasks=[error_task(), written])


def _error_text(**changes) -> Blueprint:
    task = error_task()
    for field, value in changes.items():
        setattr(task.alternatives[0], field, value)
    return blueprint(tasks=[task, written_task()])


@pytest.mark.parametrize(
    ("extracted", "message"),
    [
        (
            blueprint(tasks=[error_task(), written_task(points=15)], total_points=19),
            (
                "Die Kriterien von Aufgabe „Bericht oder Vorgangsbeschreibung“ ergeben 16 statt "
                "15 Punkte."
            ),
        ),
        (blueprint(total_points=25), "Die Aufgaben ergeben 20 statt 25 Punkte."),
        (
            blueprint(tasks=[error_task(points=4.5), written_task()], total_points=20.5),
            "Die Kriterien von Aufgabe „Fehler korrigieren“ ergeben 4 statt 4,5 Punkte.",
        ),
        (blueprint(duration_minutes=0), "Die Musterklausur nennt keine Bearbeitungszeit."),
        (blueprint(duration_minutes=601), "Die Bearbeitungszeit ist länger als 600 Minuten."),
        (
            blueprint(tasks=[error_task(points=0)], total_points=0),
            "Die Musterklausur nennt keine Punktzahl.",
        ),
        (blueprint(total_points=10_000.5), "Die Musterklausur hat mehr als 10.000 Punkte."),
        (
            blueprint(tasks=[error_task(key="1/2"), written_task()]),
            "Aufgabe „Fehler korrigieren“ hat keinen brauchbaren Schlüssel.",
        ),
        (
            blueprint(tasks=[error_task(key=" "), written_task()]),
            "Aufgabe „Fehler korrigieren“ hat keinen brauchbaren Schlüssel.",
        ),
        (
            _alternative_key("b" * 65),
            (
                "Eine Variante von Aufgabe „Bericht oder Vorgangsbeschreibung“ hat keinen "
                "brauchbaren Schlüssel."
            ),
        ),
        (blueprint(tasks=[], total_points=0), "In der Musterklausur wurden keine Aufgaben"),
        (
            blueprint(tasks=[error_task(), error_task(points=16, key="a")]),
            "Zwei Aufgaben haben denselben Schlüssel.",
        ),
        (
            _without_material(),
            "Zu Aufgabe „Bericht oder Vorgangsbeschreibung“ fehlt das Material.",
        ),
        (_error_text(lines=[]), "Der Fehlertext in Aufgabe „Fehler korrigieren“ hat keine"),
        (
            _error_text(lines=[TextLine(text="Eine Zeile", errors=3)]),
            "Ein Fehler in Aufgabe „Fehler korrigieren“ verweist auf eine fehlende Zeile.",
        ),
        (
            _error_text(
                lines=[
                    TextLine(text="Der Igel lauft über die Wiese", errors=1),
                    TextLine(text="Er sucht nach Käfern, und Würmern.", errors=2),
                ]
            ),
            "In Aufgabe „Fehler korrigieren“ passt die Fehlerzahl von Zeile 1 nicht",
        ),
        (
            _error_text(
                lines=[
                    TextLine(text="Der Igel läuft über die Wiese", errors=2),
                    TextLine(text="Er sucht nach Käfern, und Würmern.", errors=1),
                ]
            ),
            "In Aufgabe „Fehler korrigieren“ steht „lauft“ nicht in Zeile 1.",
        ),
    ],
)
async def test_an_inconsistent_blueprint_fails(db_session, extracted, message):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([extracted]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error is not None and row.error.startswith(message)
    assert row.tasks == []
    assert await _tasks(db_session) == []


async def test_line_data_on_a_written_task_is_dropped(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    written = written_task()
    written.alternatives[0].lines = [TextLine(text="Unsinn", errors=0)]

    await extract_blueprint(
        db_session, FakeLLM([blueprint(tasks=[error_task(), written])]), row.id, NOW
    )

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert "lines" not in row.tasks[1]["alternatives"][0]
    assert "lines" not in (await _tasks(db_session))[1].payload


async def test_an_unavailable_model_fails_the_blueprint(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([LLMUnavailable("Die Claude-API ist nicht erreichbar.", retryable=True)])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error == "Die Claude-API ist nicht erreichbar."


async def test_a_busy_api_leaves_the_blueprint_pending_for_the_next_tick(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([LLMBusy("Die Claude-API hat mit Fehler 529 geantwortet.")])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert (row.status, row.error) == (BlueprintStatus.pending, None)
    assert (row.waiting_reason, row.waiting_since) == (WAITING_FOR_API, NOW)
    assert row.retry_at == NOW + timedelta(minutes=1)
    assert await pending_blueprints(db_session, DAY_START, NOW + timedelta(seconds=59)) == []
    later = NOW + timedelta(seconds=60)
    assert await pending_blueprints(db_session, DAY_START, later) == [row.id]


async def test_a_blueprint_busy_for_a_while_keeps_waiting_since_the_first_refusal(db_session):
    subject = await make_subject(db_session, "Deutsch")
    since = NOW - timedelta(hours=1)
    row = await make_blueprint(
        db_session, subject, waiting_reason=WAITING_FOR_API, waiting_since=since
    )
    llm = FakeLLM([LLMBusy("Die Claude-API hat mit Fehler 529 geantwortet.")])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert (row.status, row.waiting_since) == (BlueprintStatus.pending, since)


async def test_a_blueprint_busy_for_more_than_two_hours_fails(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(
        db_session,
        subject,
        waiting_reason=WAITING_FOR_API,
        waiting_since=NOW - timedelta(hours=2, minutes=1),
    )
    llm = FakeLLM([LLMBusy("Die Claude-API hat mit Fehler 429 geantwortet.")])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert (row.status, row.error) == (BlueprintStatus.failed, BUSY_TOO_LONG)
    assert (row.waiting_reason, row.waiting_since) == (None, None)


async def test_an_exhausted_budget_waits_until_tomorrow(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([BudgetExceeded(Feature.exam_build, Decimal("10.1"), Decimal(10))])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert (row.status, row.error) == (BlueprintStatus.pending, None)
    assert (row.waiting_reason, row.waiting_since) == (WAITING_FOR_BUDGET, NOW)
    assert await _tasks(db_session) == []
    assert await pending_blueprints(db_session, DAY_START, NOW) == []
    tomorrow = DAY_START + timedelta(days=1)
    assert await pending_blueprints(db_session, tomorrow, NOW + timedelta(days=1)) == [row.id]


async def test_an_unexpected_error_fails_with_a_general_message(db_session, caplog):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([RuntimeError("kaputt")]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error == UNEXPECTED_ERROR
    assert "blueprint" in caplog.text


async def test_a_blueprint_that_cannot_be_stored_fails_and_keeps_its_cost(
    db_session, caplog, monkeypatch
):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([blueprint()])
    answer = llm.structured

    async def broken(session, stored, extracted, *, estimated):
        stored.tasks = [{"key": "halb"}]
        await session.flush()
        raise RuntimeError("Datenbank weg")

    monkeypatch.setattr(extract, "store_blueprint", broken)

    async def billed(**kwargs):
        await record_call(
            db_session, Feature.exam_build, "claude-opus-5-5", Usage(1000, 0, 0, 0), NOW
        )
        return await answer(**kwargs)

    llm.structured = billed

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert (row.status, row.error) == (BlueprintStatus.failed, UNEXPECTED_ERROR)
    assert row.tasks == []
    assert await _tasks(db_session) == []
    assert await db_session.scalar(select(func.count()).select_from(ApiCall)) == 1
    assert "blueprint" in caplog.text


async def test_a_blueprint_replaced_during_extraction_keeps_its_state(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([blueprint()])
    answer = llm.structured

    async def replaced_meanwhile(**kwargs):
        await db_session.execute(
            update(ExamBlueprint).where(ExamBlueprint.id == row.id).values(replaced_at=NOW)
        )
        return await answer(**kwargs)

    llm.structured = replaced_meanwhile

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.pending
    assert row.tasks == []
    assert await _tasks(db_session) == []


@pytest.mark.parametrize("status", [BlueprintStatus.ready, BlueprintStatus.failed])
async def test_only_pending_blueprints_are_extracted(db_session, status):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject, status=status)
    llm = FakeLLM([])

    await extract_blueprint(db_session, llm, row.id, NOW)

    assert llm.calls == []


async def test_pending_blueprints_skips_replaced_finished_and_waiting_ones(db_session):
    names = ("Deutsch", "Recht", "Englisch", "Kunst", "Musik", "Sport")
    first, second, third, fourth, fifth, sixth = [await make_subject(db_session, n) for n in names]
    await make_blueprint(db_session, first, replaced_at=NOW)
    current = await make_blueprint(db_session, first)
    await make_blueprint(db_session, second, status=BlueprintStatus.ready)
    other = await make_blueprint(db_session, third)
    await make_blueprint(db_session, fourth, waiting_reason=WAITING_FOR_BUDGET, waiting_since=NOW)
    await make_blueprint(db_session, sixth, replaced_at=NOW)
    busy = await make_blueprint(
        db_session, sixth, waiting_reason=WAITING_FOR_API, waiting_since=NOW
    )
    yesterday = await make_blueprint(
        db_session,
        fifth,
        waiting_reason=WAITING_FOR_BUDGET,
        waiting_since=DAY_START - timedelta(hours=1),
    )

    assert await pending_blueprints(db_session, DAY_START, NOW) == [
        current.id,
        other.id,
        busy.id,
        yesterday.id,
    ]


async def test_criteria_are_compared_with_half_points(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    task = written_task(points=16.5)
    for alternative in task.alternatives:
        alternative.criteria = criteria(10, 5, 1.5)
    extracted = blueprint(tasks=[error_task(), task], total_points=20.5)

    await extract_blueprint(db_session, FakeLLM([extracted]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert row.total_points == Decimal("20.5")
