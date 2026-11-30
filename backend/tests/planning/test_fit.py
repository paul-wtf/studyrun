from datetime import date

import pytest

from studyrun.models.db import AttemptStatus
from studyrun.planning.fit import Fit, course_fit, missing_subjects
from studyrun.planning.planner import PlanSubject, plan

TODAY = date(2026, 11, 24)
SEMESTERS = {"3a": date(2026, 4, 1), "4a": date(2026, 10, 1)}
COURSE_END = date(2027, 3, 31)


def subject(id, effort, *, earliest="3a", sittings=(date(2027, 2, 14),), attempts=()):
    return PlanSubject(
        id=id,
        name=f"Fach {id}",
        earliest_semester=earliest,
        recommended_semester=None,
        not_before=None,
        sittings=list(sittings),
        effort_items=effort,
        attempts=list(attempts),
    )


class Pace:
    def __init__(self):
        self.calls: list[int] = []

    def __call__(self, minutes):
        self.calls.append(minutes)
        return minutes / 36


def fit(subjects, minutes, course_end=COURSE_END):
    pace = Pace()
    current = plan(subjects, SEMESTERS, TODAY, minutes / 36, course_end)
    result = course_fit(subjects, SEMESTERS, TODAY, course_end, current, minutes, pace)
    return result, pace.calls


def test_a_plan_that_fits_needs_no_search():
    result, calls = fit([subject(1, 820)], 360)
    assert result == Fit(fits=True, course_end=COURSE_END, missing=[], needed_minutes_per_week=None)
    assert calls == []


def test_finds_the_smallest_half_hour_step_that_fits():
    result, calls = fit([subject(1, 820)], 300)
    assert result == Fit(
        fits=False, course_end=COURSE_END, missing=["Fach 1"], needed_minutes_per_week=360
    )
    assert all(m % 30 == 0 and 300 < m <= 1800 for m in calls)


def test_steps_start_above_an_uneven_setting():
    result, _ = fit([subject(1, 820)], 345)
    assert result.needed_minutes_per_week == 360


def test_nothing_up_to_thirty_hours_fits():
    result, calls = fit([subject(1, 100_000)], 300)
    assert result == Fit(
        fits=False, course_end=COURSE_END, missing=["Fach 1"], needed_minutes_per_week=None
    )
    assert calls == [1800]


def test_a_setting_beyond_thirty_hours_is_not_searched():
    result, calls = fit([subject(1, 100_000)], 1800)
    assert (result.fits, result.needed_minutes_per_week, calls) == (False, None, [])


@pytest.mark.parametrize("effort", [900, 1500, 2000, 3000, 4000])
def test_bisection_matches_a_linear_scan_with_few_planner_calls(effort):
    subjects = [subject(1, effort)]
    result, calls = fit(subjects, 60)
    linear = next(
        m
        for m in range(90, 1801, 30)
        if not missing_subjects(plan(subjects, SEMESTERS, TODAY, m / 36, COURSE_END), COURSE_END)
    )
    assert result.needed_minutes_per_week == linear
    assert len(calls) <= 7


def test_missing_counts_open_attempts_but_not_unplannable_or_done_subjects():
    subjects = [
        subject(1, 10),
        subject(2, 10, attempts=[(date(2027, 5, 16), AttemptStatus.registered)]),
        subject(3, 10, earliest="9a"),
        subject(4, 10, sittings=()),
        subject(5, 10, attempts=[(date(2026, 10, 1), AttemptStatus.passed)]),
        subject(6, 10, sittings=(date(2027, 2, 21),)),
    ]
    result = plan(subjects, SEMESTERS, TODAY, 10.0, COURSE_END)
    assert missing_subjects(result, COURSE_END) == [2, 6]
    assert missing_subjects(result, None) == [6]


def test_without_course_end_only_feasibility_counts():
    result, _ = fit([subject(1, 820)], 300, course_end=None)
    assert result == Fit(
        fits=False, course_end=None, missing=["Fach 1"], needed_minutes_per_week=360
    )
