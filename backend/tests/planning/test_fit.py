from datetime import date

import pytest

from studyrun.models.db import AttemptStatus
from studyrun.planning import fit as fit_module
from studyrun.planning.fit import Fit, course_fit, unresolved
from studyrun.planning.planner import PlanSubject, plan

TODAY = date(2026, 11, 24)
SEMESTERS = {"3a": date(2026, 4, 1), "4a": date(2026, 10, 1)}
COURSE_END = date(2027, 3, 31)


def subject(
    id, effort, *, earliest="3a", recommended=None, sittings=(date(2027, 2, 14),), attempts=()
):
    return PlanSubject(
        id=id,
        name=f"Fach {id}",
        earliest_semester=earliest,
        recommended_semester=recommended,
        not_before=None,
        sittings=list(sittings),
        effort_items=effort,
        attempts=list(attempts),
    )


def formula(minutes):
    return minutes / 36


def fit(subjects, minutes, *, course_end=COURSE_END, measured=None, monkeypatch=None):
    pace = measured if measured is not None else formula(minutes)
    current = plan(subjects, SEMESTERS, TODAY, pace, course_end)
    calls: list[float] = []
    if monkeypatch is not None:

        def counted(*args):
            calls.append(args[3])
            return plan(*args)

        monkeypatch.setattr(fit_module, "plan", counted)
    result = course_fit(
        subjects,
        SEMESTERS,
        TODAY,
        course_end,
        current,
        minutes,
        formula,
        measured is not None,
    )
    return result, calls


def no_fit(
    missing, needed=None, needed_pace=None, *, minutes=300, late=(), course_end=COURSE_END, **extra
):
    return Fit(
        fits=False,
        course_end=course_end,
        missing=list(missing),
        late_attempts=list(late),
        study_minutes_per_week=minutes,
        needed_minutes_per_week=needed,
        needed_pace_per_day=needed_pace,
        uses_measured_pace=extra.get("measured", False),
    )


STEPS = range(60, 3001, 30)


def test_a_plan_that_fits_needs_no_search(monkeypatch):
    result, calls = fit([subject(1, 820)], 360, monkeypatch=monkeypatch)
    assert result == Fit(
        fits=True,
        course_end=COURSE_END,
        missing=[],
        late_attempts=[],
        study_minutes_per_week=360,
        needed_minutes_per_week=None,
        needed_pace_per_day=None,
        uses_measured_pace=False,
    )
    assert calls == []


def test_finds_the_smallest_half_hour_step_that_fits():
    result, _ = fit([subject(1, 820)], 300)
    assert result == no_fit(["Fach 1"], 360, pytest.approx(10.0))


def test_nothing_up_to_fifty_hours_fits(monkeypatch):
    result, calls = fit([subject(1, 100_000)], 300, monkeypatch=monkeypatch)
    assert result == no_fit(["Fach 1"])
    assert calls == [pytest.approx(formula(m)) for m in STEPS]


def test_a_setting_beyond_thirty_hours_is_searched_up_to_fifty():
    result, _ = fit([subject(1, 5000)], 1800)
    assert result == no_fit(["Fach 1"], 2220, pytest.approx(2220 / 36), minutes=1800)


def test_measured_pace_needs_the_time_whose_formula_pace_fits():
    result, _ = fit([subject(1, 820)], 300, measured=5.0)
    assert result == no_fit(["Fach 1"], 360, pytest.approx(10.0), measured=True)


def test_applying_the_needed_time_keeps_the_suggestion():
    first, _ = fit([subject(1, 820)], 300, measured=5.0)
    assert first.needed_minutes_per_week is not None
    again, _ = fit([subject(1, 820)], first.needed_minutes_per_week, measured=5.0)
    assert (again.needed_minutes_per_week, again.needed_pace_per_day) == (
        first.needed_minutes_per_week,
        first.needed_pace_per_day,
    )


def test_a_setting_that_would_fit_by_formula_still_counts_the_measured_pace():
    by_formula = plan([subject(1, 650)], SEMESTERS, TODAY, formula(300), COURSE_END)
    assert unresolved(by_formula, COURSE_END) == ([], [])
    result, _ = fit([subject(1, 650)], 300, measured=5.0)
    assert result == no_fit(["Fach 1"], 300, pytest.approx(300 / 36), measured=True)


def test_late_attempts_are_reported_but_do_not_block_the_search():
    subjects = [
        subject(1, 10, attempts=[(date(2027, 5, 16), AttemptStatus.registered)]),
        subject(2, 950),
    ]
    result, _ = fit(subjects, 300)
    assert result == no_fit(["Fach 2"], 420, pytest.approx(420 / 36), late=["Fach 1"])


def test_only_late_attempts_need_no_more_time(monkeypatch):
    subjects = [subject(1, 10, attempts=[(date(2027, 5, 16), AttemptStatus.planned)])]
    result, calls = fit(subjects, 300, monkeypatch=monkeypatch)
    assert result == no_fit([], late=["Fach 1"])
    assert calls == []


def test_a_faster_pace_can_break_a_plan_so_the_search_starts_at_the_smallest_step():
    early, late = date(2027, 1, 17), date(2027, 2, 14)
    subjects = [
        subject(1, 400, recommended=3, sittings=(early, late)),
        subject(2, 10, recommended=4, sittings=(early,)),
    ]
    assert unresolved(plan(subjects, SEMESTERS, TODAY, formula(3000), COURSE_END), COURSE_END)[0]
    result, _ = fit(subjects, 300)
    assert result == no_fit(["Fach 2"], 180, pytest.approx(5.0))


def test_unresolved_separates_late_attempts_and_skips_unplannable_or_done_subjects():
    subjects = [
        subject(1, 10),
        subject(2, 10, attempts=[(date(2027, 5, 16), AttemptStatus.registered)]),
        subject(3, 10, earliest="9a"),
        subject(4, 10, sittings=()),
        subject(5, 10, attempts=[(date(2026, 10, 1), AttemptStatus.passed)]),
        subject(6, 10, sittings=(date(2027, 2, 21),)),
    ]
    result = plan(subjects, SEMESTERS, TODAY, 10.0, COURSE_END)
    assert unresolved(result, COURSE_END) == ([6], [2])
    assert unresolved(result, None) == ([6], [])


def test_without_course_end_only_feasibility_counts():
    result, _ = fit([subject(1, 820)], 300, course_end=None)
    assert result == no_fit(["Fach 1"], 360, pytest.approx(10.0), course_end=None)
