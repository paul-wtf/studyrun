from datetime import UTC, datetime

import pytest

from studyrun.deps import get_now

DEFAULTS = {
    "study_minutes_per_week": 360,
    "study_days_per_week": 4,
    "new_per_study_day": 17,
    "pace_per_day": pytest.approx(17 * 4 / 7),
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
        "study_minutes_per_week": 360,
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


async def test_new_study_time_changes_the_plan_pace(api):
    client, app = api
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 24, 12, tzinfo=UTC)
    assert (await client.get("/api/plan")).json()["pace_per_day"] == pytest.approx(17 * 4 / 7)
    await client.put(
        "/api/preferences", json={"study_minutes_per_week": 60, "study_days_per_week": 7}
    )
    assert (await client.get("/api/plan")).json()["pace_per_day"] == pytest.approx(1.0)
