from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.config import Settings
from studyrun.exam.generate import blueprint_task
from studyrun.exam.grade import empty_result, settle_exam
from studyrun.exam.schemas import TaskKind, stored_task
from studyrun.models.db import (
    BlueprintStatus,
    ExamAnswer,
    ExamAnswerStatus,
    ExamBlueprint,
    ExamTask,
    ExamTaskSource,
    ExamTaskStatus,
    PracticeExam,
    Subject,
)
from studyrun.planning import current_plan
from studyrun.planning.planner import Plan

STOCK_PENDING = (
    "Eine neue Variante dieser Aufgabe wird gerade geschrieben. "
    "Versuch es in ein paar Minuten noch einmal."
)
# Handwritten pages still need to be photographed and uploaded once the time is up.
ANSWER_GRACE = timedelta(minutes=15)
NEAR_SITTING = timedelta(weeks=8)
RECENT_ANSWERS = 3


class Unavailable(Exception):
    def __init__(self, message_de: str) -> None:
        super().__init__(message_de)
        self.message_de = message_de


def _of(blueprint_id: int, task_key: str) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return (ExamTask.blueprint_id == blueprint_id, ExamTask.task_key == task_key)


# A practice exam works on copies of the samples (handed out on the exam's start), so that
# its answers never share a task with standalone practice.
_ORIGINAL_SAMPLE = and_(ExamTask.source == ExamTaskSource.sample, ExamTask.handed_out_at.is_(None))


async def _exam_task_ids(session: AsyncSession, blueprint_id: int) -> set[int]:
    stmt = select(PracticeExam.entries).where(PracticeExam.blueprint_id == blueprint_id)
    return {entry["task_id"] for entries in await session.scalars(stmt) for entry in entries}


async def _stock(
    session: AsyncSession, blueprint_id: int, task_key: str
) -> dict[str, list[ExamTask]]:
    stock: dict[str, list[ExamTask]] = defaultdict(list)
    for task in await session.scalars(
        select(ExamTask)
        .where(
            *_of(blueprint_id, task_key),
            ExamTask.source == ExamTaskSource.generated,
            ExamTask.status == ExamTaskStatus.ready,
            ExamTask.handed_out_at.is_(None),
        )
        .order_by(ExamTask.id)
    ):
        stock[task.alternative].append(task)
    return stock


async def stock_problem(session: AsyncSession, blueprint_id: int, task_key: str) -> str:
    rows = (
        await session.scalars(
            select(ExamTask)
            .where(*_of(blueprint_id, task_key), ExamTask.source == ExamTaskSource.generated)
            .order_by(ExamTask.id.desc())
        )
    ).all()
    generating = [r for r in rows if r.status == ExamTaskStatus.generating]
    if generating:
        reason = next((r.waiting_reason for r in generating if r.waiting_reason), None)
        if reason:
            return f"Die nächste Variante dieser Aufgabe wartet noch. {reason}"
        return STOCK_PENDING
    if rows and rows[0].status == ExamTaskStatus.failed:
        return f"Die nächste Variante dieser Aufgabe ließ sich nicht schreiben: {rows[0].error}"
    return STOCK_PENDING


async def task_to_practise(
    session: AsyncSession,
    blueprint: ExamBlueprint,
    task_key: str,
    rng: random.Random,
    now: datetime,
) -> ExamTask:
    in_exams = await _exam_task_ids(session, blueprint.id)
    unanswered = ~exists().where(ExamAnswer.task_id == ExamTask.id)
    handed_out = await session.scalars(
        select(ExamTask)
        .where(
            *_of(blueprint.id, task_key),
            ExamTask.source == ExamTaskSource.generated,
            ExamTask.handed_out_at.is_not(None),
            unanswered,
        )
        .order_by(ExamTask.handed_out_at.desc(), ExamTask.id.desc())
    )
    for task in handed_out:
        if task.id not in in_exams:
            return task

    sample = await session.scalar(
        select(ExamTask)
        .where(*_of(blueprint.id, task_key), _ORIGINAL_SAMPLE, unanswered)
        .order_by(ExamTask.id)
        .limit(1)
    )
    if sample is not None:
        return sample

    stock = await _stock(session, blueprint.id, task_key)
    if not stock:
        raise Unavailable(await stock_problem(session, blueprint.id, task_key))
    tried = set(
        await session.scalars(
            select(ExamTask.alternative)
            .join(ExamAnswer, ExamAnswer.task_id == ExamTask.id)
            .where(*_of(blueprint.id, task_key))
        )
    )
    untried = sorted(alt for alt in stock if alt not in tried)
    alternative = rng.choice(untried or sorted(stock))
    task = stock[alternative][0]
    task.handed_out_at = now
    await session.flush()
    return task


async def _samples(session: AsyncSession, blueprint_id: int, task_key: str) -> dict[str, ExamTask]:
    samples: dict[str, ExamTask] = {}
    for task in await session.scalars(
        select(ExamTask).where(*_of(blueprint_id, task_key), _ORIGINAL_SAMPLE).order_by(ExamTask.id)
    ):
        samples.setdefault(task.alternative, task)
    return samples


async def start_practice_exam(
    session: AsyncSession,
    subject: Subject,
    blueprint: ExamBlueprint,
    rng: random.Random,
    now: datetime,
) -> PracticeExam:
    first = not await session.scalar(
        select(exists().where(PracticeExam.blueprint_id == blueprint.id))
    )
    entries = []
    handed_out: list[ExamTask] = []
    for spec in (stored_task(t) for t in blueprint.tasks):
        if first:
            choices = await _samples(session, blueprint.id, spec.key)
        else:
            choices = {
                alt: tasks[0]
                for alt, tasks in (await _stock(session, blueprint.id, spec.key)).items()
            }
        if not choices:
            reason = await stock_problem(session, blueprint.id, spec.key)
            raise Unavailable(f"Aufgabe „{spec.title}“: {reason}")
        alternative = rng.choice(sorted(choices))
        task = choices[alternative]
        if first:
            task = ExamTask(
                blueprint_id=task.blueprint_id,
                task_key=task.task_key,
                alternative=task.alternative,
                source=ExamTaskSource.sample,
                status=ExamTaskStatus.ready,
                payload=task.payload,
                created_at=now,
            )
            session.add(task)
            await session.flush()
        handed_out.append(task)
        entries.append({"task_key": spec.key, "alternative": alternative, "task_id": task.id})
    for task in handed_out:
        task.handed_out_at = now
    assert blueprint.duration_minutes is not None
    exam = PracticeExam(
        subject_id=subject.id,
        blueprint_id=blueprint.id,
        started_at=now,
        deadline=now + timedelta(minutes=blueprint.duration_minutes),
        entries=entries,
        pass_mark=subject.pass_mark,
    )
    session.add(exam)
    await session.flush()
    return exam


async def finish_practice_exam(session: AsyncSession, exam: PracticeExam, now: datetime) -> None:
    if exam.finished_at is not None:
        return
    exam.finished_at = now
    answered = set(
        await session.scalars(
            select(ExamAnswer.task_id).where(ExamAnswer.practice_exam_id == exam.id)
        )
    )
    blueprint = await session.get(ExamBlueprint, exam.blueprint_id)
    assert blueprint is not None
    for entry in exam.entries:
        if entry["task_id"] in answered:
            continue
        task = await session.get(ExamTask, entry["task_id"])
        spec = blueprint_task(blueprint, entry["task_key"])
        assert task is not None and spec is not None
        session.add(
            ExamAnswer(
                task_id=task.id,
                practice_exam_id=exam.id,
                status=ExamAnswerStatus.graded,
                result=empty_result(spec, task.payload),
                created_at=now,
                graded_at=now,
            )
        )
    await session.flush()
    await settle_exam(session, exam.id)


async def recommendable_subjects(
    session: AsyncSession, settings: Settings, now: datetime
) -> dict[int, date | None]:
    if not await session.scalar(select(func.count()).select_from(Subject)):
        return {}
    current = await current_plan(session, settings, now)
    return eligible_subjects(current.plan, current.today)


def eligible_subjects(plan: Plan, today: date) -> dict[int, date | None]:
    eligible: dict[int, date | None] = {}
    for entry in plan.entries:
        studying = (
            entry.study_from is not None
            and entry.study_from <= today
            and (entry.study_until is None or today <= entry.study_until)
        )
        near = (
            entry.state in ("open", "planned", "registered")
            and entry.sitting is not None
            and today <= entry.sitting <= today + NEAR_SITTING
        )
        if studying or near:
            eligible[entry.subject_id] = entry.sitting
    return eligible


@dataclass(frozen=True)
class Recommendation:
    subject_id: int
    subject_name: str
    task_key: str
    task_title: str
    kind: TaskKind
    points: float
    never_tried: bool
    share: float | None
    sitting: date | None


async def _recommend(
    session: AsyncSession, subject: Subject, blueprint: ExamBlueprint, sitting: date | None
) -> Recommendation | None:
    answers = (
        await session.execute(
            select(ExamTask.task_key, ExamTask.alternative, ExamAnswer.status, ExamAnswer.result)
            .join(ExamAnswer, ExamAnswer.task_id == ExamTask.id)
            .where(ExamTask.blueprint_id == blueprint.id)
            .order_by(ExamAnswer.graded_at.desc().nulls_last(), ExamAnswer.id.desc())
        )
    ).all()
    best: tuple[tuple[bool, float, int], Recommendation] | None = None
    for index, spec in enumerate(stored_task(t) for t in blueprint.tasks):
        mine = [a for a in answers if a.task_key == spec.key]
        tried = {a.alternative for a in mine}
        never_tried = any(alt.key not in tried for alt in spec.alternatives)
        recent = [
            a.result["points"] / a.result["max_points"]
            for a in mine
            if a.status == ExamAnswerStatus.graded and a.result and a.result["max_points"]
        ][:RECENT_ANSWERS]
        share = sum(recent) / len(recent) if recent else None
        if never_tried:
            weight = spec.points
        elif share is None:
            weight = 0.0
        else:
            weight = (1 - share) * spec.points
        rank = (never_tried, weight, -index)
        if best is None or rank > best[0]:
            best = (
                rank,
                Recommendation(
                    subject_id=subject.id,
                    subject_name=subject.name,
                    task_key=spec.key,
                    task_title=spec.title,
                    kind=spec.kind,
                    points=spec.points,
                    never_tried=never_tried,
                    share=None if never_tried else share,
                    sitting=sitting,
                ),
            )
    return None if best is None else best[1]


async def recommendations(
    session: AsyncSession, eligible: dict[int, date | None]
) -> list[Recommendation]:
    if not eligible:
        return []
    rows = await session.execute(
        select(Subject, ExamBlueprint)
        .join(ExamBlueprint, ExamBlueprint.subject_id == Subject.id)
        .where(
            Subject.id.in_(eligible),
            ExamBlueprint.replaced_at.is_(None),
            ExamBlueprint.status == BlueprintStatus.ready,
        )
    )
    picks = [
        pick
        for subject, blueprint in rows.all()
        if (pick := await _recommend(session, subject, blueprint, eligible[subject.id]))
    ]
    return sorted(picks, key=lambda p: (p.sitting is None, p.sitting or date.max, p.subject_id))
