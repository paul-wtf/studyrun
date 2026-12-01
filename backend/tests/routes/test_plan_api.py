from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, update

from studyrun.deps import get_now
from studyrun.models.db import (
    Booklet,
    Chapter,
    ChapterStatus,
    Item,
    ItemKind,
    Module,
    Preferences,
    Subject,
)

IMPORT = {
    "semesters": {"3a": "2026-04-01", "4a": "2026-10-01", "5a": "2027-04-01"},
    "subjects": [
        {
            "name": "Alpha",
            "duration_minutes": 90,
            "earliest_semester": "3a",
            "recommended_semester": 4,
            "sittings": ["2027-02-14", "2027-05-16"],
        },
        {
            "name": "Beta",
            "duration_minutes": 90,
            "earliest_semester": "3a",
            "recommended_semester": 4,
            "sittings": ["2027-02-14", "2027-05-16"],
        },
        {
            "name": "Gamma",
            "duration_minutes": 180,
            "earliest_semester": "5a",
            "sittings": ["2027-05-16", "2027-08-22"],
        },
        {"name": "Delta", "duration_minutes": 90, "earliest_semester": "6a", "sittings": []},
    ],
}


async def _give_material(session, name, pages):
    subject = await session.scalar(select(Subject).where(Subject.name == name))
    module = Module(name=f"Modul {name}", position=0, subject_id=subject.id)
    session.add(module)
    await session.flush()
    booklet = Booklet(module_id=module.id, filename="b.pdf", pdf=b"", page_count=pages)
    session.add(booklet)
    await session.flush()
    session.add(
        Chapter(
            booklet_id=booklet.id,
            index=0,
            title="Kapitel",
            first_page=1,
            last_page=pages,
            status=ChapterStatus.pending,
        )
    )
    await session.flush()
    return subject.id


async def test_plan_proposes_registers_and_reports_conflicts(api, db_session):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    assert (await client.post("/api/subjects/import", json=IMPORT)).status_code == 200
    alpha = await _give_material(db_session, "Alpha", 10)
    beta = await _give_material(db_session, "Beta", 10)

    body = (await client.get("/api/plan")).json()
    entries = {e["subject_name"]: e for e in body["entries"]}
    assert body["pace_per_day"] == pytest.approx(17 * 4 / 7)
    assert entries["Alpha"] == {
        "subject_id": alpha,
        "subject_name": "Alpha",
        "state": "open",
        "sitting": "2027-02-14",
        "register_by": "2027-01-24",
        "feasible": True,
        "study_from": "2026-11-24",
        "study_until": "2026-11-27",
        "estimated": False,
        "effort_items": 20,
        "assumed_sitting": False,
        "has_items": False,
    }
    assert (entries["Beta"]["sitting"], entries["Beta"]["study_from"]) == (
        "2027-05-16",
        "2026-11-27",
    )
    gamma = entries["Gamma"]
    assert (gamma["state"], gamma["sitting"], gamma["feasible"]) == ("open", "2027-08-22", True)
    assert (gamma["estimated"], gamma["effort_items"]) == (True, 200)
    assert entries["Delta"]["state"] == "not_plannable"
    assert body["order"] == [alpha, beta, entries["Gamma"]["subject_id"]]
    assert [(c["subject_name"], c["kind"]) for c in body["conflicts"]] == [
        ("Delta", "missing_semester")
    ]
    assert body["fit"] == {
        "fits": True,
        "course_end": "2027-09-30",
        "missing": [],
        "late_attempts": [],
        "study_minutes_per_week": 360,
        "needed_minutes_per_week": None,
        "needed_pace_per_day": None,
        "uses_measured_pace": False,
    }

    resp = await client.post(
        f"/api/subjects/{beta}/attempts", json={"sitting": "2027-02-14", "status": "registered"}
    )
    assert resp.status_code == 201
    body = (await client.get("/api/plan")).json()
    entries = {e["subject_name"]: e for e in body["entries"]}
    assert (entries["Beta"]["state"], entries["Beta"]["register_by"]) == ("registered", None)
    assert entries["Alpha"]["sitting"] == "2027-05-16"
    assert body["order"] == [beta, alpha, entries["Gamma"]["subject_id"]]

    chapter = await db_session.scalar(
        select(Chapter).join(Booklet).join(Module).where(Module.subject_id == alpha)
    )
    chapter.status = ChapterStatus.ready
    db_session.add(Item(chapter_id=chapter.id, kind=ItemKind.mc, payload={}, source_page=1))
    await db_session.flush()
    body = (await client.get("/api/plan")).json()
    assert {e["subject_name"]: e["has_items"] for e in body["entries"]} == {
        "Alpha": True,
        "Beta": False,
        "Gamma": False,
        "Delta": False,
    }


async def test_plan_assumes_sittings_and_reports_the_needed_study_time(api):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    body = {
        "semesters": {"3a": "2026-04-01", "4a": "2026-10-01"},
        "subjects": [
            {
                "name": "Epsilon",
                "duration_minutes": 90,
                "earliest_semester": "3a",
                "sittings": ["2026-12-06", "2027-02-14"],
            }
        ],
    }
    assert (await client.post("/api/subjects/import", json=body)).status_code == 200
    subject_id = (await client.get("/api/subjects")).json()[0]["id"]
    resp = await client.patch(f"/api/subjects/{subject_id}", json={"expected_booklets": 10})
    assert resp.status_code == 200
    resp = await client.put("/api/preferences", json={"course_end": "2028-09-30"})
    assert resp.status_code == 200

    plan = (await client.get("/api/plan")).json()
    entry = plan["entries"][0]
    assert (entry["sitting"], entry["assumed_sitting"], entry["register_by"]) == (
        "2027-12-05",
        True,
        "2027-11-14",
    )
    assert (entry["estimated"], entry["effort_items"], entry["feasible"]) == (True, 2000, True)
    assert plan["conflicts"] == []
    assert plan["fit"]["fits"] is True

    await client.put("/api/preferences", json={"course_end": "2027-06-30"})
    plan = (await client.get("/api/plan")).json()
    entry = plan["entries"][0]
    assert (entry["sitting"], entry["assumed_sitting"], entry["feasible"]) == (
        "2027-02-14",
        False,
        False,
    )
    assert [c["kind"] for c in plan["conflicts"]] == ["after_course_end"]
    assert plan["fit"] == {
        "fits": False,
        "course_end": "2027-06-30",
        "missing": ["Epsilon"],
        "late_attempts": [],
        "study_minutes_per_week": 360,
        "needed_minutes_per_week": 900,
        "needed_pace_per_day": pytest.approx(43 * 4 / 7),
        "uses_measured_pace": False,
    }

    await client.put("/api/preferences", json={"course_end": None})
    plan = (await client.get("/api/plan")).json()
    assert plan["fit"]["course_end"] == "2027-03-31"


async def test_a_far_course_end_in_the_database_still_plans(api, db_session):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    assert (await client.post("/api/subjects/import", json=IMPORT)).status_code == 200
    resp = await client.put("/api/preferences", json={"course_end": "2028-09-30"})
    assert resp.status_code == 200
    await db_session.execute(update(Preferences).values(course_end=date(9999, 12, 31)))

    resp = await client.get("/api/plan")
    assert resp.status_code == 200
    assert resp.json()["fit"]["course_end"] == "9999-12-31"
