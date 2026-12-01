import random
from datetime import date, datetime, timedelta

import pytest
from blueprints import (
    blueprint,
    graded,
    make_answer,
    make_blueprint,
    make_generated,
    make_ready_blueprint,
    sample,
)
from sqlalchemy import select
from study.helpers import make_subject

from studyrun.exam.extract import WAITING_FOR_BUDGET
from studyrun.exam.practice import (
    STOCK_PENDING,
    Recommendation,
    Unavailable,
    eligible_subjects,
    finish_practice_exam,
    recommendations,
    start_practice_exam,
    task_to_practise,
)
from studyrun.models.db import (
    ExamAnswer,
    ExamAnswerStatus,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    PracticeExam,
)
from studyrun.planning.planner import Plan, PlanEntry

NOW = datetime.fromisoformat("2026-12-01T12:00:00+01:00")


async def _setup(db_session, name: str = "Deutsch"):
    subject = await make_subject(db_session, name)
    row = await make_ready_blueprint(db_session, subject)
    return subject, row


async def test_the_sample_comes_first(db_session):
    _, row = await _setup(db_session)
    await make_generated(db_session, row, "b", "b1")

    task = await task_to_practise(db_session, row, "b", random.Random(1), NOW)

    assert task.id == (await sample(db_session, row, "b")).id
    assert task.handed_out_at is None


async def test_of_several_unanswered_samples_the_first_is_handed_out_every_time(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject, blueprint())
    first = await sample(db_session, row, "b", "b1")

    for seed in range(4):
        task = await task_to_practise(db_session, row, "b", random.Random(seed), NOW)
        assert task.id == first.id


async def test_after_the_sample_the_stock_hands_out_an_untried_alternative(db_session):
    _, row = await _setup(db_session)
    await make_answer(db_session, await sample(db_session, row, "b"), text="Bericht")
    b1 = await make_generated(db_session, row, "b", "b1")
    b2 = await make_generated(db_session, row, "b", "b2")

    for seed in range(5):
        task = await task_to_practise(db_session, row, "b", random.Random(seed), NOW)
        assert task.id == b2.id
    assert b2.handed_out_at == NOW
    assert b1.handed_out_at is None


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
async def test_among_tried_alternatives_the_pick_follows_the_seeded_rng(db_session, seed):
    _, row = await _setup(db_session)
    first = await make_generated(db_session, row, "b", "b2", handed_out_at=NOW)
    await make_answer(db_session, await sample(db_session, row, "b"), text="Bericht")
    await make_answer(db_session, first, text="Beschreibung")
    stock = {
        "b1": await make_generated(db_session, row, "b", "b1"),
        "b2": await make_generated(db_session, row, "b", "b2"),
    }

    task = await task_to_practise(db_session, row, "b", random.Random(seed), NOW)

    assert task.id == stock[random.Random(seed).choice(["b1", "b2"])].id


async def test_an_unanswered_task_is_handed_out_again(db_session):
    _, row = await _setup(db_session)
    await make_answer(db_session, await sample(db_session, row, "a"), lines=["x", "y"])
    await make_generated(db_session, row, "a", "a1")
    await make_generated(db_session, row, "a", "a1")

    first = await task_to_practise(db_session, row, "a", random.Random(1), NOW)
    again = await task_to_practise(db_session, row, "a", random.Random(2), NOW)

    assert again.id == first.id


async def test_the_oldest_stock_goes_first(db_session):
    _, row = await _setup(db_session)
    await make_answer(db_session, await sample(db_session, row, "a"), lines=["x", "y"])
    older = await make_generated(db_session, row, "a", "a1")
    await make_generated(db_session, row, "a", "a1")

    assert (await task_to_practise(db_session, row, "a", random.Random(1), NOW)).id == older.id


async def _empty_stock(db_session):
    _, row = await _setup(db_session)
    await make_answer(db_session, await sample(db_session, row, "a"), lines=["x", "y"])
    return row


async def test_without_stock_the_learner_is_told_a_variant_is_on_its_way(db_session):
    row = await _empty_stock(db_session)

    with pytest.raises(Unavailable) as raised:
        await task_to_practise(db_session, row, "a", random.Random(1), NOW)

    assert raised.value.message_de == STOCK_PENDING


async def test_a_waiting_variant_names_the_reason(db_session):
    row = await _empty_stock(db_session)
    await make_generated(
        db_session,
        row,
        "a",
        "a1",
        status=ExamTaskStatus.generating,
        waiting_reason=WAITING_FOR_BUDGET,
        waiting_since=NOW,
    )

    with pytest.raises(Unavailable) as raised:
        await task_to_practise(db_session, row, "a", random.Random(1), NOW)

    assert raised.value.message_de == (
        "Die nächste Variante dieser Aufgabe wartet noch. " + WAITING_FOR_BUDGET
    )


async def test_a_failed_variant_names_the_error(db_session):
    row = await _empty_stock(db_session)
    await make_generated(
        db_session, row, "a", "a1", status=ExamTaskStatus.failed, error="Zu wenig Material."
    )

    with pytest.raises(Unavailable) as raised:
        await task_to_practise(db_session, row, "a", random.Random(1), NOW)

    assert raised.value.message_de == (
        "Die nächste Variante dieser Aufgabe ließ sich nicht schreiben: Zu wenig Material."
    )


async def test_a_new_practice_exam_starts_with_the_sample_tasks(db_session):
    subject, row = await _setup(db_session)
    subject.pass_mark = 60
    await make_generated(db_session, row, "b", "b1")

    exam = await start_practice_exam(db_session, subject, row, random.Random(3), NOW)

    originals = [await sample(db_session, row, "a"), await sample(db_session, row, "b")]
    copies = [await db_session.get(ExamTask, entry["task_id"]) for entry in exam.entries]
    assert [(e["task_key"], e["alternative"]) for e in exam.entries] == [("a", "a1"), ("b", "b1")]
    for original, copy in zip(originals, copies, strict=True):
        assert copy.id != original.id
        assert (copy.task_key, copy.alternative, copy.source, copy.payload) == (
            original.task_key,
            original.alternative,
            ExamTaskSource.sample,
            original.payload,
        )
        assert (copy.handed_out_at, original.handed_out_at) == (NOW, None)
    assert (exam.started_at, exam.deadline) == (NOW, NOW + timedelta(minutes=90))
    assert (exam.subject_id, exam.blueprint_id, exam.pass_mark) == (subject.id, row.id, 60)
    assert exam.finished_at is None


@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_later_practice_exams_draw_from_stock_with_a_random_alternative(db_session, seed):
    subject, row = await _setup(db_session)
    first = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    await finish_practice_exam(db_session, first, NOW)
    a1 = await make_generated(db_session, row, "a", "a1")
    stock = {
        "b1": await make_generated(db_session, row, "b", "b1"),
        "b2": await make_generated(db_session, row, "b", "b2"),
    }

    exam = await start_practice_exam(db_session, subject, row, random.Random(seed), NOW)

    rng = random.Random(seed)
    rng.choice(["a1"])
    picked = rng.choice(["b1", "b2"])
    assert [entry["task_id"] for entry in exam.entries] == [a1.id, stock[picked].id]
    assert exam.entries[1]["alternative"] == picked
    assert (a1.handed_out_at, stock[picked].handed_out_at) == (NOW, NOW)


async def test_a_practice_exam_without_stock_for_a_task_names_it(db_session):
    subject, row = await _setup(db_session)
    first = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    await finish_practice_exam(db_session, first, NOW)
    stock = await make_generated(db_session, row, "b", "b1")

    with pytest.raises(Unavailable) as raised:
        await start_practice_exam(db_session, subject, row, random.Random(1), NOW)

    assert raised.value.message_de == f"Aufgabe „Fehler korrigieren“: {STOCK_PENDING}"
    assert stock.handed_out_at is None


async def test_finishing_scores_missing_answers_with_zero(db_session):
    subject, row = await _setup(db_session)
    exam = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    a = await db_session.get(ExamTask, exam.entries[0]["task_id"])
    written = await make_answer(db_session, a, lines=["x", "y"], practice_exam_id=exam.id)

    await finish_practice_exam(db_session, exam, NOW + timedelta(minutes=10))

    assert exam.finished_at == NOW + timedelta(minutes=10)
    answers = (
        await db_session.scalars(
            select(ExamAnswer).where(ExamAnswer.practice_exam_id == exam.id).order_by(ExamAnswer.id)
        )
    ).all()
    kept, empty = answers
    assert kept.id == written.id
    assert (empty.status, empty.text, empty.lines, empty.graded_at) == (
        ExamAnswerStatus.graded,
        None,
        None,
        NOW + timedelta(minutes=10),
    )
    assert empty.result["points"] == 0
    assert empty.result["max_points"] == 16
    assert [c["awarded"] for c in empty.result["criteria"]] == [0, 0, 0]
    assert empty.result["feedback"] == "Keine Antwort abgegeben."


async def test_finishing_twice_changes_nothing(db_session):
    subject, row = await _setup(db_session)
    exam = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    await finish_practice_exam(db_session, exam, NOW)
    await finish_practice_exam(db_session, exam, NOW + timedelta(hours=1))

    assert exam.finished_at == NOW
    count = len((await db_session.scalars(select(ExamAnswer))).all())
    assert count == 2


async def test_the_exam_copy_of_a_sample_is_never_handed_out_for_practice(db_session):
    subject, row = await _setup(db_session)
    exam = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    await make_generated(db_session, row, "b", "b1")

    while_open = await task_to_practise(db_session, row, "b", random.Random(1), NOW)
    await make_answer(db_session, while_open, text="Bericht")
    await finish_practice_exam(db_session, exam, NOW)
    stock = await task_to_practise(db_session, row, "b", random.Random(1), NOW)

    assert while_open.id == (await sample(db_session, row, "b")).id
    assert stock.source == ExamTaskSource.generated


TODAY = date(2026, 12, 1)


def test_subjects_qualify_in_their_study_window_or_eight_weeks_before_the_sitting():
    entries = [
        PlanEntry(1, "planned", date(2027, 6, 1), study_from=TODAY, study_until=date(2027, 5, 1)),
        PlanEntry(2, "registered", TODAY + timedelta(weeks=8)),
        PlanEntry(3, "registered", TODAY + timedelta(weeks=8, days=1)),
        PlanEntry(4, "planned", date(2027, 6, 1), study_from=TODAY + timedelta(days=1)),
        PlanEntry(5, "passed", TODAY + timedelta(days=3)),
        PlanEntry(6, "open"),
        PlanEntry(7, "registered", TODAY - timedelta(days=1)),
        PlanEntry(
            8, "open", date(2027, 3, 1), study_from=TODAY - timedelta(days=9), study_until=TODAY
        ),
        PlanEntry(9, "open", TODAY + timedelta(weeks=4)),
        PlanEntry(10, "needs_result", TODAY + timedelta(weeks=1)),
    ]

    assert eligible_subjects(Plan(entries, [], []), TODAY) == {
        1: date(2027, 6, 1),
        2: TODAY + timedelta(weeks=8),
        8: date(2027, 3, 1),
        9: TODAY + timedelta(weeks=4),
    }


async def test_recommendations_start_with_untried_tasks_then_the_weakest(db_session):
    first, first_row = await _setup(db_session, "Deutsch")
    second, second_row = await _setup(db_session, "Recht")
    third, _ = await _setup(db_session, "Kunst")
    unready = await make_subject(db_session, "Musik")
    await make_blueprint(db_session, unready)

    await make_answer(
        db_session,
        await sample(db_session, first_row, "a"),
        lines=["x", "y"],
        status=ExamAnswerStatus.graded,
        result=graded(1, 4),
    )

    a = await sample(db_session, second_row, "a")
    await make_answer(
        db_session, a, lines=["x"], status=ExamAnswerStatus.graded, result=graded(4, 4)
    )
    b1 = await sample(db_session, second_row, "b")
    b2 = await make_generated(db_session, second_row, "b", "b2", handed_out_at=NOW)
    shares = [
        (0, NOW - timedelta(days=4)),
        (16, NOW - timedelta(days=3)),
        (8, NOW - timedelta(days=2)),
        (0, NOW - timedelta(days=1)),
    ]
    for n, (points, at) in enumerate(shares):
        await make_answer(
            db_session,
            b1 if n % 2 else b2,
            text="t",
            status=ExamAnswerStatus.graded,
            result=graded(points, 16),
            graded_at=at,
        )

    eligible = {
        second.id: date(2027, 1, 15),
        first.id: date(2027, 1, 10),
        third.id: None,
        unready.id: date(2027, 1, 1),
    }
    result = await recommendations(db_session, eligible)

    assert result == [
        Recommendation(
            subject_id=first.id,
            subject_name="Deutsch",
            task_key="b",
            task_title="Bericht oder Vorgangsbeschreibung",
            kind="written",
            points=16,
            never_tried=True,
            share=None,
            sitting=date(2027, 1, 10),
        ),
        Recommendation(
            subject_id=second.id,
            subject_name="Recht",
            task_key="b",
            task_title="Bericht oder Vorgangsbeschreibung",
            kind="written",
            points=16,
            never_tried=False,
            share=pytest.approx(0.5),
            sitting=date(2027, 1, 15),
        ),
        Recommendation(
            subject_id=third.id,
            subject_name="Kunst",
            task_key="b",
            task_title="Bericht oder Vorgangsbeschreibung",
            kind="written",
            points=16,
            never_tried=True,
            share=None,
            sitting=None,
        ),
    ]


async def test_an_untried_alternative_keeps_a_task_new(db_session):
    subject, row = await _setup(db_session)
    await make_answer(
        db_session,
        await sample(db_session, row, "a"),
        lines=["x"],
        status=ExamAnswerStatus.graded,
        result=graded(0, 4),
    )
    await make_answer(
        db_session,
        await sample(db_session, row, "b"),
        text="t",
        status=ExamAnswerStatus.graded,
        result=graded(16, 16),
    )

    [pick] = await recommendations(db_session, {subject.id: None})

    assert (pick.task_key, pick.never_tried) == ("b", True)


async def test_answers_to_a_replaced_blueprint_do_not_count(db_session):
    subject = await make_subject(db_session, "Deutsch")
    old = await make_ready_blueprint(db_session, subject, replaced_at=NOW)
    for key in ("a", "b"):
        await make_answer(
            db_session,
            await sample(db_session, old, key),
            text="t",
            status=ExamAnswerStatus.graded,
            result=graded(0, 4),
        )
    await make_ready_blueprint(
        db_session,
        subject,
        blueprint(),
    )

    [pick] = await recommendations(db_session, {subject.id: None})

    assert (pick.task_key, pick.never_tried) == ("b", True)


async def test_a_practice_exam_entry_list_survives_reload(db_session):
    subject, row = await _setup(db_session)
    exam = await start_practice_exam(db_session, subject, row, random.Random(1), NOW)
    await db_session.flush()

    stored = await db_session.scalar(select(PracticeExam).where(PracticeExam.id == exam.id))
    assert len(stored.entries) == 2
