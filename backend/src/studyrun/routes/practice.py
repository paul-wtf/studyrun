from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer
from starlette.datastructures import UploadFile

from studyrun.config import Settings
from studyrun.exam.generate import blueprint_task
from studyrun.exam.grade import settle_exam
from studyrun.exam.practice import (
    ANSWER_GRACE,
    Unavailable,
    finish_practice_exam,
    recommendable_subjects,
    recommendations,
    start_practice_exam,
    task_to_practise,
)
from studyrun.exam.schemas import BlueprintTask, ErrorKind, MarkKind, TaskKind
from studyrun.models.db import (
    BlueprintStatus,
    ExamAnswer,
    ExamAnswerImage,
    ExamAnswerStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    PracticeExam,
)
from studyrun.routes.exam import AlternativeOut, _current
from studyrun.routes.modules import Session
from studyrun.routes.runs import AppSettings, Now
from studyrun.routes.subjects import _get_subject

router = APIRouter()

TEXT_MAX_CHARS = 50_000
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}

NOT_READY = "Die Musterklausur ist noch nicht ausgewertet."
TASK_NOT_FOUND = "Aufgabe nicht gefunden."
LINE_BY_LINE = "Einen Fehlertext beantwortest du Zeile für Zeile."
EXAM_OPEN = "Für dieses Fach läuft schon eine Probeklausur."


class CriterionOut(BaseModel):
    criterion: str
    points: float


class TextLineOut(BaseModel):
    text: str
    errors: int


class AnswerLimitsOut(BaseModel):
    max_pages: int
    image_max_bytes: int
    total_max_bytes: int
    text_max_chars: int


class PracticeTaskOut(BaseModel):
    id: int
    subject_id: int
    task_key: str
    title: str
    kind: TaskKind
    source: ExamTaskSource
    points: float
    suggested_minutes: int
    intro: str
    instructions: str
    material: str
    lines: list[TextLineOut] | None
    criteria: list[CriterionOut]
    alternative: AlternativeOut
    limits: AnswerLimitsOut


class ExamAnswerIn(BaseModel):
    text: str | None = None
    lines: list[str] | None = None


class AnswerCreatedOut(BaseModel):
    id: int
    status: ExamAnswerStatus


class ResultCriterionOut(BaseModel):
    criterion: str
    max: float
    awarded: float
    comment: str


class MarkedErrorOut(BaseModel):
    quote: str
    correction: str
    kind: MarkKind


class KnownErrorOut(BaseModel):
    line: int
    wrong: str
    right: str
    kind: ErrorKind
    corrected: bool


class ResultOut(BaseModel):
    criteria: list[ResultCriterionOut]
    points: float
    max_points: float
    marked_errors: list[MarkedErrorOut]
    transcript: str | None
    feedback: str
    known_errors: list[KnownErrorOut] | None = None


class AnswerOut(BaseModel):
    id: int
    task_id: int
    practice_exam_id: int | None
    status: ExamAnswerStatus
    error: str | None
    waiting_reason: str | None
    text: str | None
    lines: list[str] | None
    pages: int
    created_at: datetime
    graded_at: datetime | None
    result: ResultOut | None
    expected: str | None


class AnswerSummaryOut(BaseModel):
    id: int
    status: ExamAnswerStatus
    created_at: datetime
    points: float | None
    max_points: float | None


class PracticeExamEntryOut(BaseModel):
    task: PracticeTaskOut
    answer: AnswerOut | None


class PracticeExamOut(BaseModel):
    id: int
    subject_id: int
    started_at: datetime
    deadline: datetime
    answers_until: datetime
    finished_at: datetime | None
    now: datetime
    expired: bool
    grading: bool
    pass_mark: int
    points: float | None
    max_points: float | None
    passed: bool | None
    entries: list[PracticeExamEntryOut]


class PracticeExamSummaryOut(BaseModel):
    id: int
    started_at: datetime
    deadline: datetime
    finished_at: datetime | None
    points: float | None
    max_points: float | None
    passed: bool | None


class PracticeNextOut(BaseModel):
    subject_id: int
    subject_name: str
    task_key: str
    task_title: str
    kind: TaskKind
    points: float
    never_tried: bool
    share: float | None
    sitting: date | None


def _spec(blueprint: ExamBlueprint, task: ExamTask) -> BlueprintTask:
    spec = blueprint_task(blueprint, task.task_key)
    assert spec is not None
    return spec


def _task_out(task: ExamTask, blueprint: ExamBlueprint, settings: Settings) -> PracticeTaskOut:
    spec = _spec(blueprint, task)
    alternative = next(alt for alt in spec.alternatives if alt.key == task.alternative)
    payload = task.payload
    total = float(blueprint.total_points or spec.points)
    return PracticeTaskOut(
        id=task.id,
        subject_id=blueprint.subject_id,
        task_key=task.task_key,
        title=spec.title,
        kind=spec.kind,
        source=task.source,
        points=spec.points,
        suggested_minutes=round((blueprint.duration_minutes or 0) * spec.points / total),
        intro=payload["intro"],
        instructions=payload["instructions"],
        material=payload["material"],
        lines=(
            [TextLineOut.model_validate(line) for line in payload["lines"]]
            if spec.kind == "error_text"
            else None
        ),
        criteria=[CriterionOut.model_validate(c) for c in payload["criteria"]],
        alternative=AlternativeOut(key=alternative.key, title=alternative.title),
        limits=AnswerLimitsOut(
            max_pages=settings.answer_max_pages,
            image_max_bytes=settings.answer_image_max_bytes,
            total_max_bytes=settings.answer_total_max_bytes,
            text_max_chars=TEXT_MAX_CHARS,
        ),
    )


def _answer_out(answer: ExamAnswer, task: ExamTask, pages: int) -> AnswerOut:
    graded = answer.status == ExamAnswerStatus.graded and answer.result is not None
    return AnswerOut(
        id=answer.id,
        task_id=answer.task_id,
        practice_exam_id=answer.practice_exam_id,
        status=answer.status,
        error=answer.error,
        waiting_reason=answer.waiting_reason if answer.status in _OPEN else None,
        text=answer.text,
        lines=answer.lines,
        pages=pages,
        created_at=answer.created_at,
        graded_at=answer.graded_at,
        result=ResultOut.model_validate(answer.result) if graded else None,
        expected=task.payload["expected"] if graded else None,
    )


_OPEN = (ExamAnswerStatus.submitted, ExamAnswerStatus.grading)


async def _pages(session: AsyncSession, answer_ids: Sequence[int]) -> dict[int, int]:
    if not answer_ids:
        return {}
    rows = await session.execute(
        select(ExamAnswerImage.answer_id, func.count())
        .where(ExamAnswerImage.answer_id.in_(answer_ids))
        .group_by(ExamAnswerImage.answer_id)
    )
    return {answer_id: count for answer_id, count in rows}


async def _ready_blueprint(session: AsyncSession, subject_id: int) -> ExamBlueprint:
    blueprint = await _current(session, subject_id)
    if blueprint.status != BlueprintStatus.ready:
        raise HTTPException(409, NOT_READY)
    return blueprint


async def _task(session: AsyncSession, task_id: int) -> tuple[ExamTask, ExamBlueprint]:
    row = (
        await session.execute(
            select(ExamTask, ExamBlueprint)
            .join(ExamBlueprint, ExamBlueprint.id == ExamTask.blueprint_id)
            .where(ExamTask.id == task_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, TASK_NOT_FOUND)
    return row[0], row[1]


def _rng(now: datetime) -> random.Random:
    return random.Random(int(now.timestamp()))


@router.post("/subjects/{subject_id}/practice/{task_key}")
async def practise_task(
    subject_id: int, task_key: str, session: Session, settings: AppSettings, now: Now
) -> PracticeTaskOut:
    blueprint = await _ready_blueprint(session, subject_id)
    if blueprint_task(blueprint, task_key) is None:
        raise HTTPException(404, "Diese Aufgabe gibt es in der Musterklausur nicht.")
    blueprint.practice_requested_at = now
    try:
        task = await task_to_practise(session, blueprint, task_key, _rng(now), now)
    except Unavailable as exc:
        await session.commit()
        raise HTTPException(409, exc.message_de) from None
    return _task_out(task, blueprint, settings)


@router.get("/exam-tasks/{task_id}")
async def get_exam_task(task_id: int, session: Session, settings: AppSettings) -> PracticeTaskOut:
    task, blueprint = await _task(session, task_id)
    if task.status != ExamTaskStatus.ready:
        raise HTTPException(404, TASK_NOT_FOUND)
    return _task_out(task, blueprint, settings)


@router.get("/exam-tasks/{task_id}/answers")
async def list_task_answers(task_id: int, session: Session) -> list[AnswerSummaryOut]:
    await _task(session, task_id)
    answers = await session.scalars(
        select(ExamAnswer)
        .where(ExamAnswer.task_id == task_id, ExamAnswer.practice_exam_id.is_(None))
        .order_by(ExamAnswer.id.desc())
    )
    return [
        AnswerSummaryOut(
            id=a.id,
            status=a.status,
            created_at=a.created_at,
            points=a.result["points"] if a.result else None,
            max_points=a.result["max_points"] if a.result else None,
        )
        for a in answers
    ]


def _megabytes(limit: int) -> str:
    return f"{limit / (1024 * 1024):g}".replace(".", ",")


def _sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def _read_image(upload: UploadFile, page: int, settings: Settings) -> tuple[str, bytes]:
    limit = settings.answer_image_max_bytes
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            413, f"Seite {page}: Die Datei ist zu groß (höchstens {_megabytes(limit)} MB)."
        )
    mime = _sniff(data)
    if mime is None:
        raise HTTPException(422, f"Seite {page} ist kein JPEG-, PNG- oder WebP-Bild.")
    return mime, data


async def _parse_answer(
    request: Request, spec: BlueprintTask, payload: dict[str, Any], settings: Settings
) -> tuple[str | None, list[str] | None, list[tuple[str, bytes]]]:
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        async with request.form(max_files=settings.answer_max_pages * 2) as form:
            field = form.get("text")
            text = field if isinstance(field, str) else None
            uploads = [u for u in form.getlist("images") if isinstance(u, UploadFile)]
            _check_answer(spec, payload, text, None, len(uploads), settings)
            images: list[tuple[str, bytes]] = []
            total = 0
            for n, upload in enumerate(uploads, start=1):
                image = await _read_image(upload, n, settings)
                total += len(image[1])
                if total > settings.answer_total_max_bytes:
                    limit = _megabytes(settings.answer_total_max_bytes)
                    raise HTTPException(
                        413, f"Die Seiten sind zusammen zu groß (höchstens {limit} MB)."
                    )
                images.append(image)
        return text, None, images
    try:
        body = ExamAnswerIn.model_validate_json(await request.body())
    except ValidationError:
        raise HTTPException(422, "Die Antwort ließ sich nicht lesen.") from None
    _check_answer(spec, payload, body.text, body.lines, 0, settings)
    return body.text, body.lines, []


def _check_answer(
    spec: BlueprintTask,
    payload: dict[str, Any],
    text: str | None,
    lines: list[str] | None,
    pages: int,
    settings: Settings,
) -> None:
    if spec.kind == "error_text":
        if text or pages or lines is None:
            raise HTTPException(422, LINE_BY_LINE)
        expected = len(payload["lines"])
        if len(lines) != expected:
            raise HTTPException(
                422, f"Der Fehlertext hat {expected} Zeilen, die Antwort {len(lines)}."
            )
        written = sum(len(line) for line in lines)
    else:
        if lines is not None:
            raise HTTPException(422, "Zeilen gibt es nur bei Fehlertexten.")
        if not (text and text.strip()) and not pages:
            raise HTTPException(422, "Die Antwort ist leer.")
        written = len(text or "")
    if written > TEXT_MAX_CHARS:
        limit = f"{TEXT_MAX_CHARS:_}".replace("_", ".")
        raise HTTPException(422, f"Die Antwort ist zu lang (höchstens {limit} Zeichen).")
    if pages > settings.answer_max_pages:
        raise HTTPException(422, f"Höchstens {settings.answer_max_pages} Seiten pro Antwort.")


_ANSWER_BODY = {
    "required": True,
    "content": {
        "application/json": {"schema": ExamAnswerIn.model_json_schema()},
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "images": {"type": "array", "items": {"type": "string", "format": "binary"}},
                },
            }
        },
    },
}


@router.post(
    "/exam-tasks/{task_id}/answers",
    status_code=202,
    openapi_extra={"requestBody": _ANSWER_BODY},
)
async def submit_answer(
    task_id: int, request: Request, session: Session, settings: AppSettings, now: Now
) -> AnswerCreatedOut:
    task, blueprint = await _task(session, task_id)
    if task.status != ExamTaskStatus.ready:
        raise HTTPException(409, "Diese Aufgabe ist noch nicht fertig.")
    text, lines, images = await _parse_answer(
        request, _spec(blueprint, task), task.payload, settings
    )
    return await _store_answer(session, task, None, text, lines, images, now)


@router.post(
    "/practice-exams/{exam_id}/tasks/{task_id}/answers",
    status_code=202,
    openapi_extra={"requestBody": _ANSWER_BODY},
)
async def submit_exam_answer(
    exam_id: int,
    task_id: int,
    request: Request,
    session: Session,
    settings: AppSettings,
    now: Now,
) -> AnswerCreatedOut:
    exam = await _get_exam(session, exam_id)
    if not any(entry["task_id"] == task_id for entry in exam.entries):
        raise HTTPException(404, "Diese Aufgabe gehört nicht zu dieser Probeklausur.")
    task, blueprint = await _task(session, task_id)
    if exam.finished_at is not None:
        raise HTTPException(409, "Die Probeklausur ist bereits beendet.")
    text, lines, images = await _parse_answer(
        request, _spec(blueprint, task), task.payload, settings
    )
    exam = await _get_exam(session, exam_id, lock=True)
    if exam.finished_at is not None:
        raise HTTPException(409, "Die Probeklausur ist bereits beendet.")
    late = now > exam.deadline + ANSWER_GRACE if images else now >= exam.deadline
    if late:
        raise HTTPException(409, "Zeit abgelaufen")
    await session.execute(
        delete(ExamAnswer).where(
            ExamAnswer.task_id == task.id, ExamAnswer.practice_exam_id == exam.id
        )
    )
    return await _store_answer(session, task, exam, text, lines, images, now)


async def _store_answer(
    session: AsyncSession,
    task: ExamTask,
    exam: PracticeExam | None,
    text: str | None,
    lines: list[str] | None,
    images: list[tuple[str, bytes]],
    now: datetime,
) -> AnswerCreatedOut:
    answer = ExamAnswer(
        task_id=task.id,
        practice_exam_id=exam.id if exam is not None else None,
        text=text if text and text.strip() else None,
        lines=lines,
        status=ExamAnswerStatus.submitted,
        created_at=now,
    )
    session.add(answer)
    await session.flush()
    for position, (mime, data) in enumerate(images, start=1):
        session.add(ExamAnswerImage(answer_id=answer.id, position=position, mime=mime, data=data))
    await session.flush()
    return AnswerCreatedOut(id=answer.id, status=answer.status)


async def _answer(
    session: AsyncSession, answer_id: int, *, lock: bool = False
) -> tuple[ExamAnswer, ExamTask]:
    stmt = (
        select(ExamAnswer, ExamTask)
        .join(ExamTask, ExamTask.id == ExamAnswer.task_id)
        .where(ExamAnswer.id == answer_id)
    )
    row = (await session.execute(stmt.with_for_update() if lock else stmt)).one_or_none()
    if row is None:
        raise HTTPException(404, "Antwort nicht gefunden.")
    return row[0], row[1]


@router.get("/exam-answers/{answer_id}")
async def get_answer(answer_id: int, session: Session) -> AnswerOut:
    answer, task = await _answer(session, answer_id)
    pages = await _pages(session, [answer.id])
    return _answer_out(answer, task, pages.get(answer.id, 0))


@router.get(
    "/exam-answers/{answer_id}/images/{n}",
    response_class=Response,
    responses={200: {"content": {mime: {} for mime in sorted(IMAGE_TYPES)}}},
)
async def get_answer_image(answer_id: int, n: int, session: Session) -> Response:
    image = await session.scalar(
        select(ExamAnswerImage)
        .where(ExamAnswerImage.answer_id == answer_id, ExamAnswerImage.position == n)
        .options(undefer(ExamAnswerImage.data))
    )
    if image is None:
        raise HTTPException(404, "Seite nicht gefunden.")
    return Response(
        content=image.data,
        media_type=image.mime,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/exam-answers/{answer_id}/retry", status_code=202)
async def retry_answer(answer_id: int, session: Session) -> AnswerOut:
    answer, task = await _answer(session, answer_id, lock=True)
    if answer.status != ExamAnswerStatus.failed:
        raise HTTPException(409, "Nur eine fehlgeschlagene Bewertung lässt sich wiederholen.")
    answer.status = ExamAnswerStatus.submitted
    answer.error = None
    answer.waiting_reason = None
    answer.waiting_since = None
    await session.flush()
    if answer.practice_exam_id is not None:
        await settle_exam(session, answer.practice_exam_id)
    pages = await _pages(session, [answer.id])
    return _answer_out(answer, task, pages.get(answer.id, 0))


async def _exam_out(
    session: AsyncSession, exam: PracticeExam, settings: Settings, now: datetime
) -> PracticeExamOut:
    blueprint = await session.get(ExamBlueprint, exam.blueprint_id)
    assert blueprint is not None
    ids = [entry["task_id"] for entry in exam.entries]
    tasks = {t.id: t for t in await session.scalars(select(ExamTask).where(ExamTask.id.in_(ids)))}
    answers = {
        a.task_id: a
        for a in await session.scalars(
            select(ExamAnswer).where(ExamAnswer.practice_exam_id == exam.id)
        )
    }
    pages = await _pages(session, [a.id for a in answers.values()])
    entries = []
    for task_id in ids:
        task = tasks[task_id]
        answer = answers.get(task_id)
        entries.append(
            PracticeExamEntryOut(
                task=_task_out(task, blueprint, settings),
                answer=None
                if answer is None
                else _answer_out(answer, task, pages.get(answer.id, 0)),
            )
        )
    finished = exam.finished_at is not None
    return PracticeExamOut(
        id=exam.id,
        subject_id=exam.subject_id,
        started_at=exam.started_at,
        deadline=exam.deadline,
        answers_until=exam.deadline + ANSWER_GRACE,
        finished_at=exam.finished_at,
        now=now,
        expired=not finished and now >= exam.deadline,
        grading=finished and any(a.status in _OPEN for a in answers.values()),
        pass_mark=exam.pass_mark,
        points=None if exam.points is None else float(exam.points),
        max_points=None if exam.max_points is None else float(exam.max_points),
        passed=exam.passed,
        entries=entries,
    )


async def _get_exam(session: AsyncSession, exam_id: int, *, lock: bool = False) -> PracticeExam:
    stmt = select(PracticeExam).where(PracticeExam.id == exam_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    exam = await session.scalar(stmt)
    if exam is None:
        raise HTTPException(404, "Probeklausur nicht gefunden.")
    return exam


async def _open_exam(session: AsyncSession, subject_id: int) -> PracticeExam | None:
    return await session.scalar(
        select(PracticeExam)
        .where(PracticeExam.subject_id == subject_id, PracticeExam.finished_at.is_(None))
        .with_for_update()
    )


@router.post("/subjects/{subject_id}/practice-exams", status_code=201)
async def start_exam(
    subject_id: int, session: Session, settings: AppSettings, now: Now
) -> PracticeExamOut:
    subject = await _get_subject(session, subject_id)
    blueprint = await _ready_blueprint(session, subject_id)
    running = await _open_exam(session, subject_id)
    if running is not None and now > running.deadline + ANSWER_GRACE:
        await finish_practice_exam(session, running, now)
        running = None
    if running is not None:
        raise HTTPException(409, EXAM_OPEN)
    blueprint.practice_requested_at = now
    try:
        async with session.begin_nested():
            exam = await start_practice_exam(session, subject, blueprint, _rng(now), now)
    except IntegrityError:
        raise HTTPException(409, EXAM_OPEN) from None
    except Unavailable as exc:
        await session.commit()
        raise HTTPException(409, exc.message_de) from None
    return await _exam_out(session, exam, settings, now)


@router.get("/practice-exams/{exam_id}")
async def get_exam(
    exam_id: int, session: Session, settings: AppSettings, now: Now
) -> PracticeExamOut:
    return await _exam_out(session, await _get_exam(session, exam_id), settings, now)


@router.post("/practice-exams/{exam_id}/finish")
async def finish_exam(
    exam_id: int, session: Session, settings: AppSettings, now: Now
) -> PracticeExamOut:
    exam = await _get_exam(session, exam_id, lock=True)
    await finish_practice_exam(session, exam, now)
    return await _exam_out(session, exam, settings, now)


@router.get("/subjects/{subject_id}/practice-exams")
async def list_exams(subject_id: int, session: Session) -> list[PracticeExamSummaryOut]:
    await _get_subject(session, subject_id)
    exams = await session.scalars(
        select(PracticeExam)
        .where(PracticeExam.subject_id == subject_id)
        .order_by(PracticeExam.id.desc())
    )
    return [
        PracticeExamSummaryOut(
            id=e.id,
            started_at=e.started_at,
            deadline=e.deadline,
            finished_at=e.finished_at,
            points=None if e.points is None else float(e.points),
            max_points=None if e.max_points is None else float(e.max_points),
            passed=e.passed,
        )
        for e in exams
    ]


@router.get("/practice/next")
async def practice_next(session: Session, settings: AppSettings, now: Now) -> list[PracticeNextOut]:
    picks = await recommendations(session, await recommendable_subjects(session, settings, now))
    return [PracticeNextOut.model_validate(pick, from_attributes=True) for pick in picks]
