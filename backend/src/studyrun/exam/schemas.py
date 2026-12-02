from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel

TaskKind = Literal["error_text", "written"]
ErrorKind = Literal["spelling", "punctuation", "grammar"]

POINTS_TOLERANCE = 0.05
# Keys end up in String(64) columns and in URL paths; points in Numeric(6, 1).
KEY_MAX_CHARS = 64
MAX_TOTAL_POINTS = 10_000
MAX_DURATION_MINUTES = 600


class Criterion(BaseModel):
    criterion: str
    points: float


class TextLine(BaseModel):
    text: str
    errors: int


class TextError(BaseModel):
    line: int
    wrong: str
    right: str
    kind: ErrorKind


class Alternative(BaseModel):
    key: str
    title: str
    instructions: str
    material: str
    expected: str
    criteria: list[Criterion]
    lines: list[TextLine]
    errors: list[TextError]

    @property
    def has_material(self) -> bool:
        return bool(self.material.strip())


class BlueprintTask(BaseModel):
    key: str
    title: str
    points: float
    kind: TaskKind
    instructions: str
    alternatives: list[Alternative]


class Blueprint(BaseModel):
    duration_minutes: int
    total_points: float
    estimated_criteria: bool
    tasks: list[BlueprintTask]


class BlueprintInvalid(Exception):
    def __init__(self, message_de: str) -> None:
        super().__init__(message_de)
        self.message_de = message_de


def format_points(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _same(a: float, b: float) -> bool:
    return abs(a - b) < POINTS_TOLERANCE


def _check_error_text(name: str, alternative: Alternative) -> None:
    if not alternative.lines or not alternative.errors:
        raise BlueprintInvalid(f"Der Fehlertext in Aufgabe {name} hat keine Zeilen oder Fehler.")
    lines = alternative.lines
    if any(not 1 <= error.line <= len(lines) for error in alternative.errors):
        raise BlueprintInvalid(f"Ein Fehler in Aufgabe {name} verweist auf eine fehlende Zeile.")
    per_line = Counter(error.line for error in alternative.errors)
    for number, line in enumerate(lines, start=1):
        if line.errors != per_line[number]:
            raise BlueprintInvalid(
                f"In Aufgabe {name} passt die Fehlerzahl von Zeile {number} nicht zur Fehlerliste."
            )
    for error in alternative.errors:
        if error.wrong not in lines[error.line - 1].text:
            raise BlueprintInvalid(
                f"In Aufgabe {name} steht „{error.wrong}“ nicht in Zeile {error.line}."
            )


def _usable_key(key: str) -> bool:
    return bool(key.strip()) and len(key) <= KEY_MAX_CHARS and "/" not in key


def _check_task(task: BlueprintTask) -> None:
    name = f"„{task.title}“"
    if not _usable_key(task.key):
        raise BlueprintInvalid(f"Aufgabe {name} hat keinen brauchbaren Schlüssel.")
    if not all(_usable_key(alt.key) for alt in task.alternatives):
        raise BlueprintInvalid(
            f"Eine Variante von Aufgabe {name} hat keinen brauchbaren Schlüssel."
        )
    if task.points <= 0:
        raise BlueprintInvalid(f"Aufgabe {name} hat keine Punkte.")
    if not task.alternatives:
        raise BlueprintInvalid(f"Aufgabe {name} hat keine Aufgabenstellung.")
    if len({alt.key for alt in task.alternatives}) != len(task.alternatives):
        raise BlueprintInvalid(f"Zwei Varianten von Aufgabe {name} haben denselben Schlüssel.")
    if not any(alt.has_material for alt in task.alternatives):
        raise BlueprintInvalid(f"Zu Aufgabe {name} fehlt das Material.")
    for alternative in task.alternatives:
        if not alternative.criteria or any(c.points <= 0 for c in alternative.criteria):
            raise BlueprintInvalid(f"Aufgabe {name} hat Kriterien ohne Punkte.")
        criteria_sum = sum(c.points for c in alternative.criteria)
        if not _same(criteria_sum, task.points):
            raise BlueprintInvalid(
                f"Die Kriterien von Aufgabe {name} ergeben {format_points(criteria_sum)} statt "
                f"{format_points(task.points)} Punkte."
            )
        if task.kind == "error_text" and alternative.has_material:
            _check_error_text(name, alternative)


def stored_task(data: dict[str, Any]) -> BlueprintTask:
    alternatives = [{"lines": [], "errors": [], **alt} for alt in data["alternatives"]]
    return BlueprintTask.model_validate({**data, "alternatives": alternatives})


class Variant(BaseModel):
    instructions: str
    material: str
    expected: str
    criteria: list[Criterion]
    lines: list[TextLine]
    errors: list[TextError]


def check_variant(task: BlueprintTask, alternative_key: str, variant: Variant) -> Alternative:
    title = next(alt.title for alt in task.alternatives if alt.key == alternative_key)
    alternative = Alternative(key=alternative_key, title=title, **variant.model_dump())
    _check_task(task.model_copy(update={"alternatives": [alternative]}))
    return alternative


MarkKind = Literal["spelling", "punctuation", "grammar", "expression", "content"]


class CriterionGrade(BaseModel):
    awarded: float
    comment: str


class MarkedError(BaseModel):
    quote: str
    correction: str
    kind: MarkKind


class WrittenGrading(BaseModel):
    criteria: list[CriterionGrade]
    marked_errors: list[MarkedError]
    transcript: str
    feedback: str


class ErrorCheck(BaseModel):
    number: int
    corrected: bool


class ErrorTextGrading(BaseModel):
    criteria: list[CriterionGrade]
    errors: list[ErrorCheck]
    introduced: list[MarkedError]
    feedback: str


def check_blueprint(blueprint: Blueprint) -> Blueprint:
    if blueprint.duration_minutes <= 0:
        raise BlueprintInvalid("Die Musterklausur nennt keine Bearbeitungszeit.")
    if blueprint.duration_minutes > MAX_DURATION_MINUTES:
        raise BlueprintInvalid(
            f"Die Bearbeitungszeit ist länger als {MAX_DURATION_MINUTES} Minuten."
        )
    if not blueprint.tasks:
        raise BlueprintInvalid("In der Musterklausur wurden keine Aufgaben gefunden.")
    if blueprint.total_points <= 0:
        raise BlueprintInvalid("Die Musterklausur nennt keine Punktzahl.")
    if blueprint.total_points > MAX_TOTAL_POINTS:
        raise BlueprintInvalid("Die Musterklausur hat mehr als 10.000 Punkte.")
    if len({task.key for task in blueprint.tasks}) != len(blueprint.tasks):
        raise BlueprintInvalid("Zwei Aufgaben haben denselben Schlüssel.")
    task_sum = sum(task.points for task in blueprint.tasks)
    if not _same(task_sum, blueprint.total_points):
        raise BlueprintInvalid(
            f"Die Aufgaben ergeben {format_points(task_sum)} statt "
            f"{format_points(blueprint.total_points)} Punkte."
        )
    for task in blueprint.tasks:
        _check_task(task)
    return blueprint
