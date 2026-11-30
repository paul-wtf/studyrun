from __future__ import annotations

import math
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from studyrun.ai.clock import local_day_bounds
from studyrun.config import ITEM_MINUTES, ITEM_MIX, Settings
from studyrun.models.db import Preferences, ReviewLog


async def get_preferences(session: AsyncSession, settings: Settings) -> Preferences:
    prefs = await session.get(Preferences, 1)
    if prefs is not None:
        return prefs
    await session.execute(
        insert(Preferences)
        .values(
            id=1,
            study_minutes_per_week=settings.study_minutes_per_week,
            study_days_per_week=settings.weekly_goal_days,
        )
        .on_conflict_do_nothing()
    )
    return await session.get_one(Preferences, 1)


def avg_item_minutes() -> float:
    return sum(share * ITEM_MINUTES[kind] for kind, share in ITEM_MIX.items())


def _new_per_day(minutes: int, days: int, settings: Settings) -> int:
    per_item = (1 + settings.review_factor) * avg_item_minutes()
    return max(1, math.floor(minutes / days / per_item))


def new_per_study_day(prefs: Preferences, settings: Settings) -> int:
    return _new_per_day(prefs.study_minutes_per_week, prefs.study_days_per_week, settings)


def pace_for_minutes(minutes: int, days: int, settings: Settings) -> float:
    return _new_per_day(minutes, days, settings) * days / 7


def pace_per_day(prefs: Preferences, settings: Settings) -> float:
    return pace_for_minutes(prefs.study_minutes_per_week, prefs.study_days_per_week, settings)


async def today_new_count(session: AsyncSession, settings: Settings, now: datetime) -> int:
    start, end = local_day_bounds(now, settings.timezone)
    earlier = aliased(ReviewLog)
    stmt = select(func.count(func.distinct(ReviewLog.item_id))).where(
        ReviewLog.answered_at >= start,
        ReviewLog.answered_at < end,
        ~select(earlier.id)
        .where(earlier.item_id == ReviewLog.item_id, earlier.answered_at < start)
        .exists(),
    )
    return await session.scalar(stmt) or 0
