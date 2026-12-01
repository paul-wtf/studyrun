import json
from datetime import datetime
from decimal import Decimal

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from pydantic import BaseModel
from sqlalchemy import select

from studyrun.ai.budget import BudgetExceeded
from studyrun.ai.ledger import record_call
from studyrun.ai.llm import AnthropicLLM, LLMBusy, LLMUnavailable, pdf_block
from studyrun.ai.pricing import Usage
from studyrun.config import Settings
from studyrun.models.db import ApiCall, Feature

NOW = datetime.fromisoformat("2026-11-23T12:00:00+01:00")
CONTENT = [pdf_block(b"%PDF-1.7 fake"), {"type": "text", "text": "Bewerte die Antwort."}]
USAGE = {
    "input_tokens": 1000,
    "output_tokens": 200,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}


class Grade(BaseModel):
    score: int
    feedback: str


def _message(text: str, *, stop_reason: str = "end_turn", **extra) -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": USAGE,
        **extra,
    }


def _batch(status: str) -> dict:
    return {
        "id": "msgbatch_1",
        "type": "message_batch",
        "processing_status": status,
        "request_counts": {
            "processing": 0 if status == "ended" else 1,
            "succeeded": 0,
            "errored": 0,
            "canceled": 0,
            "expired": 0,
        },
        "created_at": "2026-11-23T10:00:00Z",
        "expires_at": "2026-11-24T10:00:00Z",
        "ended_at": "2026-11-23T10:30:00Z" if status == "ended" else None,
        "results_url": (
            "https://api.anthropic.com/v1/messages/batches/msgbatch_1/results"
            if status == "ended"
            else None
        ),
    }


class Api:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def body(self, n: int = 0) -> dict:
        return json.loads(self.requests[n].content)


def _llm(api: Api) -> AnthropicLLM:
    client = AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api)),
    )
    return AnthropicLLM(Settings(anthropic_api_key="test-key"), client=client)


async def _calls(session) -> list[ApiCall]:
    return list((await session.execute(select(ApiCall).order_by(ApiCall.id))).scalars())


async def test_structured_request_and_cost(db_session):
    api = Api(httpx2.Response(200, json=_message('{"score": 2, "feedback": "Gut."}')))
    grade = await _llm(api).structured(
        session=db_session,
        feature=Feature.grade,
        system="Du bewertest Antworten.",
        content=CONTENT,
        schema=Grade,
        now=NOW,
    )
    assert grade == Grade(score=2, feedback="Gut.")

    request = api.requests[0]
    assert request.url.path == "/v1/messages"
    assert "server-side-fallback-2026-07-01" in request.headers["anthropic-beta"]
    body = api.body()
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert body["system"] == [
        {"type": "text", "text": "Du bewertest Antworten.", "cache_control": {"type": "ephemeral"}}
    ]
    assert body["messages"] == [{"role": "user", "content": CONTENT}]
    assert body["thinking"] == {"type": "adaptive"}
    assert body["max_tokens"] == 4000
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert set(body["output_config"]["format"]["schema"]["properties"]) == {"score", "feedback"}

    [call] = await _calls(db_session)
    assert (call.feature, call.model, call.batch) == (Feature.grade, "claude-opus-5-5", False)
    assert call.cost_usd == Decimal("0.008000")


def _sse(*events: dict) -> httpx2.Response:
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content=body.encode()
    )


def _streamed(text: str, *, tail: tuple[dict, ...] | None = None) -> httpx2.Response:
    start = {**_message(""), "stop_reason": None, "usage": {**USAGE, "output_tokens": 1}}
    head = (
        {"type": "message_start", "message": start},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
    )
    end = (
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 200},
        },
        {"type": "message_stop"},
    )
    return _sse(*head, *(end if tail is None else tail))


def _exam_llm(api: Api, **settings) -> AnthropicLLM:
    client = AsyncAnthropic(
        api_key="test-key",
        max_retries=2,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api)),
    )
    return AnthropicLLM(Settings(anthropic_api_key="test-key", **settings), client=client)


async def _exam_call(llm: AnthropicLLM, session, feature: Feature = Feature.exam_build, **kw):
    return await llm.structured(
        session=session,
        feature=feature,
        system="Du liest Musterklausuren.",
        content=CONTENT,
        schema=Grade,
        now=NOW,
        **kw,
    )


async def test_exam_calls_stream_with_room_for_a_whole_exam(db_session):
    api = Api(_streamed('{"score": 2, "feedback": "Gut."}'))
    llm = _exam_llm(api, model_grade="claude-sonnet-5-5")

    assert await _exam_call(llm, db_session) == Grade(score=2, feedback="Gut.")

    body = api.body()
    assert body["stream"] is True
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 64_000
    assert body["output_config"]["effort"] == "high"
    assert body["fallbacks"] == "default"
    assert api.requests[0].extensions["timeout"]["read"] == 300
    [call] = await _calls(db_session)
    assert (call.feature, call.cost_usd) == (Feature.exam_build, Decimal("0.008000"))


async def test_overrides_pick_model_effort_and_length(db_session):
    api = Api(_streamed('{"score": 1, "feedback": "Ok."}'))
    llm = _exam_llm(api)

    await _exam_call(
        llm,
        db_session,
        Feature.exam,
        model="claude-sonnet-5-5",
        effort="medium",
        max_tokens=8_000,
    )

    body = api.body()
    assert (body["model"], body["output_config"]["effort"], body["max_tokens"]) == (
        "claude-sonnet-5-5",
        "medium",
        8_000,
    )


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}}),
        httpx2.Response(429, json={"type": "error", "error": {"type": "rate_limit_error"}}),
        _streamed(
            '{"sco',
            tail=(
                {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
            ),
        ),
    ],
)
async def test_a_busy_api_is_reported_once_without_retries(db_session, response):
    api = Api(response)

    with pytest.raises(LLMBusy) as exc:
        await _exam_call(_exam_llm(api), db_session)

    assert exc.value.retryable
    assert len(api.requests) == 1


async def test_a_stalled_stream_is_unavailable_and_not_retried(db_session):
    api = Api(httpx2.ReadTimeout("stalled"))

    with pytest.raises(LLMUnavailable) as exc:
        await _exam_call(_exam_llm(api), db_session)

    assert not isinstance(exc.value, LLMBusy)
    assert len(api.requests) == 1


async def test_structured_refusal_is_unavailable_and_still_billed(db_session):
    api = Api(httpx2.Response(200, json=_message("", stop_reason="refusal")))
    with pytest.raises(LLMUnavailable):
        await _llm(api).structured(
            session=db_session,
            feature=Feature.grade,
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert len(await _calls(db_session)) == 1


async def test_structured_records_each_fallback_attempt(db_session):
    usage = {
        **USAGE,
        "iterations": [
            {**USAGE, "type": "message", "model": "claude-opus-5-5", "output_tokens": 0},
            {**USAGE, "type": "fallback_message", "model": "claude-opus-5"},
        ],
    }
    message = _message('{"score": 1, "feedback": "Teilweise."}', model="claude-opus-5")
    message["usage"] = usage
    api = Api(httpx2.Response(200, json=message))
    await _llm(api).structured(
        session=db_session,
        feature=Feature.grade,
        system="s",
        content=CONTENT,
        schema=Grade,
        now=NOW,
    )
    calls = await _calls(db_session)
    assert [(c.model, c.cost_usd) for c in calls] == [
        ("claude-opus-5-5", Decimal("0.004000")),
        ("claude-opus-5", Decimal("0.010000")),
    ]


async def test_structured_api_error_is_unavailable(db_session, caplog):
    api = Api(
        httpx2.Response(
            400,
            json={"type": "error", "error": {"type": "invalid_request_error", "message": "kaputt"}},
        )
    )
    with pytest.raises(LLMUnavailable) as raised:
        await _llm(api).structured(
            session=db_session,
            feature=Feature.grade,
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert raised.value.reason == "Die Claude-API hat mit Fehler 400 geantwortet."
    assert "kaputt" in caplog.text
    assert raised.value.retryable is False


@pytest.mark.parametrize(
    ("response", "retryable"),
    [
        (httpx2.Response(408, json={"type": "error", "error": {"type": "timeout_error"}}), True),
        (httpx2.Response(409, json={"type": "error", "error": {"type": "conflict"}}), True),
        (httpx2.Response(429, json={"type": "error", "error": {"type": "rate_limit_error"}}), True),
        (httpx2.Response(500, json={"type": "error", "error": {"type": "api_error"}}), True),
        (httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}}), True),
        (httpx2.ConnectError("no route"), True),
        (httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request"}}), False),
        (
            httpx2.Response(413, json={"type": "error", "error": {"type": "request_too_large"}}),
            False,
        ),
    ],
)
async def test_submit_errors_say_whether_a_retry_can_help(db_session, response, retryable):
    api = Api(response, response)
    with pytest.raises(LLMUnavailable) as raised:
        await _llm(api).submit(
            session=db_session,
            feature=Feature.verify,
            custom_id="ver-7",
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert raised.value.retryable is retryable


async def test_a_refusal_is_not_retryable(db_session):
    api = Api(httpx2.Response(200, json=_message("", stop_reason="refusal")))
    with pytest.raises(LLMUnavailable) as raised:
        await _llm(api).structured(
            session=db_session,
            feature=Feature.grade,
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert raised.value.retryable is False


async def test_structured_invalid_json_is_unavailable(db_session):
    api = Api(httpx2.Response(200, json=_message('{"score": "viel"}')))
    with pytest.raises(LLMUnavailable):
        await _llm(api).structured(
            session=db_session,
            feature=Feature.grade,
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert len(await _calls(db_session)) == 1


async def test_structured_checks_budget_first(db_session):
    await record_call(db_session, Feature.grade, "claude-opus-5-5", Usage(125_000, 0, 0, 0), NOW)
    api = Api()
    with pytest.raises(BudgetExceeded):
        await _llm(api).structured(
            session=db_session,
            feature=Feature.grade,
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert api.requests == []


async def test_submit_creates_one_request_batch(db_session):
    api = Api(httpx2.Response(200, json=_batch("in_progress")))
    batch_id = await _llm(api).submit(
        session=db_session,
        feature=Feature.verify,
        custom_id="ver-7",
        system="Du prüfst Fragen.",
        content=CONTENT,
        schema=Grade,
        now=NOW,
    )
    assert batch_id == "msgbatch_1"
    assert api.requests[0].url.path == "/v1/messages/batches"
    assert api.requests[0].extensions["timeout"]["read"] <= 25
    [request] = api.body()["requests"]
    assert request["custom_id"] == "ver-7"
    params = request["params"]
    assert params["model"] == "claude-sonnet-5-5"
    assert "fallbacks" not in params
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert params["messages"] == [{"role": "user", "content": CONTENT}]
    assert params["output_config"]["effort"] == "medium"
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert await _calls(db_session) == []


async def test_submit_retries_once_within_the_shutdown_window(db_session):
    overloaded = httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})
    api = Api(overloaded, overloaded, httpx2.Response(200, json=_batch("in_progress")))
    with pytest.raises(LLMUnavailable):
        await _llm(api).submit(
            session=db_session,
            feature=Feature.generate,
            custom_id="gen-7",
            system="Du erzeugst Fragen.",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert len(api.requests) == 2
    assert all(r.extensions["timeout"]["read"] == 10 for r in api.requests)


async def test_submit_checks_budget_first(db_session):
    await record_call(
        db_session, Feature.generate, "claude-opus-5-5", Usage(2_500_000, 0, 0, 0), NOW
    )
    api = Api()
    with pytest.raises(BudgetExceeded):
        await _llm(api).submit(
            session=db_session,
            feature=Feature.generate,
            custom_id="gen-1",
            system="s",
            content=CONTENT,
            schema=Grade,
            now=NOW,
        )
    assert api.requests == []


async def _collect(db_session, api: Api):
    return await _llm(api).collect(
        session=db_session, batch_id="msgbatch_1", feature=Feature.verify, schema=Grade, now=NOW
    )


def _results(result: dict) -> httpx2.Response:
    line = json.dumps({"custom_id": "ver-7", "result": result})
    return httpx2.Response(200, content=line.encode() + b"\n")


async def test_collect_while_processing(db_session):
    api = Api(httpx2.Response(200, json=_batch("in_progress")))
    assert await _collect(db_session, api) is None
    assert await _calls(db_session) == []


async def test_collect_success_records_batch_cost(db_session):
    message = _message('{"score": 0, "feedback": "Falsch."}', model="claude-sonnet-5-5")
    api = Api(
        httpx2.Response(200, json=_batch("ended")),
        httpx2.Response(200, json=_batch("ended")),
        _results({"type": "succeeded", "message": message}),
    )
    assert await _collect(db_session, api) == Grade(score=0, feedback="Falsch.")
    [call] = await _calls(db_session)
    assert (call.feature, call.model, call.batch) == (Feature.verify, "claude-sonnet-5-5", True)
    assert call.cost_usd == Decimal("0.002000")


@pytest.mark.parametrize(
    "result",
    [
        {
            "type": "errored",
            "error": {
                "type": "error",
                "error": {"type": "overloaded_error", "message": "überlastet"},
            },
        },
        {"type": "expired"},
        {"type": "canceled"},
    ],
)
async def test_collect_failed_result_is_unavailable(db_session, result, caplog):
    api = Api(
        httpx2.Response(200, json=_batch("ended")),
        httpx2.Response(200, json=_batch("ended")),
        _results(result),
    )
    with pytest.raises(LLMUnavailable) as raised:
        await _collect(db_session, api)
    assert raised.value.reason.startswith("Der Batch ")
    if result["type"] == "errored":
        assert raised.value.reason == "Der Batch ist fehlgeschlagen."
        assert "überlastet" in caplog.text


async def test_collect_refusal_is_unavailable(db_session):
    message = _message("", stop_reason="refusal", model="claude-sonnet-5-5")
    api = Api(
        httpx2.Response(200, json=_batch("ended")),
        httpx2.Response(200, json=_batch("ended")),
        _results({"type": "succeeded", "message": message}),
    )
    with pytest.raises(LLMUnavailable):
        await _collect(db_session, api)
    assert len(await _calls(db_session)) == 1


async def test_collect_treats_a_network_error_as_still_processing(db_session):
    api = Api(httpx2.ConnectError("keine Verbindung"))
    assert await _collect(db_session, api) is None
