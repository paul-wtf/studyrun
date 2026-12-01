from datetime import date

from studyrun.planning import assumed_sittings, default_course_end

L21 = {
    "3a": date(2026, 4, 1),
    "3b": date(2026, 7, 1),
    "4a": date(2026, 10, 1),
    "4b": date(2027, 1, 1),
    "5a": date(2027, 4, 1),
    "5b": date(2027, 7, 1),
    "6a": date(2027, 10, 1),
    "6b": date(2028, 1, 1),
    "7a": date(2028, 4, 1),
    "7b": date(2028, 7, 1),
}


def test_course_ends_one_semester_after_the_last_start():
    assert default_course_end(L21) == date(2028, 9, 30)


def test_course_end_follows_the_dates_not_the_labels():
    semesters = {"9b": date(2030, 1, 1), "10a": date(2030, 7, 1), "9a": date(2029, 7, 1)}
    assert default_course_end(semesters) == date(2030, 12, 31)


def test_uneven_semester_starts_add_the_gap_in_days():
    semesters = {"1a": date(2026, 4, 3), "1b": date(2026, 7, 1)}
    assert default_course_end(semesters) == date(2026, 9, 27)


def test_course_end_needs_two_semesters():
    assert default_course_end({}) is None
    assert default_course_end({"3a": date(2026, 4, 1)}) is None


DEUTSCH = [
    date(2026, 11, 8),
    date(2027, 1, 31),
    date(2027, 5, 9),
    date(2027, 7, 18),
    date(2027, 11, 7),
    date(2028, 2, 6),
]


def test_last_year_repeats_52_weeks_later_up_to_the_course_end():
    assert assumed_sittings(DEUTSCH, date(2028, 9, 30)) == [date(2028, 5, 7), date(2028, 7, 16)]


def test_pattern_repeats_until_the_course_end():
    published = [date(2026, 3, 15), date(2026, 9, 13)]
    assert assumed_sittings(published, date(2028, 3, 31)) == [
        date(2027, 3, 14),
        date(2027, 9, 12),
        date(2028, 3, 12),
    ]


def test_no_assumption_when_the_published_plan_reaches_the_course_end():
    assert assumed_sittings(DEUTSCH, date(2028, 2, 6)) == []
    assert assumed_sittings(DEUTSCH, date(2027, 9, 30)) == []


def test_no_assumption_without_course_end_or_sittings():
    assert assumed_sittings(DEUTSCH, None) == []
    assert assumed_sittings([], date(2028, 9, 30)) == []


def test_assumed_sittings_skip_months_that_already_have_one():
    published = [date(2027, 2, 8), date(2028, 2, 6)]
    assert assumed_sittings(published, date(2029, 12, 31)) == [date(2029, 2, 4)]


def test_assumed_sittings_stop_at_the_last_representable_day():
    assumed = assumed_sittings([date(9997, 3, 15), date(9997, 9, 13)], date.max)
    assert assumed == [date(9998, 3, 14), date(9998, 9, 12), date(9999, 3, 13), date(9999, 9, 11)]
