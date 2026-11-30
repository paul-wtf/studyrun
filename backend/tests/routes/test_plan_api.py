from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from studyrun.deps import get_now
from studyrun.models.db import Booklet, Chapter, ChapterStatus, Module, Subject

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
    assert sorted((c["subject_name"], c["kind"]) for c in body["conflicts"]) == [
        ("Delta", "estimated"),
        ("Delta", "missing_semester"),
        ("Gamma", "estimated"),
    ]
    assert body["fit"] == {
        "fits": True,
        "course_end": "2027-09-30",
        "missing": [],
        "needed_minutes_per_week": None,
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
    assert [(c["kind"], c["message"]) for c in plan["conflicts"]] == [
        ("estimated", "Geschätzt: noch kein Heft – 2.000 Fragen angenommen.")
    ]
    assert plan["fit"]["fits"] is True

    await client.put("/api/preferences", json={"course_end": "2027-06-30"})
    plan = (await client.get("/api/plan")).json()
    entry = plan["entries"][0]
    assert (entry["sitting"], entry["assumed_sitting"], entry["feasible"]) == (
        "2027-02-14",
        False,
        False,
    )
    assert [c["kind"] for c in plan["conflicts"]] == ["after_course_end", "estimated"]
    assert plan["fit"] == {
        "fits": False,
        "course_end": "2027-06-30",
        "missing": ["Epsilon"],
        "needed_minutes_per_week": 900,
    }

    await client.put("/api/preferences", json={"course_end": None})
    plan = (await client.get("/api/plan")).json()
    assert plan["fit"]["course_end"] == "2027-03-31"
