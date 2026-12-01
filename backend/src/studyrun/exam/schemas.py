from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel

TaskKind = Literal["error_text", "written"]
ErrorKind = Literal["spelling", "punctuation", "grammar"]

POINTS_TOLERANCE = 0.05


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


def _points(value: float) -> str:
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


def _check_task(task: BlueprintTask) -> None:
    name = f"„{task.title}“"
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
                f"Die Kriterien von Aufgabe {name} ergeben {_points(criteria_sum)} statt "
                f"{_points(task.points)} Punkte."
            )
        if task.kind == "error_text" and alternative.has_material:
            _check_error_text(name, alternative)


def check_blueprint(blueprint: Blueprint) -> Blueprint:
    if blueprint.duration_minutes <= 0:
        raise BlueprintInvalid("Die Musterklausur nennt keine Bearbeitungszeit.")
    if not blueprint.tasks:
        raise BlueprintInvalid("In der Musterklausur wurden keine Aufgaben gefunden.")
    if len({task.key for task in blueprint.tasks}) != len(blueprint.tasks):
        raise BlueprintInvalid("Zwei Aufgaben haben denselben Schlüssel.")
    task_sum = sum(task.points for task in blueprint.tasks)
    if not _same(task_sum, blueprint.total_points):
        raise BlueprintInvalid(
            f"Die Aufgaben ergeben {_points(task_sum)} statt "
            f"{_points(blueprint.total_points)} Punkte."
        )
    for task in blueprint.tasks:
        _check_task(task)
    return blueprint
