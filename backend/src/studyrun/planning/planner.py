from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from studyrun.models.db import AttemptStatus

REGISTRATION_DAYS = 21

EntryState = Literal[
    "open",
    "planned",
    "registered",
    "passed",
    "needs_result",
    "not_plannable",
    "sittings_pending",
]
ConflictKind = Literal[
    "no_feasible_sitting",
    "after_course_end",
    "two_in_month",
    "before_not_before",
    "estimated",
    "missing_semester",
    "planned_not_allowed",
    "squeezes_other",
    "needs_result",
]
Month = tuple[int, int]


@dataclass(frozen=True)
class PlanSubject:
    id: int
    name: str
    earliest_semester: str
    recommended_semester: int | None
    not_before: date | None
    sittings: list[date]
    effort_items: int
    attempts: list[tuple[date, AttemptStatus]] = field(default_factory=list)
    assumed_sittings: list[date] = field(default_factory=list)
    booklets: int = 0
    missing_booklets: int = 0
    estimated_items: int = 0

    @property
    def estimated(self) -> bool:
        return self.missing_booklets > 0


@dataclass
class PlanEntry:
    subject_id: int
    state: EntryState
    sitting: date | None = None
    register_by: date | None = None
    feasible: bool = False
    study_from: date | None = None
    study_until: date | None = None
    assumed_sitting: bool = False


@dataclass(frozen=True)
class Conflict:
    subject_id: int
    kind: ConflictKind
    message_de: str


@dataclass(frozen=True)
class Plan:
    entries: list[PlanEntry]
    order: list[int]
    conflicts: list[Conflict]


@dataclass(frozen=True)
class _Slot:
    subject_id: int
    study_from: date
    study_until: date
    feasible: bool


def _de(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def _month(d: date) -> Month:
    return d.year, d.month


_MONTHS_DE = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def _month_de(d: date) -> str:
    return f"{_MONTHS_DE[d.month - 1]} {d.year}"


def _count_de(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _estimate_de(s: PlanSubject) -> str:
    if s.booklets == 0:
        missing = "noch kein Heft"
    elif s.missing_booklets == 1:
        missing = "1 Heft fehlt noch"
    else:
        missing = f"{s.missing_booklets} Hefte fehlen noch"
    return f"Geschätzt: {missing} – {_count_de(s.estimated_items)} Fragen angenommen."


class _Planner:
    def __init__(
        self,
        subjects: list[PlanSubject],
        semesters: dict[str, date],
        today: date,
        pace: float,
        course_end: date | None,
    ) -> None:
        self.subjects = subjects
        self.semesters = semesters
        self.today = today
        self.course_end = course_end
        self.deadline = today + timedelta(days=REGISTRATION_DAYS)
        self.by_id = {s.id: s for s in subjects}
        self.days = {
            s.id: math.ceil(round(s.effort_items / pace, 6)) if s.effort_items > 0 else 0
            for s in subjects
        }
        self.entries = {s.id: PlanEntry(s.id, "open") for s in subjects}
        self.conflicts: list[Conflict] = []
        self.taken: dict[Month, str] = {}
        self.scheduled: dict[int, date] = {}
        self.lapsed: list[tuple[PlanSubject, date, str]] = []

    def names(self, subject_ids: list[int]) -> str:
        return ", ".join(self.by_id[i].name for i in subject_ids)

    def conflict(self, subject: PlanSubject, kind: ConflictKind, message: str) -> None:
        self.conflicts.append(Conflict(subject.id, kind, message))

    def unfit(self, subject: PlanSubject, message: str) -> None:
        if self.course_end is None:
            self.conflict(subject, "no_feasible_sitting", message)
        else:
            self.conflict(
                subject,
                "after_course_end",
                f"Passt nicht bis zum Lehrgangsende ({_de(self.course_end)}). {message}",
            )

    def check_course_end(self, subject: PlanSubject, sitting: date) -> None:
        if self.course_end is not None and sitting > self.course_end:
            self.conflict(
                subject,
                "after_course_end",
                f"Der Termin am {_de(sitting)} liegt nach dem Lehrgangsende "
                f"({_de(self.course_end)}).",
            )

    def schedule(self, subject: PlanSubject, sitting: date) -> None:
        self.scheduled[subject.id] = sitting
        self.taken.setdefault(_month(sitting), subject.name)
        self.entries[subject.id].sitting = sitting

    def layout(self, scheduled: dict[int, date]) -> list[_Slot]:
        slots: list[_Slot] = []
        cursor = self.today
        for subject_id in sorted(scheduled, key=lambda i: (scheduled[i], self.by_id[i].name, i)):
            until = cursor + timedelta(days=self.days[subject_id])
            slots.append(_Slot(subject_id, cursor, until, until <= scheduled[subject_id]))
            cursor = until
        return slots

    def try_sitting(self, subject_id: int, sitting: date) -> tuple[bool, list[int]]:
        before = [s.subject_id for s in self.layout(self.scheduled) if s.feasible]
        after = {
            s.subject_id: s.feasible for s in self.layout({**self.scheduled, subject_id: sitting})
        }
        return after[subject_id], [i for i in before if not after[i]]

    def fix_attempts(self) -> tuple[list[tuple[date, PlanSubject]], list[PlanSubject]]:
        fixed: list[tuple[date, PlanSubject, EntryState]] = []
        planned: list[tuple[date, PlanSubject]] = []
        open_: list[PlanSubject] = []
        unreported: list[tuple[date, PlanSubject]] = []
        for s in self.subjects:
            passed = [d for d, st in s.attempts if st == AttemptStatus.passed]
            registered = sorted(d for d, st in s.attempts if st == AttemptStatus.registered)
            upcoming = [d for d in registered if d >= self.today]
            chosen = sorted(
                d for d, st in s.attempts if st == AttemptStatus.planned and d >= self.today
            )
            if passed:
                fixed.append((max(passed), s, "passed"))
                continue
            past = [d for d in registered if d < self.today]
            if upcoming:
                fixed.append((upcoming[0], s, "registered"))
            elif registered:
                fixed.append((registered[-1], s, "needs_result"))
                past.remove(registered[-1])
            elif chosen:
                planned.append((chosen[0], s))
            else:
                open_.append(s)
            unreported += [(d, s) for d in past]

        for sitting, s, state in sorted(fixed, key=lambda f: (f[0], f[1].name, f[1].id)):
            entry = self.entries[s.id]
            entry.state, entry.sitting, entry.feasible = state, sitting, True
            if state == "registered":
                other = self.taken.get(_month(sitting))
                if other is not None:
                    self.conflict(
                        s,
                        "two_in_month",
                        f"Im {_month_de(sitting)} ist schon {other} angesetzt.",
                    )
                if s.not_before is not None and sitting < s.not_before:
                    self.conflict(
                        s,
                        "before_not_before",
                        f"Angemeldet für den {_de(sitting)}, möglich erst ab dem "
                        f"{_de(s.not_before)}.",
                    )
                self.check_course_end(s, sitting)
                self.schedule(s, sitting)
            else:
                self.taken.setdefault(_month(sitting), s.name)
        for sitting, s in unreported:
            self.taken.setdefault(_month(sitting), s.name)
            self.conflict(
                s, "needs_result", f"Für die Prüfung am {_de(sitting)} fehlt das Ergebnis."
            )
        return sorted(planned, key=lambda p: (p[0], p[1].name, p[1].id)), open_

    def planned_problem(self, s: PlanSubject, sitting: date) -> str | None:
        eligible = self.semesters.get(s.earliest_semester)
        if sitting < self.deadline:
            return f"Die Anmeldung war bis zum {_de(sitting - timedelta(REGISTRATION_DAYS))}"
        if eligible is None:
            return f"Für Semester {s.earliest_semester} fehlt das Startdatum"
        if sitting < eligible:
            return f"Das Fach ist erst ab Semester {s.earliest_semester} zugelassen"
        if s.not_before is not None and sitting < s.not_before:
            return f"Das Fach ist erst ab dem {_de(s.not_before)} möglich"
        other = self.taken.get(_month(sitting))
        if other is not None:
            return f"Im {_month_de(sitting)} ist schon {other} angesetzt"
        return None

    def keep_planned(self, planned: list[tuple[date, PlanSubject]]) -> list[PlanSubject]:
        replan: list[PlanSubject] = []
        for sitting, s in planned:
            problem = self.planned_problem(s, sitting)
            if problem is None:
                _, harmed = self.try_sitting(s.id, sitting)
                if harmed:
                    self.conflict(
                        s,
                        "squeezes_other",
                        f"Dein Termin für {s.name} macht die Vorbereitung auf "
                        f"{self.names(harmed)} zu knapp.",
                    )
                self.check_course_end(s, sitting)
                self.entries[s.id].state = "planned"
                self.schedule(s, sitting)
            else:
                self.lapsed.append((s, sitting, problem))
                replan.append(s)
        return replan

    def report_lapsed(self) -> None:
        for s, sitting, problem in self.lapsed:
            message = f"Der gewählte Termin {_de(sitting)} geht nicht mehr: {problem}."
            proposed = self.entries[s.id].sitting
            if proposed is not None:
                message += f" Vorgeschlagen ist jetzt der {_de(proposed)}."
            self.conflict(s, "planned_not_allowed", message)

    def candidates(self, s: PlanSubject, eligible: date) -> tuple[list[date], list[date]]:
        lower = max(eligible, self.deadline, s.not_before or eligible)
        upper = self.course_end or date.max
        possible = sorted({d for d in [*s.sittings, *s.assumed_sittings] if lower <= d <= upper})
        window = (
            self.semesters.get(f"{s.recommended_semester}a")
            if s.recommended_semester is not None
            else None
        )
        if window is None:
            return possible, []
        return [d for d in possible if d >= window], [d for d in possible if d < window]

    def propose(self, open_: list[PlanSubject]) -> None:
        queue: list[tuple[PlanSubject, date, list[date], list[date]]] = []
        for s in open_:
            entry = self.entries[s.id]
            eligible = self.semesters.get(s.earliest_semester)
            if eligible is None:
                entry.state = "not_plannable"
                self.conflict(
                    s,
                    "missing_semester",
                    f"Für Semester {s.earliest_semester} fehlt das Startdatum.",
                )
                continue
            preferred, earlier = self.candidates(s, eligible)
            if not preferred and not earlier:
                if self.course_end is None or not s.sittings:
                    entry.state = "sittings_pending"
                else:
                    self.unfit(s, "Bis dahin gibt es keinen möglichen Termin.")
                continue
            first_eligible = min(d for d in [*s.sittings, *s.assumed_sittings] if d >= eligible)
            queue.append((s, first_eligible, preferred, earlier))

        queue.sort(
            key=lambda q: (
                q[0].recommended_semester is None,
                q[0].recommended_semester or 0,
                q[1],
                q[0].name,
                q[0].id,
            )
        )
        for s, _, preferred, earlier in queue:
            self.choose(s, preferred, earlier)

    def choose(self, s: PlanSubject, preferred: list[date], earlier: list[date]) -> None:
        free = [d for d in earlier + preferred if _month(d) not in self.taken]
        if not free:
            self.unfit(
                s,
                "Kein freier Termin: Jeder mögliche Termin liegt in einem Monat, "
                "in dem schon eine Prüfung ansteht.",
            )
            return
        checks = {d: self.try_sitting(s.id, d) for d in free}

        def good(d: date) -> bool:
            fits, harmed = checks[d]
            return fits and not harmed

        in_window = [d for d in free if d in preferred and good(d)]
        before_window = [d for d in free if d in earlier and good(d)]
        if in_window or before_window:
            self.schedule(s, in_window[0] if in_window else before_window[-1])
            return
        harmless = [d for d in free if not checks[d][1]]
        displaced = self.names(
            list(dict.fromkeys(i for d in free if checks[d][0] for i in checks[d][1]))
        )
        if harmless:
            choice = harmless[-1]
            reason = (
                f"Jeder Termin, der beim aktuellen Tempo reicht, würde die Vorbereitung "
                f"auf {displaced} zu knapp machen."
                if displaced
                else "Beim aktuellen Tempo reicht die Zeit für keinen Termin."
            )
            self.unfit(s, f"{reason} Vorgeschlagen ist der {_de(choice)}.")
            self.schedule(s, choice)
            return
        squeezed = self.names(list(dict.fromkeys(i for d in free for i in checks[d][1])))
        self.unfit(
            s,
            f"Kein Termin passt: Jeder freie Termin würde die Vorbereitung auf {squeezed} "
            "zu knapp machen.",
        )

    def finish(self) -> Plan:
        slots = self.layout(self.scheduled)
        for slot in slots:
            entry = self.entries[slot.subject_id]
            entry.study_from, entry.study_until = slot.study_from, slot.study_until
            entry.feasible = slot.feasible
        for s in self.subjects:
            entry = self.entries[s.id]
            if entry.state in ("open", "planned") and entry.sitting is not None:
                entry.register_by = entry.sitting - timedelta(days=REGISTRATION_DAYS)
            entry.assumed_sitting = (
                entry.sitting in s.assumed_sittings and entry.sitting not in s.sittings
            )
            if s.estimated and entry.state not in ("passed", "needs_result"):
                self.conflict(s, "estimated", _estimate_de(s))
        return Plan(
            entries=[self.entries[s.id] for s in self.subjects],
            order=[slot.subject_id for slot in slots],
            conflicts=self.conflicts,
        )


def plan(
    subjects: list[PlanSubject],
    semesters: dict[str, date],
    today: date,
    pace_per_day: float,
    course_end: date | None = None,
) -> Plan:
    if pace_per_day <= 0:
        raise ValueError("pace_per_day must be positive")
    planner = _Planner(subjects, semesters, today, pace_per_day, course_end)
    planned, open_ = planner.fix_attempts()
    open_ += planner.keep_planned(planned)
    planner.propose(open_)
    planner.report_lapsed()
    return planner.finish()
