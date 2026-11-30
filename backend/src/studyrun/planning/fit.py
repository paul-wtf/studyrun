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
    needed_minutes_per_week: int | None


def missing_subjects(result: Plan, course_end: date | None) -> list[int]:
    return [
        e.subject_id
        for e in result.entries
        if e.state in ("open", "planned", "registered")
        and (
            e.sitting is None
            or not e.feasible
            or (course_end is not None and e.sitting > course_end)
        )
    ]


def course_fit(
    subjects: list[PlanSubject],
    semesters: dict[str, date],
    today: date,
    course_end: date | None,
    current: Plan,
    minutes: int,
    pace_for: Callable[[int], float],
) -> Fit:
    names = {s.id: s.name for s in subjects}
    missing = [names[i] for i in missing_subjects(current, course_end)]
    if not missing:
        return Fit(True, course_end, [], None)

    def fits(m: int) -> bool:
        result = plan(subjects, semesters, today, pace_for(m), course_end)
        return not missing_subjects(result, course_end)

    steps = list(range((minutes // STEP_MINUTES + 1) * STEP_MINUTES, MAX_MINUTES + 1, STEP_MINUTES))
    if not steps or not fits(steps[-1]):
        return Fit(False, course_end, missing, None)
    low, high = 0, len(steps) - 1
    while low < high:
        middle = (low + high) // 2
        if fits(steps[middle]):
            high = middle
        else:
            low = middle + 1
    return Fit(False, course_end, missing, steps[low])
