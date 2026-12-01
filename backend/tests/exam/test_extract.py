from datetime import datetime
from decimal import Decimal

import pytest
from blueprints import blueprint, criteria, error_task, make_blueprint, written_task
from fakes import FakeLLM
from sqlalchemy import select, update
from study.helpers import make_subject

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLMUnavailable
from studyrun.exam.extract import extract_blueprint, pending_blueprints
from studyrun.exam.schemas import Blueprint, TextLine
from studyrun.models.db import (
    BlueprintStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    Feature,
)

NOW = datetime.fromisoformat("2026-12-01T12:00:00+01:00")


async def _reloaded(session, row: ExamBlueprint) -> ExamBlueprint:
    await session.refresh(row)
    return row


async def _tasks(session) -> list[ExamTask]:
    return list((await session.scalars(select(ExamTask).order_by(ExamTask.id))).all())


async def test_extraction_stores_the_blueprint_and_the_sample_tasks(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([blueprint()])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.ready
    assert row.error is None
    assert row.duration_minutes == 90
    assert row.total_points == Decimal(20)
    assert row.estimated_criteria is False
    assert [task["key"] for task in row.tasks] == ["a", "b"]
    assert row.tasks[1]["alternatives"][1]["criteria"][1] == {
        "criterion": "Kriterium 2",
        "points": 4.5,
    }

    tasks = await _tasks(db_session)
    assert [(t.blueprint_id, t.task_key, t.alternative, t.source) for t in tasks] == [
        (row.id, "a", "a1", ExamTaskSource.sample),
        (row.id, "b", "b1", ExamTaskSource.sample),
        (row.id, "b", "b2", ExamTaskSource.sample),
    ]
    error_payload, written_payload = tasks[0].payload, tasks[1].payload
    assert error_payload["instructions"] == "Korrigieren Sie die Fehler im Text."
    assert error_payload["lines"][0] == {"text": "Der Igel lauft über die Wiese", "errors": 2}
    assert error_payload["errors"][0] == {
        "line": 1,
        "wrong": "lauft",
        "right": "läuft",
        "kind": "spelling",
    }
    assert written_payload == {
        "instructions": "Schreiben Sie einen Text nach dem Material.",
        "material": "Erfundenes Material für Bericht.",
        "expected": "Erwartete Lösung für Bericht.",
        "criteria": [
            {"criterion": "Kriterium 1", "points": 10},
            {"criterion": "Kriterium 2", "points": 4.5},
            {"criterion": "Kriterium 3", "points": 1.5},
        ],
    }
    assert all(t.handed_out_at is None for t in tasks)


async def test_the_model_reads_both_documents_as_material(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([blueprint()])

    await extract_blueprint(db_session, llm, row.id, NOW)

    [call] = llm.calls
    assert call.feature == Feature.exam
    assert call.schema is Blueprint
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
        (blueprint(tasks=[], total_points=0), "In der Musterklausur wurden keine Aufgaben"),
        (
            blueprint(tasks=[error_task(), error_task(points=16, key="a")]),
            "Zwei Aufgaben haben denselben Schlüssel.",
        ),
    ],
)
async def test_points_that_do_not_add_up_fail_the_blueprint(db_session, extracted, message):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([extracted]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error is not None and row.error.startswith(message)
    assert row.tasks == []
    assert await _tasks(db_session) == []


def _error_text(**changes) -> Blueprint:
    task = error_task()
    for field, value in changes.items():
        setattr(task.alternatives[0], field, value)
    return blueprint(tasks=[task, written_task()])


@pytest.mark.parametrize(
    ("extracted", "message"),
    [
        (_error_text(lines=[]), "Der Fehlertext in Aufgabe „Fehler korrigieren“ hat keine"),
        (
            _error_text(lines=[TextLine(text="Eine Zeile", errors=3)]),
            "Ein Fehler in Aufgabe „Fehler korrigieren“ verweist auf eine fehlende Zeile.",
        ),
        (
            _error_text(lines=[TextLine(text="Eins", errors=1), TextLine(text="Zwei", errors=2)]),
            "In Aufgabe „Fehler korrigieren“ passt die Fehlerzahl von Zeile 1 nicht",
        ),
    ],
)
async def test_an_error_text_needs_lines_that_match_its_errors(db_session, extracted, message):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([extracted]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error is not None and row.error.startswith(message)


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
    unavailable = LLMUnavailable("Die Claude-API hat mit Fehler 529 geantwortet.", retryable=True)
    llm = FakeLLM([unavailable])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error == "Die Claude-API hat mit Fehler 529 geantwortet."


async def test_an_unexpected_error_fails_with_a_general_message(db_session, caplog):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)

    await extract_blueprint(db_session, FakeLLM([RuntimeError("kaputt")]), row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.failed
    assert row.error == "Unerwarteter Fehler bei der Auswertung der Musterklausur."
    assert "blueprint" in caplog.text


async def test_an_exhausted_budget_leaves_the_blueprint_pending(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(db_session, subject)
    llm = FakeLLM([BudgetExceeded(Feature.exam, Decimal("2.1"), Decimal(2))])

    await extract_blueprint(db_session, llm, row.id, NOW)

    row = await _reloaded(db_session, row)
    assert row.status == BlueprintStatus.pending
    assert row.error is None
    assert await _tasks(db_session) == []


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


async def test_pending_blueprints_skips_replaced_and_finished_ones(db_session):
    first = await make_subject(db_session, "Deutsch")
    second = await make_subject(db_session, "Recht")
    third = await make_subject(db_session, "Englisch")
    await make_blueprint(db_session, first, replaced_at=NOW)
    current = await make_blueprint(db_session, first)
    await make_blueprint(db_session, second, status=BlueprintStatus.ready)
    other = await make_blueprint(db_session, third)

    assert await pending_blueprints(db_session) == [current.id, other.id]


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
