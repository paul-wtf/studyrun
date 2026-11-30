from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.config import Settings
from studyrun.models.db import ExamAttempt, Preferences, Semester, Subject
from studyrun.planning.effort import estimate_basis, subject_effort
from studyrun.planning.fit import Fit, course_fit
from studyrun.planning.pace import plan_pace
from studyrun.planning.planner import Plan, PlanSubject, plan
from studyrun.study.target import get_preferences, pace_for_minutes

SITTING_YEAR = timedelta(weeks=52)
MAX_COURSE_YEARS = 10


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def latest_course_end(today: date) -> date:
    return _add_months(today, 12 * MAX_COURSE_YEARS)


def default_course_end(semesters: dict[str, date]) -> date | None:
    starts = sorted(set(semesters.values()))
    if len(starts) < 2:
        return None
    previous, last = starts[-2], starts[-1]
    if previous.day == last.day:
        months = (last.year - previous.year) * 12 + last.month - previous.month
        return _add_months(last, months) - timedelta(days=1)
    return last + (last - previous) - timedelta(days=1)


def assumed_sittings(sittings: Sequence[date], course_end: date | None) -> list[date]:
    if course_end is None or not sittings or max(sittings) >= course_end:
        return []
    last = max(sittings)
    pattern = sorted(d for d in sittings if d > last - SITTING_YEAR)
    months = {(d.year, d.month) for d in sittings}
    assumed: list[date] = []
    shift = SITTING_YEAR
    while course_end - pattern[0] >= shift:
        for sitting in pattern:
            if course_end - sitting < shift:
                break
            candidate = sitting + shift
            if (candidate.year, candidate.month) not in months:
                months.add((candidate.year, candidate.month))
                assumed.append(candidate)
        shift += SITTING_YEAR
    return assumed


async def semester_starts(session: AsyncSession) -> dict[str, date]:
    return {s.label: s.starts_on for s in await session.scalars(select(Semester))}


def effective_course_end(prefs: Preferences, semesters: dict[str, date]) -> date | None:
    return prefs.course_end or default_course_end(semesters)


@dataclass(frozen=True)
class PlanInputs:
    subjects: list[PlanSubject]
    semesters: dict[str, date]
    course_end: date | None


async def plan_inputs(session: AsyncSession, settings: Settings) -> PlanInputs:
    semesters = await semester_starts(session)
    course_end = effective_course_end(await get_preferences(session, settings), semesters)
    basis = await estimate_basis(session)
    attempts: dict[int, list[ExamAttempt]] = {}
    for attempt in await session.scalars(select(ExamAttempt).order_by(ExamAttempt.id)):
        attempts.setdefault(attempt.subject_id, []).append(attempt)
    subjects: list[PlanSubject] = []
    for subject in await session.scalars(select(Subject).order_by(Subject.id)):
        effort = await subject_effort(session, subject, basis)
        sittings = [date.fromisoformat(d) for d in subject.sittings]
        subjects.append(
            PlanSubject(
                id=subject.id,
                name=subject.name,
                earliest_semester=subject.earliest_semester,
                recommended_semester=subject.recommended_semester,
                not_before=subject.not_before,
                sittings=sittings,
                effort_items=effort.items,
                attempts=[(a.sitting, a.status) for a in attempts.get(subject.id, [])],
                assumed_sittings=assumed_sittings(sittings, course_end),
                estimated=effort.missing_booklets > 0,
            )
        )
    return PlanInputs(subjects, semesters, course_end)


def local_today(settings: Settings, now: datetime) -> date:
    return now.astimezone(ZoneInfo(settings.timezone)).date()


@dataclass(frozen=True)
class CurrentPlan:
    plan: Plan
    subjects: list[PlanSubject]
    pace_per_day: float
    uses_measured_pace: bool
    semesters: dict[str, date]
    course_end: date | None
    today: date


async def current_plan(session: AsyncSession, settings: Settings, now: datetime) -> CurrentPlan:
    inputs = await plan_inputs(session, settings)
    pace, measured = await plan_pace(session, settings, now)
    today = local_today(settings, now)
    return CurrentPlan(
        plan(inputs.subjects, inputs.semesters, today, pace, inputs.course_end),
        inputs.subjects,
        pace,
        measured,
        inputs.semesters,
        inputs.course_end,
        today,
    )


async def current_fit(session: AsyncSession, settings: Settings, current: CurrentPlan) -> Fit:
    prefs = await get_preferences(session, settings)
    days = prefs.study_days_per_week
    return course_fit(
        current.subjects,
        current.semesters,
        current.today,
        current.course_end,
        current.plan,
        prefs.study_minutes_per_week,
        lambda minutes: pace_for_minutes(minutes, days, settings),
        current.uses_measured_pace,
    )
