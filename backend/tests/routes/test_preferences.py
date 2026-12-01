from datetime import UTC, datetime

import pytest

from studyrun.deps import get_now

DEFAULTS = {
    "study_minutes_per_week": 360,
    "study_days_per_week": 4,
    "new_per_study_day": 17,
    "pace_per_day": pytest.approx(17 * 4 / 7),
    "course_end": None,
    "effective_course_end": None,
}


async def test_defaults_come_from_the_settings(api):
    client, _ = api
    resp = await client.get("/api/preferences")
    assert resp.status_code == 200
    assert resp.json() == DEFAULTS


async def test_put_changes_only_the_given_fields(api):
    client, _ = api
    resp = await client.put("/api/preferences", json={"study_days_per_week": 7})
    assert resp.status_code == 200
    assert resp.json() == {
        **DEFAULTS,
        "study_days_per_week": 7,
        "new_per_study_day": 9,
        "pace_per_day": pytest.approx(9.0),
    }
    resp = await client.put("/api/preferences", json={"study_minutes_per_week": 60})
    assert resp.json()["new_per_study_day"] == 1
    assert (await client.get("/api/preferences")).json()["study_minutes_per_week"] == 60


MINUTES = "Die Lernzeit muss zwischen 60 und 3000 Minuten liegen."
DAYS = "Die Lerntage müssen zwischen 1 und 7 liegen."


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"study_minutes_per_week": 59}, MINUTES),
        ({"study_minutes_per_week": 3001}, MINUTES),
        ({"study_days_per_week": 0}, DAYS),
        ({"study_days_per_week": 8}, DAYS),
    ],
)
async def test_out_of_range_values_are_rejected(api, body, detail):
    client, _ = api
    resp = await client.put("/api/preferences", json=body)
    assert resp.status_code == 422
    assert resp.json()["detail"] == detail
    assert (await client.get("/api/preferences")).json() == DEFAULTS


async def test_course_end_defaults_to_the_semesters_and_can_be_set(api):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    semesters = {"6b": "2028-01-01", "7a": "2028-04-01", "7b": "2028-07-01"}
    await client.post("/api/subjects/import", json={"semesters": semesters, "subjects": []})
    prefs = (await client.get("/api/preferences")).json()
    assert (prefs["course_end"], prefs["effective_course_end"]) == (None, "2028-09-30")

    resp = await client.put("/api/preferences", json={"course_end": "2028-12-31"})
    assert (resp.json()["course_end"], resp.json()["effective_course_end"]) == (
        "2028-12-31",
        "2028-12-31",
    )
    resp = await client.put("/api/preferences", json={"study_days_per_week": 5})
    assert resp.json()["course_end"] == "2028-12-31"
    resp = await client.put("/api/preferences", json={"course_end": None})
    assert (resp.json()["course_end"], resp.json()["effective_course_end"]) == (
        None,
        "2028-09-30",
    )


@pytest.mark.parametrize("course_end", ["2026-11-24", "2026-11-01"])
async def test_course_end_must_lie_after_today(api, course_end):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    resp = await client.put("/api/preferences", json={"course_end": course_end})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Das Lehrgangsende muss nach dem heutigen Tag liegen."
    assert (await client.get("/api/preferences")).json()["course_end"] is None
    resp = await client.put("/api/preferences", json={"course_end": "2026-11-25"})
    assert resp.json()["course_end"] == "2026-11-25"


@pytest.mark.parametrize("course_end", ["2036-11-25", "9999-12-31"])
async def test_course_end_lies_at_most_ten_years_ahead(api, course_end):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    resp = await client.put("/api/preferences", json={"course_end": course_end})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Das Lehrgangsende darf höchstens zehn Jahre entfernt liegen."
    assert (await client.get("/api/preferences")).json()["course_end"] is None
    resp = await client.put("/api/preferences", json={"course_end": "2036-11-24"})
    assert resp.json()["course_end"] == "2036-11-24"


async def test_new_study_time_changes_the_plan_pace(api):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    assert (await client.get("/api/plan")).json()["pace_per_day"] == pytest.approx(17 * 4 / 7)
    await client.put(
        "/api/preferences", json={"study_minutes_per_week": 60, "study_days_per_week": 7}
    )
    assert (await client.get("/api/plan")).json()["pace_per_day"] == pytest.approx(1.0)
