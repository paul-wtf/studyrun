from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLM, LLMBusy, LLMUnavailable
from studyrun.exam import prompts
from studyrun.exam.extract import WAITING_FOR_BUDGET, task_payload
from studyrun.exam.schemas import (
    BlueprintInvalid,
    BlueprintTask,
    Variant,
    check_variant,
    stored_task,
)
from studyrun.exam.waiting import BUSY_RETRY, BUSY_TOO_LONG, busy_since
from studyrun.models.db import (
    BlueprintStatus,
    Booklet,
    Chapter,
    ChapterStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    Feature,
    Module,
    PracticeExam,
)

log = logging.getLogger(__name__)

GENERATION_FAILED = "Unerwarteter Fehler beim Schreiben der neuen Variante."
WAITING_FOR_API = "Claude ist gerade ausgelastet, die neue Variante wird gleich geschrieben."

RETRY_AFTER = timedelta(hours=1)
MAX_FAILURES_IN_A_ROW = 3
RECENT_REQUEST = timedelta(days=14)
EARLIER_SHOWN = 5
EARLIER_CHARS = 600
# Roughly 15k tokens of chapter summaries: enough to set the topics of a variant without
# making every variant pay for a whole subject.
KNOWLEDGE_CHARS = 60_000

_GENERATED = ExamTask.source == ExamTaskSource.generated


def blueprint_task(blueprint: ExamBlueprint, task_key: str) -> BlueprintTask | None:
    for task in blueprint.tasks:
        if task["key"] == task_key:
            return stored_task(task)
    return None


def _failures_in_a_row(rows: list[ExamTask]) -> list[ExamTask]:
    failures: list[ExamTask] = []
    for row in sorted(rows, key=lambda r: r.id, reverse=True):
        if row.status != ExamTaskStatus.failed:
            break
        failures.append(row)
    return failures


def _needs_variant(rows: list[ExamTask], now: datetime) -> bool:
    if any(
        r.status == ExamTaskStatus.generating
        or (r.status == ExamTaskStatus.ready and r.handed_out_at is None)
        for r in rows
    ):
        return False
    failures = _failures_in_a_row(rows)
    if len(failures) >= MAX_FAILURES_IN_A_ROW:
        return False
    last = max((r.failed_at for r in failures if r.failed_at is not None), default=None)
    return last is None or last <= now - RETRY_AFTER


@dataclass(frozen=True)
class StoppedVariant:
    task_key: str
    alternative: str
    error: str | None


async def _generated_rows(
    session: AsyncSession, blueprint_id: int
) -> dict[tuple[str, str], list[ExamTask]]:
    existing: dict[tuple[str, str], list[ExamTask]] = defaultdict(list)
    for row in await session.scalars(
        select(ExamTask).where(ExamTask.blueprint_id == blueprint_id, _GENERATED)
    ):
        existing[(row.task_key, row.alternative)].append(row)
    return existing


async def stopped_variants(session: AsyncSession, blueprint_id: int) -> list[StoppedVariant]:
    stopped = []
    existing = await _generated_rows(session, blueprint_id)
    for (task_key, alternative), rows in sorted(existing.items()):
        failures = _failures_in_a_row(rows)
        if len(failures) >= MAX_FAILURES_IN_A_ROW:
            stopped.append(StoppedVariant(task_key, alternative, failures[0].error))
    return stopped


async def retry_stopped_variants(session: AsyncSession, blueprint_id: int) -> bool:
    if not await stopped_variants(session, blueprint_id):
        return False
    await session.execute(
        delete(ExamTask).where(
            ExamTask.blueprint_id == blueprint_id,
            _GENERATED,
            ExamTask.status == ExamTaskStatus.failed,
        )
    )
    return True


async def refill_stock(session: AsyncSession, now: datetime, eligible: Collection[int]) -> None:
    await session.execute(
        delete(ExamTask).where(
            _GENERATED,
            ExamTask.status == ExamTaskStatus.generating,
            ExamTask.blueprint_id.in_(
                select(ExamBlueprint.id).where(ExamBlueprint.replaced_at.is_not(None))
            ),
        )
    )
    open_exam = exists().where(
        PracticeExam.blueprint_id == ExamBlueprint.id, PracticeExam.finished_at.is_(None)
    )
    blueprints = await session.scalars(
        select(ExamBlueprint)
        .where(
            ExamBlueprint.status == BlueprintStatus.ready,
            ExamBlueprint.replaced_at.is_(None),
            or_(
                ExamBlueprint.subject_id.in_(eligible),
                ExamBlueprint.practice_requested_at >= now - RECENT_REQUEST,
                open_exam,
            ),
        )
        .order_by(ExamBlueprint.id)
    )
    for blueprint in blueprints.all():
        existing = await _generated_rows(session, blueprint.id)
        for task in blueprint.tasks:
            for alternative in task["alternatives"]:
                if _needs_variant(existing[(task["key"], alternative["key"])], now):
                    session.add(
                        ExamTask(
                            blueprint_id=blueprint.id,
                            task_key=task["key"],
                            alternative=alternative["key"],
                            source=ExamTaskSource.generated,
                            status=ExamTaskStatus.generating,
                            payload={},
                            created_at=now,
                        )
                    )
    await session.flush()


async def generating_tasks(session: AsyncSession, day_start: datetime, now: datetime) -> list[int]:
    ids = await session.scalars(
        select(ExamTask.id)
        .join(ExamBlueprint, ExamBlueprint.id == ExamTask.blueprint_id)
        .where(
            _GENERATED,
            ExamTask.status == ExamTaskStatus.generating,
            ExamBlueprint.replaced_at.is_(None),
            or_(
                ExamTask.waiting_since.is_(None),
                ExamTask.waiting_since < day_start,
                ExamTask.waiting_reason == WAITING_FOR_API,
            ),
            or_(ExamTask.retry_at.is_(None), ExamTask.retry_at <= now),
        )
        .order_by(ExamTask.id)
    )
    return list(ids)


async def _knowledge(session: AsyncSession, subject_id: int) -> list[prompts.Knowledge]:
    rows = await session.execute(
        select(Chapter.title, Chapter.summary, Chapter.concepts)
        .join(Booklet, Booklet.id == Chapter.booklet_id)
        .join(Module, Module.id == Booklet.module_id)
        .where(
            Module.subject_id == subject_id,
            Chapter.summary.is_not(None),
            Chapter.status != ChapterStatus.skipped,
        )
        .order_by(Module.position, Booklet.id, Chapter.index)
    )
    knowledge: list[prompts.Knowledge] = []
    used = 0
    for title, summary, concepts in rows:
        entry = prompts.Knowledge(
            title, summary or "", [(c["term"], c["explanation"]) for c in concepts]
        )
        used += len(entry.summary) + sum(len(t) + len(e) for t, e in entry.concepts)
        if used > KNOWLEDGE_CHARS:
            break
        knowledge.append(entry)
    return knowledge


async def _earlier(session: AsyncSession, task: ExamTask) -> list[str]:
    payloads = await session.scalars(
        select(ExamTask.payload)
        .where(
            ExamTask.blueprint_id == task.blueprint_id,
            ExamTask.task_key == task.task_key,
            ExamTask.alternative == task.alternative,
            ExamTask.status == ExamTaskStatus.ready,
            _GENERATED,
        )
        .order_by(ExamTask.id.desc())
        .limit(EARLIER_SHOWN)
    )
    return [payload["material"][:EARLIER_CHARS] for payload in payloads]


async def _load(session: AsyncSession, task_id: int) -> tuple[ExamTask, ExamBlueprint] | None:
    row = (
        await session.execute(
            select(ExamTask, ExamBlueprint)
            .join(ExamBlueprint, ExamBlueprint.id == ExamTask.blueprint_id)
            .where(
                ExamTask.id == task_id,
                ExamTask.status == ExamTaskStatus.generating,
                ExamBlueprint.replaced_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    return None if row is None else (row[0], row[1])


async def _fail(session: AsyncSession, task: ExamTask, message: str, now: datetime) -> None:
    task.status = ExamTaskStatus.failed
    task.error = message
    task.failed_at = now
    task.waiting_reason = None
    task.waiting_since = None
    task.retry_at = None
    await session.flush()


async def _wait(
    session: AsyncSession,
    task: ExamTask,
    reason: str,
    since: datetime,
    retry_at: datetime | None = None,
) -> None:
    task.waiting_reason = reason
    task.waiting_since = since
    task.retry_at = retry_at
    await session.flush()


async def generate_task(session: AsyncSession, llm: LLM, task_id: int, now: datetime) -> None:
    loaded = await _load(session, task_id)
    if loaded is None:
        return
    task, blueprint = loaded
    spec = blueprint_task(blueprint, task.task_key)
    if spec is None:
        await _fail(session, task, GENERATION_FAILED, now)
        return
    try:
        content = prompts.generation_request(
            spec,
            task.alternative,
            await _knowledge(session, blueprint.subject_id),
            await _earlier(session, task),
        )
        await session.commit()
        produced = await llm.structured(
            session=session,
            feature=Feature.exam_build,
            system=prompts.GENERATION_SYSTEM,
            content=content,
            schema=Variant,
            now=now,
        )
    except BudgetExceeded:
        await _wait(session, task, WAITING_FOR_BUDGET, now)
        return
    except LLMBusy:
        since = busy_since(task.waiting_reason, task.waiting_since, WAITING_FOR_API, now)
        if since is None:
            await _fail(session, task, BUSY_TOO_LONG, now)
        else:
            await _wait(session, task, WAITING_FOR_API, since, now + BUSY_RETRY)
        return
    except LLMUnavailable as error:
        await _fail(session, task, error.reason, now)
        return
    except Exception:
        log.exception("could not generate exam task %s", task_id)
        await _fail(session, task, GENERATION_FAILED, now)
        return

    try:
        alternative = check_variant(spec, task.alternative, produced)
        async with session.begin_nested():
            task.payload = task_payload(spec, alternative)
            task.status = ExamTaskStatus.ready
            task.error = None
            task.waiting_reason = None
            task.waiting_since = None
            task.retry_at = None
            await session.flush()
    except BlueprintInvalid as error:
        await _fail(session, task, error.message_de, now)
    except Exception:
        log.exception("could not store exam task %s", task_id)
        await _fail(session, task, GENERATION_FAILED, now)
