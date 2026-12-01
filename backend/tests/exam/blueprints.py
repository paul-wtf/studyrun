from __future__ import annotations

from datetime import datetime
from typing import Any

from content.pdfs import build_pdf
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.exam.extract import store_blueprint, task_payload
from studyrun.exam.schemas import (
    Alternative,
    Blueprint,
    BlueprintTask,
    Criterion,
    TextError,
    TextLine,
    Variant,
    check_variant,
    stored_task,
)
from studyrun.models.db import (
    BlueprintStatus,
    ExamAnswer,
    ExamAnswerImage,
    ExamAnswerStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    Subject,
)


def criteria(*points: float) -> list[Criterion]:
    return [Criterion(criterion=f"Kriterium {n}", points=p) for n, p in enumerate(points, 1)]


def error_task(**overrides: Any) -> BlueprintTask:
    alternative = Alternative(
        key="a1",
        title="Fehlertext",
        instructions="Jede Zeile enthält höchstens zwei Fehler.",
        material="Der Igel lauft über die Wiese\nEr sucht nach Käfern, und Würmern.",
        expected="Der Igel läuft über die Wiese.\nEr sucht nach Käfern und Würmern.",
        criteria=criteria(4),
        lines=[
            TextLine(text="Der Igel lauft über die Wiese", errors=2),
            TextLine(text="Er sucht nach Käfern, und Würmern.", errors=1),
        ],
        errors=[
            TextError(line=1, wrong="lauft", right="läuft", kind="spelling"),
            TextError(line=1, wrong="Wiese", right="Wiese.", kind="punctuation"),
            TextError(line=2, wrong="Käfern,", right="Käfern", kind="punctuation"),
        ],
    )
    fields: dict[str, Any] = {
        "key": "a",
        "title": "Fehler korrigieren",
        "points": 4,
        "kind": "error_text",
        "instructions": "Korrigieren Sie die Fehler im Text.",
        "alternatives": [alternative],
    }
    return BlueprintTask(**{**fields, **overrides})


def written_task(**overrides: Any) -> BlueprintTask:
    alternatives = [
        Alternative(
            key=key,
            title=title,
            instructions=f"Schreiben Sie einen {title}.",
            material=f"Erfundenes Material für {title}.",
            expected=f"Erwartete Lösung für {title}.",
            criteria=criteria(10, 4.5, 1.5),
            lines=[],
            errors=[],
        )
        for key, title in (("b1", "Bericht"), ("b2", "Vorgangsbeschreibung"))
    ]
    fields: dict[str, Any] = {
        "key": "b",
        "title": "Bericht oder Vorgangsbeschreibung",
        "points": 16,
        "kind": "written",
        "instructions": "Lesen Sie das Material.",
        "alternatives": alternatives,
    }
    return BlueprintTask(**{**fields, **overrides})


def blueprint(**overrides: Any) -> Blueprint:
    fields: dict[str, Any] = {
        "duration_minutes": 90,
        "total_points": 20,
        "estimated_criteria": False,
        "tasks": [error_task(), written_task()],
    }
    return Blueprint(**{**fields, **overrides})


def practice_blueprint() -> Blueprint:
    """Like a real sample exam: only one alternative of task b comes with material."""
    written = written_task()
    bare = written.alternatives[1].model_copy(update={"material": "", "expected": ""})
    tasks = [
        error_task(),
        written.model_copy(update={"alternatives": [written.alternatives[0], bare]}),
    ]
    return blueprint(tasks=tasks)


async def make_ready_blueprint(
    session: AsyncSession, subject: Subject, extracted: Blueprint | None = None, **fields: Any
) -> ExamBlueprint:
    row = await make_blueprint(session, subject, **fields)
    await store_blueprint(session, row, extracted or practice_blueprint(), estimated=False)
    return row


def variant(task: BlueprintTask, alternative: str, **overrides: Any) -> Variant:
    source = next(alt for alt in task.alternatives if alt.key == alternative)
    fields = source.model_dump(include=set(Variant.model_fields))
    fields["material"] = f"Neues erfundenes Material für {source.title}."
    if not source.has_material:
        fields["expected"] = f"Neue Lösung für {source.title}."
    return Variant(**{**fields, **overrides})


async def make_generated(
    session: AsyncSession,
    row: ExamBlueprint,
    task_key: str,
    alternative: str,
    *,
    status: ExamTaskStatus = ExamTaskStatus.ready,
    handed_out_at: datetime | None = None,
    created_at: datetime | None = None,
    **fields: Any,
) -> ExamTask:
    spec = next(stored_task(t) for t in row.tasks if t["key"] == task_key)
    payload = (
        task_payload(spec, check_variant(spec, alternative, variant(spec, alternative)))
        if status == ExamTaskStatus.ready
        else {}
    )
    task = ExamTask(
        blueprint_id=row.id,
        task_key=task_key,
        alternative=alternative,
        source=ExamTaskSource.generated,
        status=status,
        payload=payload,
        handed_out_at=handed_out_at,
        **({"created_at": created_at} if created_at else {}),
        **fields,
    )
    session.add(task)
    await session.flush()
    return task


async def sample(
    session: AsyncSession, row: ExamBlueprint, task_key: str, alternative: str | None = None
) -> ExamTask:
    stmt = select(ExamTask).where(
        ExamTask.blueprint_id == row.id,
        ExamTask.task_key == task_key,
        ExamTask.source == ExamTaskSource.sample,
        ExamTask.handed_out_at.is_(None),
    )
    if alternative is not None:
        stmt = stmt.where(ExamTask.alternative == alternative)
    return (await session.scalars(stmt)).one()


PNG = b"\x89PNG\r\n\x1a\n" + b"erfundenes Bild"
JPEG = b"\xff\xd8\xff\xe0" + b"erfundenes Foto"


async def make_answer(
    session: AsyncSession,
    task: ExamTask,
    *,
    text: str | None = None,
    lines: list[str] | None = None,
    images: tuple[tuple[str, bytes], ...] = (),
    status: ExamAnswerStatus = ExamAnswerStatus.submitted,
    **fields: Any,
) -> ExamAnswer:
    answer = ExamAnswer(task_id=task.id, text=text, lines=lines, status=status, **fields)
    session.add(answer)
    await session.flush()
    for position, (mime, data) in enumerate(images, start=1):
        session.add(ExamAnswerImage(answer_id=answer.id, position=position, mime=mime, data=data))
    await session.flush()
    return answer


def graded(points: float, max_points: float) -> dict[str, Any]:
    return {
        "criteria": [
            {"criterion": "Kriterium 1", "max": max_points, "awarded": points, "comment": "ok"}
        ],
        "points": points,
        "max_points": max_points,
        "marked_errors": [],
        "transcript": None,
        "feedback": "Weiter so.",
    }


async def make_blueprint(
    session: AsyncSession,
    subject: Subject,
    *,
    guide: bool = True,
    status: BlueprintStatus = BlueprintStatus.pending,
    **fields: Any,
) -> ExamBlueprint:
    row = ExamBlueprint(
        subject_id=subject.id,
        exam_pdf=build_pdf(2),
        guide_pdf=build_pdf(1) if guide else None,
        status=status,
        **fields,
    )
    session.add(row)
    await session.flush()
    return row
