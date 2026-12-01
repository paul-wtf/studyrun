import json
from datetime import UTC, date, datetime, timedelta

import pytest
from exam.blueprints import (
    JPEG,
    PNG,
    graded,
    make_answer,
    make_blueprint,
    make_generated,
    make_ready_blueprint,
    sample,
)
from sqlalchemy import select
from study.helpers import make_subject

from studyrun.deps import get_now
from studyrun.exam.grade import settle_exam
from studyrun.exam.practice import STOCK_PENDING
from studyrun.models.db import (
    ExamAnswer,
    ExamAnswerImage,
    ExamAnswerStatus,
    ExamTaskStatus,
    PracticeExam,
)
from studyrun.routes.practice import EXAM_OPEN

NOW = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 erfunden"


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(api):
    _, app = api
    clock = Clock(NOW)
    app.dependency_overrides[get_now] = clock
    return clock


@pytest.fixture
async def ready(db_session):
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    return subject, row


async def test_practising_hands_out_the_sample_without_its_solution(api, clock, ready):
    client, _ = api
    subject, _ = ready

    resp = await client.post(f"/api/subjects/{subject.id}/practice/a")

    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "id": body["id"],
        "subject_id": subject.id,
        "task_key": "a",
        "title": "Fehler korrigieren",
        "kind": "error_text",
        "source": "sample",
        "points": 4,
        "suggested_minutes": 18,
        "intro": "Korrigieren Sie die Fehler im Text.",
        "instructions": "Jede Zeile enthält höchstens zwei Fehler.",
        "material": "Der Igel lauft über die Wiese\nEr sucht nach Käfern, und Würmern.",
        "lines": [
            {"text": "Der Igel lauft über die Wiese", "errors": 2},
            {"text": "Er sucht nach Käfern, und Würmern.", "errors": 1},
        ],
        "criteria": [{"criterion": "Kriterium 1", "points": 4}],
        "alternative": {"key": "a1", "title": "Fehlertext"},
        "limits": {
            "max_pages": 10,
            "image_max_bytes": 3 * 1024 * 1024,
            "total_max_bytes": 20 * 1024 * 1024,
            "text_max_chars": 50_000,
        },
    }
    assert "expected" not in json.dumps(body)
    assert (await client.get(f"/api/exam-tasks/{body['id']}")).json() == body


async def test_a_written_task_has_no_lines(api, clock, ready):
    client, _ = api
    subject, _ = ready

    body = (await client.post(f"/api/subjects/{subject.id}/practice/b")).json()

    assert (body["kind"], body["lines"]) == ("written", None)
    assert body["alternative"] == {"key": "b1", "title": "Bericht"}


async def test_practice_errors_are_german(api, clock, db_session, ready):
    client, _ = api
    subject, row = ready
    pending = await make_subject(db_session, "Recht")
    await make_blueprint(db_session, pending)
    await make_answer(db_session, await sample(db_session, row, "a"), lines=["x", "y"])

    missing = await client.post(f"/api/subjects/{subject.id}/practice/z")
    not_ready = await client.post(f"/api/subjects/{pending.id}/practice/a")
    empty = await client.post(f"/api/subjects/{subject.id}/practice/a")

    assert (missing.status_code, missing.json()["detail"]) == (
        404,
        "Diese Aufgabe gibt es in der Musterklausur nicht.",
    )
    assert (not_ready.status_code, not_ready.json()["detail"]) == (
        409,
        "Die Musterklausur ist noch nicht ausgewertet.",
    )
    assert (empty.status_code, empty.json()["detail"]) == (409, STOCK_PENDING)


async def test_asking_for_practice_marks_the_blueprint_as_wanted_even_without_stock(
    api, clock, db_session, ready, monkeypatch
):
    client, _ = api
    subject, row = ready
    for key in ("a", "b"):
        await make_answer(db_session, await sample(db_session, row, key), text="x")
    first = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    await client.post(f"/api/practice-exams/{first['id']}/finish")
    committed = []
    real_commit = db_session.commit

    async def commit():
        committed.append(row.practice_requested_at)
        await real_commit()

    monkeypatch.setattr(db_session, "commit", commit)

    clock.now = NOW + timedelta(minutes=5)
    task = await client.post(f"/api/subjects/{subject.id}/practice/a")
    clock.now = NOW + timedelta(minutes=9)
    exam = await client.post(f"/api/subjects/{subject.id}/practice-exams")

    assert (task.status_code, exam.status_code) == (409, 409)
    assert committed == [NOW + timedelta(minutes=5), NOW + timedelta(minutes=9)]


async def test_a_typed_answer_is_queued_for_grading(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "b")

    resp = await client.post(f"/api/exam-tasks/{task.id}/answers", json={"text": "Mein Bericht."})

    assert resp.status_code == 202
    assert resp.json() == {"id": resp.json()["id"], "status": "submitted"}
    answer = await db_session.get(ExamAnswer, resp.json()["id"])
    assert (answer.text, answer.lines, answer.practice_exam_id, answer.created_at) == (
        "Mein Bericht.",
        None,
        None,
        NOW,
    )


async def test_an_error_text_is_answered_line_by_line(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "a")
    lines = ["Der Igel läuft über die Wiese.", "Er sucht nach Käfern und Würmern."]

    resp = await client.post(f"/api/exam-tasks/{task.id}/answers", json={"lines": lines})

    assert resp.status_code == 202
    assert (await db_session.get(ExamAnswer, resp.json()["id"])).lines == lines


@pytest.mark.parametrize(
    ("key", "body", "detail"),
    [
        ("a", {"lines": ["nur eine"]}, "Der Fehlertext hat 2 Zeilen, die Antwort 1."),
        ("a", {"text": "frei"}, "Einen Fehlertext beantwortest du Zeile für Zeile."),
        ("b", {"lines": ["x"]}, "Zeilen gibt es nur bei Fehlertexten."),
        ("b", {"text": "   "}, "Die Antwort ist leer."),
        ("b", {}, "Die Antwort ist leer."),
        ("b", {"text": "x" * 50_001}, "Die Antwort ist zu lang (höchstens 50.000 Zeichen)."),
    ],
)
async def test_unfit_answers_are_rejected(api, clock, db_session, ready, key, body, detail):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, key)

    resp = await client.post(f"/api/exam-tasks/{task.id}/answers", json=body)

    assert (resp.status_code, resp.json()["detail"]) == (422, detail)


async def test_photos_are_stored_in_page_order_with_their_real_type(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "b")
    files = [
        ("images", ("seite1.jpg", PNG, "image/jpeg")),
        ("images", ("seite2.jpg", JPEG, "image/jpeg")),
        ("images", ("seite3.webp", WEBP, "image/webp")),
    ]

    resp = await client.post(
        f"/api/exam-tasks/{task.id}/answers", data={"text": "Nachtrag"}, files=files
    )

    assert resp.status_code == 202
    answer_id = resp.json()["id"]
    images = (
        await db_session.scalars(
            select(ExamAnswerImage)
            .where(ExamAnswerImage.answer_id == answer_id)
            .order_by(ExamAnswerImage.position)
        )
    ).all()
    assert [(i.position, i.mime) for i in images] == [
        (1, "image/png"),
        (2, "image/jpeg"),
        (3, "image/webp"),
    ]
    assert (await db_session.get(ExamAnswer, answer_id)).text == "Nachtrag"
    page = await client.get(f"/api/exam-answers/{answer_id}/images/2")
    assert (page.status_code, page.content) == (200, JPEG)
    assert page.headers["content-type"] == "image/jpeg"
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert (await client.get(f"/api/exam-answers/{answer_id}/images/4")).status_code == 404


async def test_photos_alone_are_an_answer(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "b")

    resp = await client.post(
        f"/api/exam-tasks/{task.id}/answers", files=[("images", ("s.png", PNG, "image/png"))]
    )

    assert resp.status_code == 202
    assert (await db_session.get(ExamAnswer, resp.json()["id"])).text is None


@pytest.mark.parametrize(
    ("key", "pages", "status", "detail"),
    [
        ("b", [PNG] * 11, 422, "Höchstens 10 Seiten pro Antwort."),
        ("b", [PNG, b"GIF89a erfunden"], 422, "Seite 2 ist kein JPEG-, PNG- oder WebP-Bild."),
        ("b", [PNG + b"x" * (3 * 1024 * 1024)], 413, None),
        (
            "b",
            [PNG + b"x" * (3 * 1024 * 1024 - len(PNG))] * 7,
            413,
            "Die Seiten sind zusammen zu groß (höchstens 20 MB).",
        ),
        ("a", [PNG], 422, "Einen Fehlertext beantwortest du Zeile für Zeile."),
    ],
)
async def test_photo_limits(api, clock, db_session, ready, key, pages, status, detail):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, key)
    files = [("images", (f"s{n}.png", data, "image/png")) for n, data in enumerate(pages)]

    resp = await client.post(f"/api/exam-tasks/{task.id}/answers", files=files)

    assert resp.status_code == status
    expected = detail or "Seite 1: Die Datei ist zu groß (höchstens 3 MB)."
    assert resp.json()["detail"] == expected
    assert (await db_session.scalars(select(ExamAnswer))).all() == []


async def test_a_task_still_being_written_takes_no_answer(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await make_generated(db_session, row, "b", "b1", status=ExamTaskStatus.generating)

    resp = await client.post(f"/api/exam-tasks/{task.id}/answers", json={"text": "x"})

    assert (resp.status_code, resp.json()["detail"]) == (
        409,
        "Diese Aufgabe ist noch nicht fertig.",
    )
    assert (await client.get(f"/api/exam-tasks/{task.id}")).status_code == 404


async def test_an_answer_shows_its_state_and_after_grading_the_solution(
    api, clock, db_session, ready
):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "b")
    answer = await make_answer(
        db_session, task, text="Mein Bericht.", images=(("image/png", PNG),), created_at=NOW
    )

    waiting = (await client.get(f"/api/exam-answers/{answer.id}")).json()
    assert waiting == {
        "id": answer.id,
        "task_id": task.id,
        "practice_exam_id": None,
        "status": "submitted",
        "error": None,
        "waiting_reason": None,
        "text": "Mein Bericht.",
        "lines": None,
        "pages": 1,
        "created_at": "2026-12-01T11:00:00Z",
        "graded_at": None,
        "result": None,
        "expected": None,
    }

    answer.status = ExamAnswerStatus.graded
    answer.graded_at = NOW
    answer.result = {
        **graded(7.5, 16),
        "transcript": "Abschrift",
        "marked_errors": [{"quote": "seid", "correction": "seit", "kind": "spelling"}],
    }
    await db_session.flush()

    done = (await client.get(f"/api/exam-answers/{answer.id}")).json()
    assert done["status"] == "graded"
    assert done["expected"] == "Erwartete Lösung für Bericht."
    assert done["result"] == {
        "criteria": [{"criterion": "Kriterium 1", "max": 16, "awarded": 7.5, "comment": "ok"}],
        "points": 7.5,
        "max_points": 16,
        "marked_errors": [{"quote": "seid", "correction": "seit", "kind": "spelling"}],
        "transcript": "Abschrift",
        "feedback": "Weiter so.",
        "known_errors": None,
    }
    history = (await client.get(f"/api/exam-tasks/{task.id}/answers")).json()
    assert history == [
        {
            "id": answer.id,
            "status": "graded",
            "created_at": "2026-12-01T11:00:00Z",
            "points": 7.5,
            "max_points": 16,
        }
    ]


async def test_a_failed_grading_can_be_retried(api, clock, db_session, ready):
    client, _ = api
    _, row = ready
    task = await sample(db_session, row, "b")
    failed = await make_answer(
        db_session, task, text="x", status=ExamAnswerStatus.failed, error="Weg."
    )
    queued = await make_answer(db_session, task, text="y")

    resp = await client.post(f"/api/exam-answers/{failed.id}/retry")
    again = await client.post(f"/api/exam-answers/{queued.id}/retry")

    assert resp.status_code == 202
    assert (resp.json()["status"], resp.json()["error"]) == ("submitted", None)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Nur eine fehlgeschlagene Bewertung lässt sich wiederholen.",
    )


async def test_unknown_answers_and_tasks_are_404(api, clock):
    client, _ = api

    assert (await client.get("/api/exam-answers/999")).status_code == 404
    assert (await client.get("/api/exam-tasks/999")).status_code == 404
    resp = await client.post("/api/exam-tasks/999/answers", json={"text": "x"})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Aufgabe nicht gefunden.")


def _answers_url(exam: dict, entry: int) -> str:
    return f"/api/practice-exams/{exam['id']}/tasks/{exam['entries'][entry]['task']['id']}/answers"


async def test_a_practice_exam_runs_on_the_sample_tasks(api, clock, db_session, ready):
    client, _ = api
    subject, _ = ready

    resp = await client.post(f"/api/subjects/{subject.id}/practice-exams")

    assert resp.status_code == 201
    body = resp.json()
    assert body["deadline"] == "2026-12-01T12:30:00Z"
    assert body["answers_until"] == "2026-12-01T12:45:00Z"
    assert body["now"] == "2026-12-01T11:00:00Z"
    clock.now = NOW + timedelta(minutes=7)
    shown = (await client.get(f"/api/practice-exams/{body['id']}")).json()
    assert shown["now"] == "2026-12-01T11:07:00Z"
    assert (body["finished_at"], body["expired"], body["grading"]) == (None, False, False)
    assert (body["pass_mark"], body["points"], body["max_points"], body["passed"]) == (
        50,
        None,
        None,
        None,
    )
    assert [e["task"]["task_key"] for e in body["entries"]] == ["a", "b"]
    assert [e["task"]["source"] for e in body["entries"]] == ["sample", "sample"]
    assert [e["answer"] for e in body["entries"]] == [None, None]

    again = await client.post(f"/api/subjects/{subject.id}/practice-exams")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Für dieses Fach läuft schon eine Probeklausur.",
    )


async def test_answers_in_a_practice_exam_replace_each_other_until_the_time_is_up(
    api, clock, db_session, ready
):
    client, _ = api
    subject, _ = ready
    exam = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    url = _answers_url(exam, 1)
    photo = [("images", ("s.png", PNG, "image/png"))]

    first = await client.post(url, json={"text": "Entwurf"})
    clock.now = NOW + timedelta(minutes=90)
    typed = await client.post(url, json={"text": "zu spät"})
    typed_form = await client.post(url, files={"text": (None, "auch")})
    clock.now = NOW + timedelta(minutes=105)
    second = await client.post(url, files=photo)
    clock.now = NOW + timedelta(minutes=105, seconds=1)
    late = await client.post(url, files=photo)

    assert (first.status_code, second.status_code) == (202, 202)
    for refused in (typed, typed_form, late):
        assert (refused.status_code, refused.json()["detail"]) == (409, "Zeit abgelaufen")
    answers = (await db_session.scalars(select(ExamAnswer))).all()
    assert [(a.id, a.practice_exam_id) for a in answers] == [(second.json()["id"], exam["id"])]
    shown = (await client.get(f"/api/practice-exams/{exam['id']}")).json()
    assert shown["expired"] is True
    assert shown["entries"][1]["answer"]["id"] == second.json()["id"]
    assert shown["entries"][1]["answer"]["pages"] == 1


async def test_finishing_a_practice_exam_grades_it_against_the_pass_mark(
    api, clock, db_session, ready
):
    client, _ = api
    subject, _ = ready
    exam = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    answer = (await client.post(_answers_url(exam, 1), json={"text": "Bericht"})).json()

    clock.now = NOW + timedelta(minutes=30)
    finished = await client.post(f"/api/practice-exams/{exam['id']}/finish")

    body = finished.json()
    assert finished.status_code == 200
    assert body["finished_at"] == "2026-12-01T11:30:00Z"
    assert (body["grading"], body["points"], body["passed"]) == (True, None, None)
    assert body["entries"][0]["answer"]["status"] == "graded"
    assert body["entries"][0]["answer"]["result"]["points"] == 0
    assert body["entries"][1]["answer"]["status"] == "submitted"

    row = await db_session.get(ExamAnswer, answer["id"])
    row.status, row.result, row.graded_at = ExamAnswerStatus.graded, graded(10, 16), NOW
    await settle_exam(db_session, exam["id"])

    done = (await client.get(f"/api/practice-exams/{exam['id']}")).json()
    assert (done["grading"], done["points"], done["max_points"], done["passed"]) == (
        False,
        10,
        20,
        True,
    )
    assert done["entries"][1]["answer"]["expected"] == "Erwartete Lösung für Bericht."
    history = (await client.get(f"/api/subjects/{subject.id}/practice-exams")).json()
    assert history == [
        {
            "id": exam["id"],
            "started_at": "2026-12-01T11:00:00Z",
            "deadline": "2026-12-01T12:30:00Z",
            "finished_at": "2026-12-01T11:30:00Z",
            "points": 10,
            "max_points": 20,
            "passed": True,
        }
    ]
    assert (await client.post(f"/api/practice-exams/{exam['id']}/finish")).status_code == 200


async def test_a_task_of_a_finished_practice_exam_takes_no_more_answers(
    api, clock, db_session, ready
):
    client, _ = api
    subject, _ = ready
    exam = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    await client.post(f"/api/practice-exams/{exam['id']}/finish")

    resp = await client.post(_answers_url(exam, 1), json={"text": "nachher"})

    assert (resp.status_code, resp.json()["detail"]) == (
        409,
        "Die Probeklausur ist bereits beendet.",
    )


async def test_a_sample_stays_free_to_practise_around_the_first_practice_exam(
    api, clock, db_session, ready
):
    client, _ = api
    subject, _ = ready
    practised = (await client.post(f"/api/subjects/{subject.id}/practice/b")).json()
    before = await client.post(
        f"/api/exam-tasks/{practised['id']}/answers", json={"text": "vorher"}
    )
    exam = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    exam_task = exam["entries"][1]["task"]["id"]
    during = await client.post(
        f"/api/exam-tasks/{practised['id']}/answers", json={"text": "nebenher"}
    )
    in_exam = await client.post(_answers_url(exam, 1), json={"text": "Klausur"})
    await client.post(f"/api/practice-exams/{exam['id']}/finish")

    after = await client.post(
        f"/api/exam-tasks/{practised['id']}/answers", json={"text": "nachher"}
    )

    assert exam_task != practised["id"]
    assert [r.status_code for r in (before, during, in_exam, after)] == [202, 202, 202, 202]
    standalone = [before.json()["id"], during.json()["id"], after.json()["id"]]
    for answer_id in standalone:
        assert (await db_session.get(ExamAnswer, answer_id)).practice_exam_id is None
    history = (await client.get(f"/api/exam-tasks/{practised['id']}/answers")).json()
    assert [a["id"] for a in history] == standalone[::-1]
    shown = (await client.get(f"/api/practice-exams/{exam['id']}")).json()
    assert shown["entries"][1]["answer"]["id"] == in_exam.json()["id"]


async def test_an_exam_answer_must_belong_to_the_exam(api, clock, db_session, ready):
    client, _ = api
    subject, row = ready
    exam = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    outside = await sample(db_session, row, "b")

    stranger = await client.post(
        f"/api/practice-exams/{exam['id']}/tasks/{outside.id}/answers", json={"text": "x"}
    )
    unknown = await client.post(
        f"/api/practice-exams/999/tasks/{outside.id}/answers", json={"text": "x"}
    )

    assert (stranger.status_code, stranger.json()["detail"]) == (
        404,
        "Diese Aufgabe gehört nicht zu dieser Probeklausur.",
    )
    assert (unknown.status_code, unknown.json()["detail"]) == (
        404,
        "Probeklausur nicht gefunden.",
    )


async def test_an_open_practice_exam_gives_way_to_a_new_one_once_its_answer_time_is_over(
    api, clock, db_session, ready
):
    client, _ = api
    subject, row = ready
    old = (await client.post(f"/api/subjects/{subject.id}/practice-exams")).json()
    for key in ("a", "b"):
        await make_generated(db_session, row, key, "a1" if key == "a" else "b1")

    clock.now = NOW + timedelta(minutes=105)
    early = await client.post(f"/api/subjects/{subject.id}/practice-exams")
    clock.now = NOW + timedelta(minutes=105, seconds=1)
    new = await client.post(f"/api/subjects/{subject.id}/practice-exams")

    assert (early.status_code, early.json()["detail"]) == (409, EXAM_OPEN)
    assert new.status_code == 201
    assert new.json()["id"] != old["id"]
    stale = await db_session.get(PracticeExam, old["id"])
    assert stale.finished_at == NOW + timedelta(minutes=105, seconds=1)


async def test_practice_exams_need_a_ready_blueprint(api, clock, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")

    none = await client.post(f"/api/subjects/{subject.id}/practice-exams")
    await make_blueprint(db_session, subject)
    pending = await client.post(f"/api/subjects/{subject.id}/practice-exams")

    assert (none.status_code, none.json()["detail"]) == (
        404,
        "Für dieses Fach gibt es noch keine Musterklausur.",
    )
    assert (pending.status_code, pending.json()["detail"]) == (
        409,
        "Die Musterklausur ist noch nicht ausgewertet.",
    )
    assert (await client.get("/api/practice-exams/999")).status_code == 404


async def test_the_next_task_to_practise_comes_from_subjects_with_a_near_sitting(
    api, clock, db_session
):
    client, _ = api
    near = await make_subject(db_session, "Deutsch", sitting=date(2027, 1, 10))
    far = await make_subject(db_session, "Recht", sitting=date(2027, 9, 10))
    await make_ready_blueprint(db_session, near)
    await make_ready_blueprint(db_session, far)

    resp = await client.get("/api/practice/next")

    assert resp.status_code == 200
    assert resp.json() == [
        {
            "subject_id": near.id,
            "subject_name": "Deutsch",
            "task_key": "b",
            "task_title": "Bericht oder Vorgangsbeschreibung",
            "kind": "written",
            "points": 16,
            "never_tried": True,
            "share": None,
            "sitting": "2027-01-10",
        }
    ]
