from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from helpers import make_chapter, make_item, make_module

from studyrun.config import Settings
from studyrun.models.db import Preferences, ReviewLog
from studyrun.study.target import get_preferences, new_per_study_day, pace_per_day, today_new_count

BERLIN = ZoneInfo("Europe/Berlin")


def berlin(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=BERLIN).astimezone(UTC)


def prefs(minutes: int, days: int) -> Preferences:
    return Preferences(id=1, study_minutes_per_week=minutes, study_days_per_week=days)


@pytest.mark.parametrize(
    ("minutes", "days", "target"),
    [(360, 4, 17), (60, 7, 1), (60, 1, 11), (3000, 7, 82), (200, 7, 5)],
)
def test_new_per_study_day(minutes, days, target):
    assert new_per_study_day(prefs(minutes, days), Settings()) == target


def test_pace_spreads_the_target_over_the_week():
    assert pace_per_day(prefs(360, 4), Settings()) == pytest.approx(17 * 4 / 7)
    assert pace_per_day(prefs(60, 7), Settings()) == pytest.approx(1.0)


def test_review_factor_comes_from_settings():
    assert new_per_study_day(prefs(360, 4), Settings(review_factor=0)) == 86


async def test_default_preferences_follow_the_weekly_goal(db_session):
    created = await get_preferences(db_session, Settings(weekly_goal_days=3))
    assert (created.study_minutes_per_week, created.study_days_per_week) == (360, 3)
    assert (await get_preferences(db_session, Settings())).study_days_per_week == 3


async def first_answer(db_session, chapter, *times):
    item = await make_item(db_session, chapter)
    for at in times:
        db_session.add(ReviewLog(item_id=item.id, rating=3, correct=True, answered_at=at))
    await db_session.flush()
    return item


async def test_today_counts_items_first_answered_on_the_berlin_day(db_session):
    chapter = await make_chapter(db_session, await make_module(db_session))
    await first_answer(db_session, chapter, berlin(22, 23, 30), berlin(23, 9))
    await first_answer(db_session, chapter, berlin(22, 23, 30))
    await first_answer(db_session, chapter, berlin(23, 0, 10))
    await first_answer(db_session, chapter, berlin(23, 23, 30), berlin(23, 23, 40))
    await first_answer(db_session, chapter, berlin(24, 0, 10))
    settings = Settings()

    assert await today_new_count(db_session, settings, berlin(22, 23, 50)) == 2
    assert await today_new_count(db_session, settings, berlin(23, 0, 20)) == 2
    assert await today_new_count(db_session, settings, berlin(24, 0, 20)) == 1
