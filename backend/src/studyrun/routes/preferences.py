from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.config import MAX_STUDY_MINUTES, MIN_STUDY_MINUTES, Settings
from studyrun.models.db import Preferences
from studyrun.planning import (
    effective_course_end,
    latest_course_end,
    local_today,
    semester_starts,
)
from studyrun.routes.modules import Session
from studyrun.routes.runs import AppSettings, Now
from studyrun.study.target import get_preferences, new_per_study_day, pace_per_day

router = APIRouter()


class PreferencesOut(BaseModel):
    study_minutes_per_week: int
    study_days_per_week: int
    new_per_study_day: int
    pace_per_day: float
    course_end: date | None
    effective_course_end: date | None


class PreferencesIn(BaseModel):
    study_minutes_per_week: int | None = None
    study_days_per_week: int | None = None
    course_end: date | None = None


async def _out(session: AsyncSession, prefs: Preferences, settings: Settings) -> PreferencesOut:
    return PreferencesOut(
        study_minutes_per_week=prefs.study_minutes_per_week,
        study_days_per_week=prefs.study_days_per_week,
        new_per_study_day=new_per_study_day(prefs, settings),
        pace_per_day=pace_per_day(prefs, settings),
        course_end=prefs.course_end,
        effective_course_end=effective_course_end(prefs, await semester_starts(session)),
    )


@router.get("/preferences")
async def read_preferences(session: Session, settings: AppSettings) -> PreferencesOut:
    return await _out(session, await get_preferences(session, settings), settings)


@router.put("/preferences")
async def update_preferences(
    body: PreferencesIn, session: Session, settings: AppSettings, now: Now
) -> PreferencesOut:
    minutes, days = body.study_minutes_per_week, body.study_days_per_week
    if minutes is not None and not MIN_STUDY_MINUTES <= minutes <= MAX_STUDY_MINUTES:
        raise HTTPException(
            422,
            f"Die Lernzeit muss zwischen {MIN_STUDY_MINUTES} und {MAX_STUDY_MINUTES} "
            "Minuten liegen.",
        )
    if days is not None and not 1 <= days <= 7:
        raise HTTPException(422, "Die Lerntage müssen zwischen 1 und 7 liegen.")
    today = local_today(settings, now)
    if body.course_end is not None and body.course_end <= today:
        raise HTTPException(422, "Das Lehrgangsende muss nach dem heutigen Tag liegen.")
    if body.course_end is not None and body.course_end > latest_course_end(today):
        raise HTTPException(422, "Das Lehrgangsende darf höchstens zehn Jahre entfernt liegen.")
    prefs = await get_preferences(session, settings)
    if minutes is not None:
        prefs.study_minutes_per_week = minutes
    if days is not None:
        prefs.study_days_per_week = days
    if "course_end" in body.model_fields_set:
        prefs.course_end = body.course_end
    await session.flush()
    return await _out(session, prefs, settings)
