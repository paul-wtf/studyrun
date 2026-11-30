from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from studyrun.planning import current_fit, current_plan
from studyrun.planning.effort import subjects_with_items
from studyrun.planning.planner import ConflictKind, EntryState
from studyrun.routes.modules import Session
from studyrun.routes.runs import AppSettings, Now

router = APIRouter()


class PlanEntryOut(BaseModel):
    subject_id: int
    subject_name: str
    state: EntryState
    sitting: date | None
    register_by: date | None
    feasible: bool
    study_from: date | None
    study_until: date | None
    estimated: bool
    effort_items: int
    assumed_sitting: bool
    has_items: bool


class ConflictOut(BaseModel):
    subject_id: int
    subject_name: str
    kind: ConflictKind
    message: str


class FitOut(BaseModel):
    fits: bool
    course_end: date | None
    missing: list[str]
    late_attempts: list[str]
    study_minutes_per_week: int
    needed_minutes_per_week: int | None
    needed_pace_per_day: float | None
    uses_measured_pace: bool


class PlanOut(BaseModel):
    entries: list[PlanEntryOut]
    conflicts: list[ConflictOut]
    order: list[int]
    pace_per_day: float
    fit: FitOut


@router.get("/plan")
async def get_plan(session: Session, settings: AppSettings, now: Now) -> PlanOut:
    current = await current_plan(session, settings, now)
    fit = await current_fit(session, settings, current)
    with_items = await subjects_with_items(session)
    result = current.plan
    subjects = {s.id: s for s in current.subjects}
    return PlanOut(
        entries=[
            PlanEntryOut(
                subject_id=e.subject_id,
                subject_name=subjects[e.subject_id].name,
                state=e.state,
                sitting=e.sitting,
                register_by=e.register_by,
                feasible=e.feasible,
                study_from=e.study_from,
                study_until=e.study_until,
                estimated=subjects[e.subject_id].estimated,
                effort_items=subjects[e.subject_id].effort_items,
                assumed_sitting=e.assumed_sitting,
                has_items=e.subject_id in with_items,
            )
            for e in result.entries
        ],
        conflicts=[
            ConflictOut(
                subject_id=c.subject_id,
                subject_name=subjects[c.subject_id].name,
                kind=c.kind,
                message=c.message_de,
            )
            for c in result.conflicts
        ],
        order=result.order,
        pace_per_day=current.pace_per_day,
        fit=FitOut(
            fits=fit.fits,
            course_end=fit.course_end,
            missing=fit.missing,
            late_attempts=fit.late_attempts,
            study_minutes_per_week=fit.study_minutes_per_week,
            needed_minutes_per_week=fit.needed_minutes_per_week,
            needed_pace_per_day=fit.needed_pace_per_day,
            uses_measured_pace=fit.uses_measured_pace,
        ),
    )
