from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.config import Settings
from studyrun.content.pdf import BookletError, page_count
from studyrun.exam.generate import StoppedVariant, retry_stopped_variants, stopped_variants
from studyrun.exam.schemas import TaskKind
from studyrun.models.db import BlueprintStatus, ExamBlueprint
from studyrun.routes.booklets import _read_limited
from studyrun.routes.modules import Session
from studyrun.routes.runs import AppSettings, Now
from studyrun.routes.subjects import _get_subject

router = APIRouter()

EXAM = "Musterklausur"
GUIDE = "Bewertungshinweise"


class AlternativeOut(BaseModel):
    key: str
    title: str


class BlueprintTaskOut(BaseModel):
    key: str
    title: str
    points: float
    kind: TaskKind
    alternatives: list[AlternativeOut]


class StoppedVariantOut(BaseModel):
    task_key: str
    alternative: str
    error: str | None


class BlueprintOut(BaseModel):
    status: BlueprintStatus
    error: str | None
    waiting_reason: str | None
    duration_minutes: int | None
    total_points: float | None
    estimated_criteria: bool
    tasks: list[BlueprintTaskOut]
    stopped_variants: list[StoppedVariantOut]


def _out(row: ExamBlueprint, stopped: Sequence[StoppedVariant] = ()) -> BlueprintOut:
    return BlueprintOut(
        status=row.status,
        error=row.error,
        waiting_reason=row.waiting_reason if row.status == BlueprintStatus.pending else None,
        duration_minutes=row.duration_minutes,
        total_points=None if row.total_points is None else float(row.total_points),
        estimated_criteria=row.estimated_criteria,
        tasks=[BlueprintTaskOut.model_validate(task) for task in row.tasks],
        stopped_variants=[
            StoppedVariantOut(task_key=s.task_key, alternative=s.alternative, error=s.error)
            for s in stopped
        ],
    )


async def _current(session: AsyncSession, subject_id: int) -> ExamBlueprint:
    await _get_subject(session, subject_id)
    row = await session.scalar(
        select(ExamBlueprint).where(
            ExamBlueprint.subject_id == subject_id, ExamBlueprint.replaced_at.is_(None)
        )
    )
    if row is None:
        raise HTTPException(404, "Für dieses Fach gibt es noch keine Musterklausur.")
    return row


async def _retire_current(session: AsyncSession, subject_id: int, now: datetime) -> None:
    await session.execute(
        update(ExamBlueprint)
        .where(ExamBlueprint.subject_id == subject_id, ExamBlueprint.replaced_at.is_(None))
        .values(replaced_at=now)
    )


async def _read_pdf(file: UploadFile, label: str, settings: Settings) -> tuple[bytes, int]:
    try:
        data = await _read_limited(file, settings.exam_upload_max_bytes)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, f"{label}: {exc.detail}") from None
    try:
        return data, page_count(data)
    except BookletError as exc:
        raise HTTPException(422, f"{label}: {exc.message_de}") from None


@router.post("/subjects/{subject_id}/blueprint", status_code=202)
async def upload_blueprint(
    subject_id: int,
    session: Session,
    settings: AppSettings,
    now: Now,
    exam: Annotated[UploadFile, File()],
    guide: Annotated[UploadFile | None, File()] = None,
) -> BlueprintOut:
    await _get_subject(session, subject_id)
    exam_pdf, pages = await _read_pdf(exam, EXAM, settings)
    guide_pdf = None
    if guide is not None:
        guide_pdf, guide_pages = await _read_pdf(guide, GUIDE, settings)
        pages += guide_pages
    if pages > settings.exam_max_pages:
        both = f"{EXAM} und {GUIDE} haben zusammen" if guide_pdf is not None else f"{EXAM} hat"
        raise HTTPException(
            422, f"{both} {pages} Seiten, höchstens {settings.exam_max_pages} gehen."
        )

    row = ExamBlueprint(
        subject_id=subject_id,
        exam_pdf=exam_pdf,
        guide_pdf=guide_pdf,
        status=BlueprintStatus.pending,
        estimated_criteria=False,
        tasks=[],
    )
    try:
        async with session.begin_nested():
            await _retire_current(session, subject_id, now)
            session.add(row)
    except IntegrityError:
        raise HTTPException(
            409, "Für dieses Fach wird gerade schon eine Musterklausur hochgeladen."
        ) from None
    return _out(row)


@router.get("/subjects/{subject_id}/blueprint")
async def get_blueprint(subject_id: int, session: Session) -> BlueprintOut:
    row = await _current(session, subject_id)
    return _out(row, await stopped_variants(session, row.id))


@router.post("/subjects/{subject_id}/blueprint/variants/retry", status_code=202)
async def retry_variants(subject_id: int, session: Session, now: Now) -> BlueprintOut:
    row = await _current(session, subject_id)
    if not await retry_stopped_variants(session, row.id):
        raise HTTPException(409, "Keine Variante wartet auf einen neuen Versuch.")
    row.practice_requested_at = now
    await session.flush()
    return _out(row, await stopped_variants(session, row.id))


@router.post("/subjects/{subject_id}/blueprint/retry", status_code=202)
async def retry_blueprint(subject_id: int, session: Session) -> BlueprintOut:
    row = await _current(session, subject_id)
    if row.status != BlueprintStatus.failed:
        raise HTTPException(409, "Nur eine fehlgeschlagene Auswertung lässt sich wiederholen.")
    row.status = BlueprintStatus.pending
    row.error = None
    row.waiting_reason = None
    row.waiting_since = None
    await session.flush()
    return _out(row)
