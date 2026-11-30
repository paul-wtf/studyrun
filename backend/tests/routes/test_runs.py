from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from fakes import FakeLLM
from sqlalchemy import select
from study.helpers import make_chapter, make_item, make_module, make_subject

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.llm import LLMUnavailable
from studyrun.deps import get_llm, get_now, get_settings
from studyrun.models.db import (
    AttemptStatus,
    Feature,
    FlagReason,
    ItemKind,
    ItemStatus,
    ReviewLog,
    ReviewState,
    Run,
)
from studyrun.study.grading import GradeResult

BERLIN = ZoneInfo("Europe/Berlin")

MC = {"prompt": "Q?", "options": ["a", "b", "c"], "answer_index": 2, "explanation": "weil c"}
FREE = {
    "prompt": "Erklaere.",
    "model_answer": "Muster",
    "rubric": ["r1"],
    "source_excerpt": "Auszug",
}


def berlin(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=BERLIN).astimezone(UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(api):
    _, app = api
    clock = Clock(berlin(23, 10))
    app.dependency_overrides[get_now] = clock
    return clock


def use_llm(api, responses) -> FakeLLM:
    _, app = api
    llm = FakeLLM(responses)
    app.dependency_overrides[get_llm] = lambda: llm
    return llm


async def seed(db_session, *, introduced: bool = False):
    module = await make_module(db_session)
    chapter = await make_chapter(
        db_session, module, introduced_at=berlin(20, 9) if introduced else None
    )
    chapter.summary = "Zusammenfassung"
    chapter.concepts = [{"term": "Strom", "explanation": "Fluss"}]
    mc = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    free = await make_item(db_session, chapter, ItemKind.free, payload=FREE)
    return chapter, mc, free


def index_of(run, kind_id: int, key="item") -> int:
    return next(e["n"] for e in run["entries"] if key in e and e[key]["id"] == kind_id)


async def start(client):
    resp = await client.post("/api/runs")
    assert resp.status_code == 200
    return resp.json()


async def test_run_resumes_same_berlin_day(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    clock.now = berlin(23, 23, 30)
    first = await start(client)
    clock.now = berlin(23, 23, 50)
    assert (await start(client))["id"] == first["id"]
    clock.now = berlin(24, 0, 10)
    assert (await start(client))["id"] != first["id"]


async def test_current_is_null_without_run(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    assert (await client.get("/api/runs/current")).json() == {"run": None}
    assert (await client.get("/api/runs/current")).json() == {"run": None}


async def test_current_returns_unfinished_run(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    first = await start(client)
    assert (await client.get("/api/runs/current")).json() == {"run": first}


async def test_current_is_null_after_finish(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    first = await start(client)
    await client.post(f"/api/runs/{first['id']}/finish")
    assert (await client.get("/api/runs/current")).json() == {"run": None}


async def test_current_ignores_yesterdays_run(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    clock.now = berlin(23, 23, 30)
    await start(client)
    clock.now = berlin(24, 0, 10)
    assert (await client.get("/api/runs/current")).json() == {"run": None}


async def test_empty_run_is_not_persisted(api, db_session, clock):
    client, _ = api
    assert await start(client) == {
        "id": None,
        "subject_id": None,
        "subject_name": None,
        "entries": [],
        "today_new": 0,
        "target_new": 17,
    }
    assert (await db_session.scalars(select(Run))).all() == []
    await seed(db_session)
    run = await start(client)
    assert run["id"] is not None
    assert run["entries"]


async def test_finished_run_is_not_resumed(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    first = await start(client)
    await client.post(f"/api/runs/{first['id']}/finish")
    assert (await start(client))["id"] != first["id"]


async def test_run_entries_carry_links(api, db_session, clock):
    client, _ = api
    chapter, mc, _ = await seed(db_session)
    run = await start(client)
    intro = next(e for e in run["entries"] if e["type"] == "intro")
    assert intro["done"] is False
    assert intro["chapter"]["title"] == chapter.title
    assert intro["chapter"]["summary"] == "Zusammenfassung"
    assert intro["chapter"]["concepts"] == [{"term": "Strom", "explanation": "Fluss"}]
    assert intro["chapter"]["source"] == f"/api/booklets/{chapter.booklet_id}/pdf#page=1"
    entry = run["entries"][index_of(run, mc.id)]
    assert entry["item"]["source"] == f"/api/booklets/{chapter.booklet_id}/pdf#page=1"


async def test_entries_carry_no_model_answer_before_an_attempt(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    run = await start(client)
    assert [e["model_answer"] for e in run["entries"] if e["type"] == "item"] == [None, None]


async def test_public_view_hides_answers(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    run = await start(client)
    items = [e["item"] for e in run["entries"] if e["type"] == "item"]
    assert len(items) == 2
    for item in items:
        assert set(item) <= {"id", "kind", "prompt", "options", "source"}
    text = str(run)
    assert "weil c" not in text and "Muster" not in text and "Auszug" not in text


async def test_ack_introduces_chapter(api, db_session, clock):
    client, _ = api
    chapter, _, _ = await seed(db_session)
    run = await start(client)
    n = next(e["n"] for e in run["entries"] if e["type"] == "intro")
    resp = await client.post(f"/api/runs/{run['id']}/entries/{n}/ack")
    assert resp.status_code == 200
    await db_session.refresh(chapter)
    assert chapter.introduced_at == clock.now
    again = await start(client)
    assert again["entries"][n]["done"] is True

    item_n = next(e["n"] for e in run["entries"] if e["type"] == "item")
    assert (await client.post(f"/api/runs/{run['id']}/entries/{item_n}/ack")).status_code == 409


async def test_objective_answer_records_review(api, db_session, clock):
    client, _ = api
    _, mc, _ = await seed(db_session)
    run = await start(client)
    n = index_of(run, mc.id)
    resp = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"choice": 2}}
    )
    assert resp.json() == {"correct": True, "expected": "c", "explanation": "weil c"}
    log = (await db_session.scalars(select(ReviewLog).where(ReviewLog.item_id == mc.id))).one()
    assert (log.correct, log.rating, log.score) == (True, 3, None)
    assert await db_session.get(ReviewState, mc.id) is not None
    assert (await start(client))["entries"][n]["done"] is True


async def test_objective_answer_wrong_shape(api, db_session, clock):
    client, _ = api
    _, mc, _ = await seed(db_session)
    run = await start(client)
    n = index_of(run, mc.id)
    resp = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"choice": "x"}}
    )
    assert resp.status_code == 422


async def test_free_answer_graded(api, db_session, clock):
    client, _ = api
    _, _, free = await seed(db_session)
    llm = use_llm(api, [GradeResult(score=92, feedback="Sehr gut.", missing=[])])
    run = await start(client)
    n = index_of(run, free.id)
    resp = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"text": "meine"}}
    )
    assert resp.json() == {
        "score": 92,
        "feedback": "Sehr gut.",
        "missing": [],
        "model_answer": "Muster",
    }
    assert llm.calls[0].feature == Feature.grade
    log = (await db_session.scalars(select(ReviewLog).where(ReviewLog.item_id == free.id))).one()
    assert (log.rating, log.score) == (4, 92)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (BudgetExceeded(Feature.grade, 1, 1), "Tagesbudget erreicht"),
        (LLMUnavailable("down"), "Bewertung gerade nicht möglich"),
    ],
)
async def test_free_answer_grading_unavailable_offers_self_rating(
    api, db_session, clock, error, reason
):
    client, _ = api
    _, _, free = await seed(db_session)
    use_llm(api, [error])
    run = await start(client)
    n = index_of(run, free.id)
    assert run["entries"][n]["model_answer"] is None
    resp = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"text": "meine"}}
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "grading_unavailable": True,
        "reason": reason,
        "model_answer": "Muster",
    }
    assert await db_session.get(ReviewState, free.id) is None
    reloaded = (await start(client))["entries"][n]
    assert reloaded["grading_unavailable"] is True
    assert reloaded["model_answer"] == "Muster"

    again = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"text": "noch mal"}}
    )
    assert again.status_code == 409

    rated = await client.post(
        f"/api/runs/{run['id']}/entries/{n}/self-rate", json={"rating": "good"}
    )
    assert rated.status_code == 200
    log = (await db_session.scalars(select(ReviewLog).where(ReviewLog.item_id == free.id))).one()
    assert (log.rating, log.correct, log.score) == (3, True, None)
    assert (await start(client))["entries"][n]["done"] is True


async def test_self_rate_again(api, db_session, clock):
    client, _ = api
    _, _, free = await seed(db_session)
    use_llm(api, [LLMUnavailable("x")])
    run = await start(client)
    n = index_of(run, free.id)
    await client.post(f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"text": "t"}})
    await client.post(f"/api/runs/{run['id']}/entries/{n}/self-rate", json={"rating": "again"})
    log = (await db_session.scalars(select(ReviewLog).where(ReviewLog.item_id == free.id))).one()
    assert (log.rating, log.correct) == (1, False)


async def test_self_rate_rejected_without_grading_failure(api, db_session, clock):
    client, _ = api
    _, mc, free = await seed(db_session)
    use_llm(api, [])
    run = await start(client)
    for item in (mc, free):
        n = index_of(run, item.id)
        resp = await client.post(
            f"/api/runs/{run['id']}/entries/{n}/self-rate", json={"rating": "good"}
        )
        assert resp.status_code == 409
    assert (await db_session.scalars(select(ReviewLog))).all() == []


async def test_answer_twice_conflicts(api, db_session, clock):
    client, _ = api
    _, mc, _ = await seed(db_session)
    run = await start(client)
    n = index_of(run, mc.id)
    url = f"/api/runs/{run['id']}/entries/{n}/answer"
    assert (await client.post(url, json={"answer": {"choice": 0}})).status_code == 200
    assert (await client.post(url, json={"answer": {"choice": 2}})).status_code == 409
    assert len((await db_session.scalars(select(ReviewLog))).all()) == 1


async def test_unknown_run_and_entry(api, db_session, clock):
    client, _ = api
    await seed(db_session)
    run = await start(client)
    assert (await client.post("/api/runs/9999/finish")).status_code == 404
    resp = await client.post(f"/api/runs/{run['id']}/entries/99/answer", json={"answer": {}})
    assert resp.status_code == 404


async def test_finish_partial_run(api, db_session, clock):
    client, _ = api
    chapter, mc, _ = await seed(db_session)
    use_llm(api, [])
    run = await start(client)
    intro_n = next(e["n"] for e in run["entries"] if e["type"] == "intro")
    await client.post(f"/api/runs/{run['id']}/entries/{intro_n}/ack")
    n = index_of(run, mc.id)
    await client.post(f"/api/runs/{run['id']}/entries/{n}/answer", json={"answer": {"choice": 2}})

    other = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    db_session.add(
        ReviewState(
            item_id=other.id,
            card={},
            due=berlin(24, 12),
            last_review=None,
        )
    )
    soon = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    db_session.add(ReviewState(item_id=soon.id, card={}, due=berlin(23, 20), last_review=None))
    later = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    db_session.add(ReviewState(item_id=later.id, card={}, due=berlin(26, 12), last_review=None))
    await db_session.flush()

    resp = await client.post(f"/api/runs/{run['id']}/finish")
    assert resp.status_code == 200
    body = resp.json()
    assert body["answered"] == 1
    assert body["correct"] == 1
    assert body["chapters_introduced"] == [chapter.title]
    assert body["due_tomorrow"] == 3
    assert (await db_session.scalars(select(ReviewLog))).all().__len__() == 1


async def test_runs_report_todays_new_items_against_the_target(api, db_session, clock):
    client, _ = api
    _, mc, _ = await seed(db_session, introduced=True)
    await client.put("/api/preferences", json={"study_minutes_per_week": 60})
    run = await start(client)
    assert (run["today_new"], run["target_new"]) == (0, 2)
    await client.post(
        f"/api/runs/{run['id']}/entries/{index_of(run, mc.id)}/answer",
        json={"answer": {"choice": 2}},
    )
    assert (await current(client))["today_new"] == 1
    body = (await client.post(f"/api/runs/{run['id']}/finish")).json()
    assert (body["today_new"], body["target_new"]) == (1, 2)


async def test_finish_caps_due_tomorrow(api, db_session, clock):
    client, _ = api
    chapter, _, _ = await seed(db_session)
    for _ in range(20):
        item = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
        db_session.add(ReviewState(item_id=item.id, card={}, due=berlin(20, 8), last_review=None))
    await db_session.flush()
    run = await start(client)
    body = (await client.post(f"/api/runs/{run['id']}/finish")).json()
    assert body["due_tomorrow"] == get_settings().run_review_cap


async def test_flag_removes_from_next_run(api, db_session, clock):
    client, _ = api
    _, mc, free = await seed(db_session, introduced=True)
    first = await start(client)
    assert index_of(first, mc.id) >= 0
    resp = await client.post(f"/api/items/{mc.id}/flag", json={"reason": "wrong"})
    assert resp.status_code == 200
    await db_session.refresh(mc)
    assert (mc.status, mc.flag_reason) == (ItemStatus.flagged, FlagReason.wrong)

    await client.post(f"/api/runs/{first['id']}/finish")
    second = await start(client)
    ids = [e["item"]["id"] for e in second["entries"] if e["type"] == "item"]
    assert mc.id not in ids
    assert free.id in ids


async def test_flag_unknown_item_and_reason(api, db_session):
    client, _ = api
    assert (await client.post("/api/items/999/flag", json={"reason": "wrong"})).status_code == 404
    _, mc, _ = await seed(db_session)
    assert (
        await client.post(f"/api/items/{mc.id}/flag", json={"reason": "bogus"})
    ).status_code == 422


async def seed_passed_subject(db_session, name: str, position: int):
    module = await make_module(db_session, position)
    chapter = await make_chapter(db_session, module, introduced_at=berlin(20, 9))
    item = await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    subject = await make_subject(
        db_session,
        name,
        sitting=date(2026, 10, 1),
        status=AttemptStatus.passed,
        modules=(module,),
    )
    return subject, item


async def start_subject(client, subject_id: int):
    resp = await client.post("/api/runs", json={"subject_id": subject_id})
    assert resp.status_code == 200
    return resp.json()


def run_item_ids(run) -> set[int]:
    return {e["item"]["id"] for e in run["entries"] if e["type"] == "item"}


async def current(client, subject_id: int | None = None):
    params = {} if subject_id is None else {"subject_id": subject_id}
    resp = await client.get("/api/runs/current", params=params)
    assert resp.status_code == 200
    return resp.json()["run"]


async def test_subject_runs_resume_per_subject_next_to_the_daily_run(api, db_session, clock):
    client, _ = api
    _, daily_item, _ = await seed(db_session)
    alpha, alpha_item = await seed_passed_subject(db_session, "Alpha", 1)
    beta, beta_item = await seed_passed_subject(db_session, "Beta", 2)

    daily = await start(client)
    first = await start_subject(client, alpha.id)
    second = await start_subject(client, beta.id)
    assert len({daily["id"], first["id"], second["id"]}) == 3
    assert (daily["subject_id"], daily["subject_name"]) == (None, None)
    assert daily_item.id in run_item_ids(daily)
    assert (first["subject_id"], first["subject_name"]) == (alpha.id, "Alpha")
    assert run_item_ids(first) == {alpha_item.id}
    assert run_item_ids(second) == {beta_item.id}

    assert (await start(client))["id"] == daily["id"]
    assert (await start_subject(client, alpha.id))["id"] == first["id"]
    assert (await current(client))["id"] == daily["id"]
    assert (await current(client, alpha.id))["id"] == first["id"]
    assert (await current(client, beta.id))["id"] == second["id"]

    await client.post(f"/api/runs/{first['id']}/finish")
    assert await current(client, alpha.id) is None
    assert (await current(client))["id"] == daily["id"]
    assert (await start_subject(client, alpha.id))["id"] != first["id"]


async def test_subject_run_resumes_after_midnight(api, db_session, clock):
    client, _ = api
    subject, item = await seed_passed_subject(db_session, "Fach", 0)
    clock.now = berlin(23, 23, 50)
    run = await start_subject(client, subject.id)
    clock.now = berlin(24, 0, 10)
    assert (await current(client, subject.id))["id"] == run["id"]
    assert (await start_subject(client, subject.id))["id"] == run["id"]
    resp = await client.post(
        f"/api/runs/{run['id']}/entries/{index_of(run, item.id)}/answer",
        json={"answer": {"choice": 2}},
    )
    assert resp.status_code == 200
    assert resp.json()["correct"] is True


async def test_new_run_skips_items_open_in_another_run(api, db_session, clock):
    client, _ = api
    module = await make_module(db_session)
    chapter = await make_chapter(db_session, module, introduced_at=berlin(20, 9))
    items = [await make_item(db_session, chapter, ItemKind.mc, payload=MC) for _ in range(6)]
    subject = await make_subject(db_session, "Fach", sitting=date(2027, 2, 10), modules=(module,))
    daily = await start(client)
    in_daily = run_item_ids(daily)
    assert len(in_daily) == 4
    answered = min(in_daily)
    resp = await client.post(
        f"/api/runs/{daily['id']}/entries/{index_of(daily, answered)}/answer",
        json={"answer": {"choice": 2}},
    )
    assert resp.status_code == 200

    run = await start_subject(client, subject.id)
    assert not run_item_ids(run) & (in_daily - {answered})
    assert run_item_ids(run) >= {i.id for i in items} - in_daily


async def test_incomplete_calendar_still_introduces_material(api, db_session, clock):
    client, _ = api
    body = {
        "semesters": {"3a": "2026-04-01"},
        "subjects": [
            {
                "name": "Ohne Semester",
                "duration_minutes": 90,
                "earliest_semester": "6a",
                "sittings": ["2027-09-12"],
            }
        ],
    }
    assert (await client.post("/api/subjects/import", json=body)).status_code == 200
    chapter, _, _ = await seed(db_session)
    subject_id = (await client.get("/api/subjects")).json()[0]["id"]
    module_id = (await client.get("/api/modules")).json()[0]["id"]
    resp = await client.patch(f"/api/modules/{module_id}", json={"subject_id": subject_id})
    assert resp.status_code == 200

    run = await start(client)
    assert run["entries"][0]["type"] == "intro"
    assert run["entries"][0]["chapter"]["id"] == chapter.id


async def test_unknown_subject_is_404(api, db_session, clock):
    client, _ = api
    assert (await client.post("/api/runs", json={"subject_id": 999999})).status_code == 404
    resp = await client.get("/api/runs/current", params={"subject_id": 999999})
    assert resp.status_code == 404


async def seed_open_subject(db_session, name: str = "Fach", position: int = 0):
    module = await make_module(db_session, position)
    chapter = await make_chapter(db_session, module, introduced_at=berlin(20, 9))
    for _ in range(6):
        await make_item(db_session, chapter, ItemKind.mc, payload=MC)
    return await make_subject(db_session, name, sitting=date(2027, 2, 10), modules=(module,))


async def test_daily_run_skips_items_open_in_todays_subject_run(api, db_session, clock):
    client, _ = api
    subject = await seed_open_subject(db_session)
    clock.now = berlin(23, 10)
    in_subject_run = run_item_ids(await start_subject(client, subject.id))
    assert len(in_subject_run) == 4

    clock.now = berlin(23, 23, 50)
    daily = await start(client)
    assert run_item_ids(daily)
    assert not run_item_ids(daily) & in_subject_run


async def test_older_subject_run_stops_blocking_but_stays_resumable(api, db_session, clock):
    client, _ = api
    subject = await seed_open_subject(db_session)
    clock.now = berlin(23, 10)
    run = await start_subject(client, subject.id)
    in_subject_run = run_item_ids(run)

    clock.now = berlin(24, 10)
    daily = await start(client)
    assert run_item_ids(daily) & in_subject_run
    assert (await current(client, subject.id))["id"] == run["id"]


async def test_open_runs_lists_unfinished_subject_runs(api, db_session, clock):
    client, _ = api
    alpha = await seed_open_subject(db_session, "Alpha", 1)
    beta = await seed_open_subject(db_session, "Beta", 2)
    gamma = await seed_open_subject(db_session, "Gamma", 3)
    clock.now = berlin(22, 21)
    first = await start_subject(client, alpha.id)
    clock.now = berlin(23, 10)
    await start(client)
    second = await start_subject(client, beta.id)
    finished = await start_subject(client, gamma.id)
    await client.post(f"/api/runs/{finished['id']}/finish")
    answered = min(run_item_ids(second))
    resp = await client.post(
        f"/api/runs/{second['id']}/entries/{index_of(second, answered)}/answer",
        json={"answer": {"choice": 2}},
    )
    assert resp.status_code == 200

    resp = await client.get("/api/runs/open")
    assert resp.status_code == 200
    runs = resp.json()
    assert [datetime.fromisoformat(r.pop("created_at")) for r in runs] == [
        berlin(22, 21),
        berlin(23, 10),
    ]
    assert runs == [
        {
            "id": first["id"],
            "subject_id": alpha.id,
            "subject_name": "Alpha",
            "open_items": len(run_item_ids(first)),
        },
        {
            "id": second["id"],
            "subject_id": beta.id,
            "subject_name": "Beta",
            "open_items": len(run_item_ids(second)) - 1,
        },
    ]
