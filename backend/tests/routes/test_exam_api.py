from datetime import UTC, datetime

from content.pdfs import build_pdf
from exam.blueprints import blueprint, make_blueprint, make_generated, make_ready_blueprint
from sqlalchemy import select
from sqlalchemy.orm import undefer
from study.helpers import make_subject

from studyrun.deps import get_now, get_settings
from studyrun.exam.extract import WAITING_FOR_BUDGET
from studyrun.models.db import (
    BlueprintStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
)
from studyrun.routes import exam as exam_routes

NOW = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)


def _files(exam: bytes | None = None, guide: bytes | None = None) -> dict:
    files = {}
    if exam is not None:
        files["exam"] = ("klausur.pdf", exam, "application/pdf")
    if guide is not None:
        files["guide"] = ("hinweise.pdf", guide, "application/pdf")
    return files


async def _current(session, subject_id: int) -> ExamBlueprint:
    return await session.scalar(
        select(ExamBlueprint)
        .where(ExamBlueprint.subject_id == subject_id, ExamBlueprint.replaced_at.is_(None))
        .options(undefer(ExamBlueprint.exam_pdf), undefer(ExamBlueprint.guide_pdf))
        .execution_options(populate_existing=True)
    )


async def test_upload_stores_both_documents_and_waits_for_extraction(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    exam, guide = build_pdf(3), build_pdf(2)

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint", files=_files(exam, guide))

    assert resp.status_code == 202
    assert resp.json() == {
        "status": "pending",
        "error": None,
        "waiting_reason": None,
        "duration_minutes": None,
        "total_points": None,
        "estimated_criteria": False,
        "tasks": [],
        "stopped_variants": [],
    }
    row = await _current(db_session, subject.id)
    assert (row.exam_pdf, row.guide_pdf) == (exam, guide)
    assert (await client.get(f"/api/subjects/{subject.id}/blueprint")).json() == resp.json()


async def test_the_marking_guide_is_optional(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint", files=_files(build_pdf(1)))

    assert resp.status_code == 202
    assert (await _current(db_session, subject.id)).guide_pdf is None


async def test_the_sample_exam_is_required(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")

    resp = await client.post(
        f"/api/subjects/{subject.id}/blueprint", files=_files(guide=build_pdf(1))
    )

    assert resp.status_code == 422


async def test_documents_that_are_no_pdf_are_refused(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    url = f"/api/subjects/{subject.id}/blueprint"

    bad_exam = await client.post(url, files=_files(b"kein pdf"))
    bad_guide = await client.post(url, files=_files(build_pdf(1), b"kein pdf"))

    assert bad_exam.status_code == 422
    assert bad_exam.json()["detail"] == "Musterklausur: Die Datei ist kein lesbares PDF."
    assert bad_guide.status_code == 422
    assert bad_guide.json()["detail"] == "Bewertungshinweise: Die Datei ist kein lesbares PDF."
    assert await _current(db_session, subject.id) is None


async def test_large_documents_are_refused(api, db_session):
    client, app = api
    subject = await make_subject(db_session, "Deutsch")
    settings = get_settings().model_copy(update={"exam_upload_max_bytes": 1000})
    app.dependency_overrides[get_settings] = lambda: settings

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint", files=_files(build_pdf(2)))

    assert resp.status_code == 413
    assert resp.json()["detail"].startswith("Musterklausur: Die Datei ist zu groß (höchstens ")


async def test_too_many_pages_are_refused(api, db_session):
    client, app = api
    subject = await make_subject(db_session, "Deutsch")
    settings = get_settings().model_copy(update={"exam_max_pages": 4})
    app.dependency_overrides[get_settings] = lambda: settings

    url = f"/api/subjects/{subject.id}/blueprint"

    both = await client.post(url, files=_files(build_pdf(3), build_pdf(2)))
    alone = await client.post(url, files=_files(build_pdf(5)))

    assert both.status_code == 422
    assert both.json()["detail"] == (
        "Musterklausur und Bewertungshinweise haben zusammen 5 Seiten, höchstens 4 gehen."
    )
    assert alone.status_code == 422
    assert alone.json()["detail"] == "Musterklausur hat 5 Seiten, höchstens 4 gehen."


async def test_unknown_subject(api):
    client, _ = api

    upload = await client.post("/api/subjects/999/blueprint", files=_files(build_pdf(1)))
    read = await client.get("/api/subjects/999/blueprint")
    retry = await client.post("/api/subjects/999/blueprint/retry")

    assert [upload.status_code, read.status_code, retry.status_code] == [404, 404, 404]
    assert read.json()["detail"] == "Fach nicht gefunden"


async def test_no_blueprint_yet(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")

    resp = await client.get(f"/api/subjects/{subject.id}/blueprint")

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Für dieses Fach gibt es noch keine Musterklausur."


async def test_a_ready_blueprint_lists_tasks_without_their_material(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    extracted = blueprint()
    await make_blueprint(
        db_session,
        subject,
        status=BlueprintStatus.ready,
        duration_minutes=90,
        total_points=20,
        estimated_criteria=True,
        tasks=[task.model_dump(mode="json") for task in extracted.tasks],
    )

    resp = await client.get(f"/api/subjects/{subject.id}/blueprint")

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "error": None,
        "waiting_reason": None,
        "duration_minutes": 90,
        "total_points": 20.0,
        "estimated_criteria": True,
        "tasks": [
            {
                "key": "a",
                "title": "Fehler korrigieren",
                "points": 4.0,
                "kind": "error_text",
                "alternatives": [{"key": "a1", "title": "Fehlertext"}],
            },
            {
                "key": "b",
                "title": "Bericht oder Vorgangsbeschreibung",
                "points": 16.0,
                "kind": "written",
                "alternatives": [
                    {"key": "b1", "title": "Bericht"},
                    {"key": "b2", "title": "Vorgangsbeschreibung"},
                ],
            },
        ],
        "stopped_variants": [],
    }


async def test_a_new_upload_replaces_the_blueprint_and_hides_its_tasks(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    old = await make_blueprint(db_session, subject, status=BlueprintStatus.ready)
    db_session.add(
        ExamTask(
            blueprint_id=old.id,
            task_key="a",
            alternative="a1",
            source=ExamTaskSource.generated,
            payload={"instructions": "Alt"},
        )
    )
    await db_session.flush()

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint", files=_files(build_pdf(1)))

    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    current = await _current(db_session, subject.id)
    assert current.id != old.id
    await db_session.refresh(old)
    assert old.replaced_at is not None
    tasks = (await db_session.scalars(select(ExamTask))).all()
    assert [task.blueprint_id for task in tasks] == [old.id]


async def test_a_concurrent_upload_for_the_same_subject_is_a_conflict(api, db_session, monkeypatch):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    await make_blueprint(db_session, subject)

    async def raced(session, subject_id, now):
        return None

    monkeypatch.setattr(exam_routes, "_retire_current", raced)

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint", files=_files(build_pdf(1)))

    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "Für dieses Fach wird gerade schon eine Musterklausur hochgeladen."
    )
    assert (await client.get(f"/api/subjects/{subject.id}/blueprint")).status_code == 200


async def test_a_waiting_blueprint_says_why(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    await make_blueprint(db_session, subject, waiting_reason=WAITING_FOR_BUDGET)

    resp = await client.get(f"/api/subjects/{subject.id}/blueprint")

    assert resp.json()["status"] == "pending"
    assert resp.json()["waiting_reason"] == WAITING_FOR_BUDGET


async def test_retry_puts_a_failed_blueprint_back_in_line(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    row = await make_blueprint(
        db_session,
        subject,
        status=BlueprintStatus.failed,
        error="Die Aufgaben ergeben 3 Punkte.",
        waiting_reason=WAITING_FOR_BUDGET,
        waiting_since=datetime.fromisoformat("2026-12-01T12:00:00+01:00"),
    )

    resp = await client.post(f"/api/subjects/{subject.id}/blueprint/retry")

    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    assert resp.json()["error"] is None
    await db_session.refresh(row)
    assert (row.status, row.error) == (BlueprintStatus.pending, None)
    assert (row.waiting_reason, row.waiting_since) == (None, None)


async def test_retry_needs_a_failed_blueprint(api, db_session):
    client, _ = api
    subject = await make_subject(db_session, "Deutsch")
    url = f"/api/subjects/{subject.id}/blueprint/retry"

    missing = await client.post(url)
    await make_blueprint(db_session, subject)
    pending = await client.post(url)

    assert missing.status_code == 404
    assert pending.status_code == 409
    assert pending.json()["detail"] == "Nur eine fehlgeschlagene Auswertung lässt sich wiederholen."


async def test_variants_that_failed_three_times_wait_for_a_manual_retry(api, db_session):
    client, app = api
    app.dependency_overrides[get_now] = lambda: NOW
    subject = await make_subject(db_session, "Deutsch")
    row = await make_ready_blueprint(db_session, subject)
    for error in ("Erster Fehler.", "Zweiter Fehler.", "Dritter Fehler."):
        await make_generated(
            db_session, row, "b", "b2", status=ExamTaskStatus.failed, error=error, failed_at=NOW
        )
    await make_generated(
        db_session, row, "a", "a1", status=ExamTaskStatus.failed, error="Einmal.", failed_at=NOW
    )
    url = f"/api/subjects/{subject.id}/blueprint/variants/retry"

    shown = (await client.get(f"/api/subjects/{subject.id}/blueprint")).json()
    retried = await client.post(url)
    again = await client.post(url)

    assert shown["stopped_variants"] == [
        {"task_key": "b", "alternative": "b2", "error": "Dritter Fehler."}
    ]
    assert retried.status_code == 202
    assert retried.json()["stopped_variants"] == []
    failed = await db_session.scalars(
        select(ExamTask).where(ExamTask.status == ExamTaskStatus.failed)
    )
    assert failed.all() == []
    await db_session.refresh(row)
    assert row.practice_requested_at == NOW
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Keine Variante wartet auf einen neuen Versuch.",
    )
