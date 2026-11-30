from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from studyrun.config import MAX_STUDY_MINUTES, MIN_STUDY_MINUTES
from studyrun.planning.planner import Plan, PlanSubject, plan

STEP_MINUTES = 30


@dataclass(frozen=True)
class Fit:
    fits: bool
    course_end: date | None
    missing: list[str]
    late_attempts: list[str]
    study_minutes_per_week: int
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
    minutes: int,
    formula: Callable[[int], float],
    uses_measured_pace: bool,
) -> Fit:
    names = {s.id: s.name for s in subjects}
    missing_ids, late_ids = unresolved(current, course_end)

    def fits(m: int) -> bool:
        result = plan(subjects, semesters, today, formula(m), course_end)
        return not unresolved(result, course_end)[0]

    # The planner gives each subject its earliest feasible sitting, so a faster pace can block
    # a month another subject needs: a plan that fits at one step may not fit at the next.
    steps = range(MIN_STUDY_MINUTES, MAX_STUDY_MINUTES + 1, STEP_MINUTES)
    needed = next((m for m in steps if fits(m)), None) if missing_ids else None
    return Fit(
        fits=not missing_ids and not late_ids,
        course_end=course_end,
        missing=[names[i] for i in missing_ids],
        late_attempts=[names[i] for i in late_ids],
        study_minutes_per_week=minutes,
        needed_minutes_per_week=needed,
        needed_pace_per_day=formula(needed) if needed is not None else None,
        uses_measured_pace=uses_measured_pace,
    )
