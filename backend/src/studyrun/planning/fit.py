from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from studyrun.planning.planner import Plan, PlanSubject, plan

STEP_MINUTES = 30
MAX_MINUTES = 1800


@dataclass(frozen=True)
class Fit:
    fits: bool
    course_end: date | None
    missing: list[str]
    late_attempts: list[str]
    needed_minutes_per_week: int | None
    needed_pace_per_day: float | None
    uses_measured_pace: bool


def unresolved(result: Plan, course_end: date | None) -> tuple[list[int], list[int]]:
    missing: list[int] = []
    late: list[int] = []
    for e in result.entries:
        if e.state not in ("open", "planned", "registered"):
            continue
        if (
            e.state != "open"
            and course_end is not None
            and e.sitting is not None
            and e.sitting > course_end
        ):
            late.append(e.subject_id)
        elif e.sitting is None or not e.feasible:
            missing.append(e.subject_id)
    return missing, late


def course_fit(
    subjects: list[PlanSubject],
    semesters: dict[str, date],
    today: date,
    course_end: date | None,
    current: Plan,
    plan_pace: float,
    minutes: int,
    formula: Callable[[int], float],
    uses_measured_pace: bool,
) -> Fit:
    names = {s.id: s.name for s in subjects}
    missing_ids, late_ids = unresolved(current, course_end)
    missing = [names[i] for i in missing_ids]
    late = [names[i] for i in late_ids]

    def pace(m: int) -> float:
        return plan_pace * formula(m) / formula(minutes)

    def result(needed: int | None) -> Fit:
        return Fit(
            fits=not missing and not late,
            course_end=course_end,
            missing=missing,
            late_attempts=late,
            needed_minutes_per_week=needed,
            needed_pace_per_day=pace(needed) if needed is not None else None,
            uses_measured_pace=uses_measured_pace,
        )

    def fits(m: int) -> bool:
        return not unresolved(plan(subjects, semesters, today, pace(m), course_end), course_end)[0]

    first = (minutes // STEP_MINUTES + 1) * STEP_MINUTES
    steps = list(range(first, MAX_MINUTES + 1, STEP_MINUTES))
    if not missing or not steps or not fits(steps[-1]):
        return result(None)
    low, high = 0, len(steps) - 1
    while low < high:
        middle = (low + high) // 2
        if fits(steps[middle]):
            high = middle
        else:
            low = middle + 1
    return result(steps[low])
