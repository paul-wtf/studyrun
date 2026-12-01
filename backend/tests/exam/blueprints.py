from __future__ import annotations

from typing import Any

from content.pdfs import build_pdf
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.exam.schemas import (
    Alternative,
    Blueprint,
    BlueprintTask,
    Criterion,
    TextError,
    TextLine,
)
from studyrun.models.db import BlueprintStatus, ExamBlueprint, Subject


def criteria(*points: float) -> list[Criterion]:
    return [Criterion(criterion=f"Kriterium {n}", points=p) for n, p in enumerate(points, 1)]


def error_task(**overrides: Any) -> BlueprintTask:
    alternative = Alternative(
        key="a1",
        title="Fehlertext",
        instructions="Jede Zeile enthält höchstens zwei Fehler.",
        material="Der Igel lauft über die Wiese\nEr sucht nach Käfern, und Würmern.",
        expected="Der Igel läuft über die Wiese.\nEr sucht nach Käfern und Würmern.",
        criteria=criteria(4),
        lines=[
            TextLine(text="Der Igel lauft über die Wiese", errors=2),
            TextLine(text="Er sucht nach Käfern, und Würmern.", errors=1),
        ],
        errors=[
            TextError(line=1, wrong="lauft", right="läuft", kind="spelling"),
            TextError(line=1, wrong="Wiese", right="Wiese.", kind="punctuation"),
            TextError(line=2, wrong="Käfern,", right="Käfern", kind="punctuation"),
        ],
    )
    fields: dict[str, Any] = {
        "key": "a",
        "title": "Fehler korrigieren",
        "points": 4,
        "kind": "error_text",
        "instructions": "Korrigieren Sie die Fehler im Text.",
        "alternatives": [alternative],
    }
    return BlueprintTask(**{**fields, **overrides})


def written_task(**overrides: Any) -> BlueprintTask:
    alternatives = [
        Alternative(
            key=key,
            title=title,
            instructions=f"Schreiben Sie einen {title}.",
            material=f"Erfundenes Material für {title}.",
            expected=f"Erwartete Lösung für {title}.",
            criteria=criteria(10, 4.5, 1.5),
            lines=[],
            errors=[],
        )
        for key, title in (("b1", "Bericht"), ("b2", "Vorgangsbeschreibung"))
    ]
    fields: dict[str, Any] = {
        "key": "b",
        "title": "Bericht oder Vorgangsbeschreibung",
        "points": 16,
        "kind": "written",
        "instructions": "Lesen Sie das Material.",
        "alternatives": alternatives,
    }
    return BlueprintTask(**{**fields, **overrides})


def blueprint(**overrides: Any) -> Blueprint:
    fields: dict[str, Any] = {
        "duration_minutes": 90,
        "total_points": 20,
        "estimated_criteria": False,
        "tasks": [error_task(), written_task()],
    }
    return Blueprint(**{**fields, **overrides})


async def make_blueprint(
    session: AsyncSession,
    subject: Subject,
    *,
    guide: bool = True,
    status: BlueprintStatus = BlueprintStatus.pending,
    **fields: Any,
) -> ExamBlueprint:
    row = ExamBlueprint(
        subject_id=subject.id,
        exam_pdf=build_pdf(2),
        guide_pdf=build_pdf(1) if guide else None,
        status=status,
        **fields,
    )
    session.add(row)
    await session.flush()
    return row
