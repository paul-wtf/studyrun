from datetime import UTC, datetime

from studyrun.deps import get_now
from studyrun.models.db import Booklet

IMPORT = {
    "semesters": {"3a": "2026-10-01", "3b": "2027-01-04"},
    "subjects": [
        {
            "name": "Alpha",
            "duration_minutes": 90,
            "earliest_semester": "3a",
            "recommended_semester": 3,
            "sittings": ["2027-03-10", "2027-02-01", "2027-02-01"],
        },
        {"name": "Beta", "duration_minutes": 60, "earliest_semester": "3b", "sittings": []},
    ],
}


def _today(app, y, m, d):
    app.dependency_overrides[get_now] = lambda: datetime(y, m, d, 12, tzinfo=UTC)


async def _import(client, body=None):
    resp = await client.post("/api/subjects/import", json=body or IMPORT)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _subject(client, name):
    return next(s for s in (await client.get("/api/subjects")).json() if s["name"] == name)


async def test_import_creates_then_updates_keeping_state(api):
    client, app = api
    _today(app, 2026, 11, 1)
    assert await _import(client) == {"created": 2, "updated": 0, "kept_sittings": 0}
    alpha = await _subject(client, "Alpha")
    assert alpha["sittings"] == ["2027-02-01", "2027-03-10"]
    assert alpha["pass_mark"] == 50
    assert alpha["attempts"] == []

    assert (
        await client.patch(
            f"/api/subjects/{alpha['id']}", json={"not_before": "2027-01-01", "pass_mark": 60}
        )
    ).status_code == 200
    module = (await client.post("/api/modules", json={"name": "M"})).json()
    resp = await client.patch(f"/api/modules/{module['id']}", json={"subject_id": alpha["id"]})
    assert resp.json()["subject_id"] == alpha["id"]
    await client.post(
        f"/api/subjects/{alpha['id']}/attempts", json={"sitting": "2027-02-01", "status": "planned"}
    )

    changed = {
        "semesters": {"3a": "2026-10-05"},
        "subjects": [
            {
                "name": "Alpha",
                "duration_minutes": 120,
                "earliest_semester": "3b",
                "sittings": ["2027-02-01"],
            }
        ],
    }
    assert await _import(client, changed) == {"created": 0, "updated": 1, "kept_sittings": 0}
    alpha = await _subject(client, "Alpha")
    assert alpha["duration_minutes"] == 120
    assert alpha["earliest_semester"] == "3b"
    assert alpha["not_before"] == "2027-01-01"
    assert alpha["pass_mark"] == 60
    assert alpha["module_ids"] == [module["id"]]
    assert len(alpha["attempts"]) == 1
    semesters = {s["label"]: s["starts_on"] for s in (await client.get("/api/semesters")).json()}
    assert semesters == {"3a": "2026-10-05", "3b": "2027-01-04"}


async def test_import_rejects_bad_shapes(api):
    client, _ = api
    sub = IMPORT["subjects"][0]
    bad = [
        {"semesters": {"3a": "kein-datum"}, "subjects": []},
        {"semesters": {}, "subjects": [{**sub, "sittings": ["2027-13-40"]}]},
        {"semesters": {}, "subjects": [{**sub, "duration_minutes": 0}]},
        {"semesters": {}, "subjects": [{**sub, "name": ""}]},
        {"semesters": {}, "subjects": [sub, sub]},
        {"subjects": []},
    ]
    for body in bad:
        assert (await client.post("/api/subjects/import", json=body)).status_code == 422, body
    assert (await client.get("/api/subjects")).json() == []


SEMESTER_DETAIL = "Ungültiges Semester „{}“: erwartet ist eine Zahl mit a oder b, etwa 3a."


async def test_import_rejects_bad_semester_labels(api):
    client, _ = api
    sub = IMPORT["subjects"][0]
    bad = [
        ({"semesters": {"3c": "2026-10-01"}, "subjects": []}, "3c"),
        ({"semesters": {"Herbst": "2026-10-01"}, "subjects": []}, "Herbst"),
        ({"semesters": {"1" * 16 + "a": "2026-10-01"}, "subjects": []}, "1" * 16 + "a"),
        ({"semesters": {}, "subjects": [{**sub, "earliest_semester": "a3"}]}, "a3"),
    ]
    for body, label in bad:
        resp = await client.post("/api/subjects/import", json=body)
        assert resp.status_code == 422, body
        assert resp.json()["detail"] == SEMESTER_DETAIL.format(label)
    assert (await client.get("/api/subjects")).json() == []
    assert (await client.get("/api/semesters")).json() == []


async def test_semester_put_rejects_bad_labels(api):
    client, _ = api
    for label in ("4c", "a", "4", "1" * 16 + "b"):
        resp = await client.put(f"/api/semesters/{label}", json={"starts_on": "2027-04-01"})
        assert resp.status_code == 422, label
        assert resp.json()["detail"] == SEMESTER_DETAIL.format(label)
    resp = await client.put(f"/api/semesters/{'1' * 15}b", json={"starts_on": "2027-04-01"})
    assert resp.status_code == 200
    assert [s["label"] for s in (await client.get("/api/semesters")).json()] == ["1" * 15 + "b"]


async def test_semester_put_and_subject_patch_validation(api):
    client, _ = api
    resp = await client.put("/api/semesters/4a", json={"starts_on": "2027-04-01"})
    assert resp.json() == {"label": "4a", "starts_on": "2027-04-01"}
    assert (await client.put("/api/semesters/4a", json={"starts_on": "x"})).status_code == 422
    await _import(client)
    alpha = await _subject(client, "Alpha")
    for mark in (0, 101):
        resp = await client.patch(f"/api/subjects/{alpha['id']}", json={"pass_mark": mark})
        assert resp.status_code == 422
    for count in (0, 21):
        resp = await client.patch(f"/api/subjects/{alpha['id']}", json={"expected_booklets": count})
        assert resp.status_code == 422
    assert (await client.get("/api/subjects/999")).status_code == 404
    assert (await client.patch("/api/subjects/999", json={})).status_code == 404


async def test_expected_booklets_default_and_override(api, db_session):
    client, _ = api
    await _import(client)
    alpha, beta = await _subject(client, "Alpha"), await _subject(client, "Beta")
    assert (alpha["expected_booklets"], alpha["effective_expected_booklets"]) == (None, 3)

    for _ in range(2):
        module = (await client.post("/api/modules", json={"name": "M"})).json()
        await client.patch(f"/api/modules/{module['id']}", json={"subject_id": beta["id"]})
        db_session.add(Booklet(module_id=module["id"], filename="b.pdf", pdf=b"", page_count=1))
    await db_session.flush()
    beta = await _subject(client, "Beta")
    assert (beta["expected_booklets"], beta["effective_expected_booklets"]) == (None, 2)
    assert (await _subject(client, "Alpha"))["effective_expected_booklets"] == 2

    resp = await client.patch(f"/api/subjects/{alpha['id']}", json={"expected_booklets": 5})
    assert (resp.json()["expected_booklets"], resp.json()["effective_expected_booklets"]) == (5, 5)
    resp = await client.patch(f"/api/subjects/{alpha['id']}", json={"pass_mark": 70})
    assert resp.json()["expected_booklets"] == 5
    resp = await client.patch(f"/api/subjects/{alpha['id']}", json={"expected_booklets": None})
    assert (resp.json()["expected_booklets"], resp.json()["effective_expected_booklets"]) == (
        None,
        2,
    )


async def test_module_assignment_and_unassignment(api):
    client, _ = api
    await _import(client)
    alpha = await _subject(client, "Alpha")
    module = (await client.post("/api/modules", json={"name": "M"})).json()
    assert module["subject_id"] is None
    resp = await client.patch(f"/api/modules/{module['id']}", json={"subject_id": alpha["id"]})
    assert resp.json()["subject_id"] == alpha["id"]
    assert (await client.get(f"/api/subjects/{alpha['id']}")).json()["module_ids"] == [module["id"]]
    resp = await client.patch(f"/api/modules/{module['id']}", json={"name": "M2"})
    assert resp.json()["subject_id"] == alpha["id"]
    resp = await client.patch(f"/api/modules/{module['id']}", json={"subject_id": None})
    assert resp.json()["subject_id"] is None
    assert (await client.get(f"/api/subjects/{alpha['id']}")).json()["module_ids"] == []
    resp = await client.patch(f"/api/modules/{module['id']}", json={"subject_id": 999})
    assert resp.status_code == 404


async def test_attempt_rules(api):
    client, app = api
    _today(app, 2027, 2, 10)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"

    resp = await client.post(url, json={"sitting": "2027-04-01", "status": "planned"})
    assert resp.status_code == 422
    resp = await client.post(url, json={"sitting": "2027-03-10", "status": "passed"})
    assert resp.status_code == 422
    assert (
        await client.post(
            "/api/subjects/999/attempts", json={"sitting": "2027-03-10", "status": "planned"}
        )
    ).status_code == 404

    planned = (await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})).json()
    assert planned["status"] == "planned"
    registered = (
        await client.post(url, json={"sitting": "2027-03-10", "status": "registered"})
    ).json()
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [(a["id"], a["status"]) for a in attempts] == [(registered["id"], "registered")]

    resp = await client.patch(f"/api/attempts/{registered['id']}", json={"status": "passed"})
    assert resp.status_code == 409
    resp = await client.patch(f"/api/attempts/{registered['id']}", json={"status": "planned"})
    assert resp.json()["status"] == "planned"

    _today(app, 2027, 3, 10)
    resp = await client.patch(f"/api/attempts/{registered['id']}", json={"status": "failed"})
    assert resp.json()["status"] == "failed"
    assert (await client.delete(f"/api/attempts/{registered['id']}")).status_code == 409
    assert (await client.patch("/api/attempts/999", json={"status": "failed"})).status_code == 404
    assert (await client.delete("/api/attempts/999")).status_code == 404

    again = (await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})).json()
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert sorted(a["status"] for a in attempts) == ["failed", "planned"]
    assert (await client.delete(f"/api/attempts/{again['id']}")).status_code == 204
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [a["status"] for a in attempts] == ["failed"]


async def test_create_rejects_a_passed_subject(api):
    client, app = api
    _today(app, 2027, 2, 1)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"
    registered = (
        await client.post(url, json={"sitting": "2027-02-01", "status": "registered"})
    ).json()
    resp = await client.patch(f"/api/attempts/{registered['id']}", json={"status": "passed"})
    assert resp.status_code == 200

    resp = await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Das Fach ist schon bestanden"
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [a["status"] for a in attempts] == ["passed"]


async def test_planned_attempt_in_the_past_can_be_discarded(api):
    client, app = api
    _today(app, 2027, 1, 1)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"
    planned = (await client.post(url, json={"sitting": "2027-02-01", "status": "planned"})).json()
    _today(app, 2027, 2, 15)
    assert (await client.delete(f"/api/attempts/{planned['id']}")).status_code == 204
    assert (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"] == []


async def test_create_rejects_past_sitting_without_deleting(api):
    client, app = api
    _today(app, 2027, 2, 10)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"
    await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})
    resp = await client.post(url, json={"sitting": "2027-02-01", "status": "planned"})
    assert resp.status_code == 422
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [a["sitting"] for a in attempts] == ["2027-03-10"]


async def test_open_past_attempt_is_not_replaced(api):
    client, app = api
    _today(app, 2027, 2, 1)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"
    await client.post(url, json={"sitting": "2027-02-01", "status": "registered"})
    _today(app, 2027, 2, 15)
    await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [(a["sitting"], a["status"]) for a in attempts] == [
        ("2027-02-01", "registered"),
        ("2027-03-10", "planned"),
    ]


async def test_reimport_keeps_referenced_sittings(api):
    client, app = api
    _today(app, 2027, 2, 1)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    url = f"/api/subjects/{alpha['id']}/attempts"
    failed = (await client.post(url, json={"sitting": "2027-02-01", "status": "planned"})).json()
    await client.patch(f"/api/attempts/{failed['id']}", json={"status": "failed"})
    await client.post(url, json={"sitting": "2027-03-10", "status": "planned"})
    shrunk = {
        "semesters": {},
        "subjects": [{**IMPORT["subjects"][0], "sittings": ["2027-05-05"]}],
    }
    assert await _import(client, shrunk) == {"created": 0, "updated": 1, "kept_sittings": 2}
    alpha = await _subject(client, "Alpha")
    assert alpha["sittings"] == ["2027-02-01", "2027-03-10", "2027-05-05"]
    assert len(alpha["attempts"]) == 2


async def _attempt(client, app, today, sitting, status):
    _today(app, *today)
    await _import(client)
    alpha = await _subject(client, "Alpha")
    resp = await client.post(
        f"/api/subjects/{alpha['id']}/attempts", json={"sitting": sitting, "status": status}
    )
    return alpha, resp.json()


async def _set(client, attempt, status):
    return (
        await client.patch(f"/api/attempts/{attempt['id']}", json={"status": status})
    ).status_code


async def test_transitions_allowed(api):
    client, app = api
    alpha, a = await _attempt(client, app, (2027, 2, 1), "2027-03-10", "planned")
    assert await _set(client, a, "registered") == 200
    assert await _set(client, a, "planned") == 200
    _today(app, 2027, 3, 10)
    assert await _set(client, a, "registered") == 200
    assert await _set(client, a, "passed") == 200
    assert await _set(client, a, "failed") == 200
    assert await _set(client, a, "passed") == 200
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [x["status"] for x in attempts] == ["passed"]


async def test_transitions_rejected(api):
    client, app = api
    alpha, a = await _attempt(client, app, (2027, 2, 1), "2027-03-10", "planned")
    assert await _set(client, a, "planned") == 409
    assert await _set(client, a, "passed") == 409
    assert await _set(client, a, "failed") == 409
    _today(app, 2027, 3, 11)
    assert await _set(client, a, "registered") == 409
    assert await _set(client, a, "failed") == 200
    assert await _set(client, a, "failed") == 409
    assert await _set(client, a, "planned") == 409
    assert await _set(client, a, "registered") == 409
    assert await _set(client, a, "passed") == 200
    assert await _set(client, a, "planned") == 409
    attempts = (await client.get(f"/api/subjects/{alpha['id']}")).json()["attempts"]
    assert [x["status"] for x in attempts] == ["passed"]
