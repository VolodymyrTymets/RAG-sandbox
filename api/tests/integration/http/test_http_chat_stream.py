"""POST /api/v1/chat/stream over HTTP with a fake retriever, model and history. Tasks: RAG-4.2, RAG-4.4.

The database and Ollama are the boundaries here, so they are faked; the route, the auth, the validation, the error
handlers and the middleware are the real ones. The streaming test uses a real socket, because the in-process ASGI
transport only returns when the response is complete.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from fastapi import FastAPI, Request
from sqlalchemy.exc import DataError
from utils.chat import CHUNK, NEW_SESSION_ID, FakeHistory, FakeModel, FakeRetriever
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY
from utils.query_rewriter import FakeQueryRewriter
from utils.server import serving
from utils.tracing import FakeTracer

from app.config import Settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.security import TokenType, issue_token
from app.core.tracing import TracedChunk
from app.dependencies import (
    get_chat_history_service,
    get_chat_history_turns_service,
    get_chat_service,
    get_retrieval_service,
    get_tracer,
)
from app.main import create_app
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import (
    QueryRewriteUnavailable,
)

PATH = "/api/v1/chat/stream"
QUESTION = {"question": "What is a guard?"}
# Tokens carry a UUID subject; the route reads no account, so none has to exist.
ACCOUNT_ID = "33333333-3333-4333-8333-333333333333"

Event = tuple[str, dict[str, object]]
# What the `sources` event lists for `CHUNK` alone.
CHUNK_SOURCE = {"source_path": "guards.md", "headings": ["Guards"]}
# What `done` carries when the turn started a new chat.
DONE = ("done", {"session_id": NEW_SESSION_ID})


# Built inside a function, not at import: the autouse fixture isolates the environment only for the test itself,
# and an import-time `Settings()` would read the developer's own DATABASE_URL.
def make_settings() -> Settings:
    return Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)


def auth_header() -> dict[str, str]:
    token = issue_token(make_settings(), ACCOUNT_ID, TokenType.ACCESS)
    return {"Authorization": f"Bearer {token}"}


def make_app(
    retriever: FakeRetriever, model: FakeModel, history: FakeHistory | None = None
) -> FastAPI:
    app = create_app(make_settings())
    store = history or FakeHistory()
    app.dependency_overrides[get_chat_history_service] = lambda: store
    app.dependency_overrides[get_chat_history_turns_service] = lambda: store
    chat = ChatService(retriever, model, top_k=5, max_distance=0.55)
    app.dependency_overrides[get_chat_service] = lambda: chat
    return app


def parse_events(body: str) -> list[Event]:
    events: list[Event] = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


async def post(
    app: FastAPI, json: dict[str, str], headers: dict[str, str] | None = None
) -> httpx.Response:
    async with running_client(app) as client:
        return await client.post(PATH, json=json, headers=headers)


async def test_the_answer_is_streamed_as_token_events_then_sources_then_done() -> None:
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["A guard", " decides"]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert parse_events(response.text) == [
        ("token", {"text": "A guard"}),
        ("token", {"text": " decides"}),
        ("sources", {"sources": [CHUNK_SOURCE]}),
        DONE,
    ]


async def test_the_first_event_arrives_before_the_model_has_finished() -> None:
    gate = asyncio.Event()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["first", "second"], gate=gate))

    async with (
        serving(app) as base_url,
        httpx.AsyncClient(base_url=base_url) as client,
        client.stream("POST", PATH, json=QUESTION, headers=auth_header()) as response,
    ):
        lines: AsyncIterator[str] = response.aiter_lines()
        # The model is held after "first": this returns only if nothing between it and the socket buffers.
        first = [await asyncio.wait_for(anext(lines), 5) for _ in range(2)]
        gate.set()
        rest = [line async for line in lines if line]

    assert first == ["event: token", 'data: {"text":"first"}']
    done = f'data: {{"session_id":"{NEW_SESSION_ID}"}}'
    assert rest[-2:] == ["event: done", done]


async def test_a_client_that_leaves_mid_answer_closes_the_model_stream() -> None:
    gate = asyncio.Event()  # never set: the model stays held after its first piece
    model = FakeModel(["first", "second"], gate=gate)
    history = FakeHistory()
    app = make_app(FakeRetriever([CHUNK]), model, history)

    async with serving(app) as base_url, httpx.AsyncClient(base_url=base_url) as client:
        async with client.stream(
            "POST", PATH, json=QUESTION, headers=auth_header()
        ) as response:
            await asyncio.wait_for(anext(response.aiter_lines()), 5)
        # The client has gone; the server must close the model's stream so Ollama stops generating (AC10).
        await asyncio.wait_for(model.closed_event.wait(), 5)

    assert model.closed is True
    assert history.turns == []


async def test_no_chunk_gives_the_not_found_text_and_done_without_calling_the_model() -> (
    None
):
    model = FakeModel(["must not be used"])
    app = make_app(FakeRetriever([]), model)

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        DONE,
    ]
    assert model.calls == []


async def test_the_distance_limit_of_the_settings_refuses_without_calling_the_model() -> (
    None
):
    # The real `get_chat_service`, so the setting is proven to reach the service; only the search is faked.
    settings = make_settings().model_copy(update={"retrieval_max_distance": 0.2})
    app = create_app(settings)
    app.dependency_overrides[get_retrieval_service] = lambda: FakeRetriever([CHUNK])
    app.dependency_overrides[get_chat_history_service] = lambda: FakeHistory()
    app.dependency_overrides[get_chat_history_turns_service] = lambda: FakeHistory()
    model = FakeModel(["must not be used"])
    app.state.chat_model = model

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        DONE,
    ]
    assert model.calls == []


async def test_the_sources_are_each_file_and_section_once_nearest_first() -> None:
    chunks = [
        CHUNK,
        RetrievedChunk("c2", "pipes.md", ("Pipes",), "Pipes transform.", 0.3),
        RetrievedChunk("c3", "guards.md", ("Guards",), "More on guards.", 0.4),
    ]
    app = make_app(FakeRetriever(chunks), FakeModel(["ok"]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text)[-2] == (
        "sources",
        {"sources": [CHUNK_SOURCE, {"source_path": "pipes.md", "headings": ["Pipes"]}]},
    )


async def test_a_model_that_replies_not_found_gets_no_sources() -> None:
    # Split over two tokens: the rule reads the whole answer, not one piece.
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["Not found in ", "the docs."]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text)[-2:] == [
        ("sources", {"sources": []}),
        DONE,
    ]


async def test_a_model_that_says_nothing_gets_the_not_found_text_and_no_sources() -> (
    None
):
    app = make_app(FakeRetriever([CHUNK]), FakeModel([]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        DONE,
    ]


async def test_a_model_that_fails_after_the_first_token_ends_with_an_error_event_and_no_done() -> (
    None
):
    model = FakeModel(["partial"], error=httpx.ConnectError("refused"))
    history = FakeHistory()
    app = make_app(FakeRetriever([CHUNK]), model, history)

    response = await post(app, json=QUESTION, headers=auth_header())

    assert response.status_code == 200
    assert parse_events(response.text) == [
        ("token", {"text": "partial"}),
        ("error", {"code": "SERVICE_UNAVAILABLE"}),
    ]
    assert history.turns == []


async def test_retrieval_failing_before_the_stream_is_a_503_in_the_standard_shape() -> (
    None
):
    retriever = FakeRetriever([], error=ServiceUnavailableError())
    app = make_app(retriever, FakeModel(["unused"]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


async def test_a_request_without_a_token_is_a_401_and_the_question_is_never_embedded() -> (
    None
):
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever, FakeModel(["unused"]))

    response = await post(app, json=QUESTION)

    assert (response.status_code, retriever.calls) == (401, [])


async def test_authentication_is_checked_before_the_body() -> None:
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["unused"]))

    response = await post(app, json={"question": ""})

    assert response.status_code == 401


@pytest.mark.parametrize(
    "question",
    [
        pytest.param("", id="empty"),
        pytest.param("   \n ", id="only whitespace"),
        pytest.param("x" * 2001, id="too long"),
    ],
)
async def test_a_bad_question_is_a_422_in_the_standard_shape_and_starts_no_stream(
    question: str,
) -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever, FakeModel(["unused"]))

    response = await post(app, json={"question": question}, headers=auth_header())

    assert response.status_code == 422
    error = response.json()["error"]
    # One detail for the one broken rule: a duplicate would mean the body is validated twice.
    assert (error["code"], len(error["details"])) == ("VALIDATION_FAILED", 1)
    assert retriever.calls == []


async def test_the_question_is_trimmed_before_it_is_used() -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever, FakeModel(["ok"]))

    await post(app, json={"question": "  What is a guard?  "}, headers=auth_header())

    assert retriever.calls == [("What is a guard?", 5)]


async def test_the_finished_turn_is_stored_with_the_chunks_the_model_was_given() -> (
    None
):
    history = FakeHistory()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["A guard", " decides"]), history)

    await post(app, json=QUESTION, headers=auth_header())

    assert history.turns == [
        (ACCOUNT_ID, None, QUESTION["question"], "A guard decides", ["c1"])
    ]


@pytest.mark.parametrize(
    ("chunks", "pieces"),
    [
        pytest.param([], ["unused"], id="no chunk"),
        pytest.param([CHUNK], [NOT_FOUND_TEXT], id="the model says not found"),
    ],
)
async def test_a_not_found_answer_is_stored_with_no_chunk(
    chunks: list[RetrievedChunk], pieces: list[str]
) -> None:
    history = FakeHistory()
    app = make_app(FakeRetriever(chunks), FakeModel(pieces), history)

    await post(app, json=QUESTION, headers=auth_header())

    assert [turn[3:] for turn in history.turns] == [(NOT_FOUND_TEXT, [])]


async def test_a_turn_of_an_existing_chat_is_added_to_it() -> None:
    history = FakeHistory(sessions=("mine",))
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["ok"]), history)

    response = await post(
        app, json={**QUESTION, "session_id": "mine"}, headers=auth_header()
    )

    assert parse_events(response.text)[-1] == ("done", {"session_id": "mine"})
    assert [turn[1] for turn in history.turns] == ["mine"]


async def test_a_chat_that_is_not_the_caller_s_is_a_404_and_nothing_is_embedded() -> (
    None
):
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory()
    app = make_app(retriever, FakeModel(["unused"]), history)

    response = await post(
        app, json={**QUESTION, "session_id": "theirs"}, headers=auth_header()
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert (retriever.calls, history.turns) == ([], [])


async def test_a_deleted_account_is_a_401_and_the_question_is_never_embedded() -> None:
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory()
    history.live = False
    app = make_app(retriever, FakeModel(["unused"]), history)

    response = await post(app, json=QUESTION, headers=auth_header())

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert retriever.calls == []


@pytest.mark.parametrize(
    ("error", "code"),
    [
        pytest.param(ServiceUnavailableError(), "SERVICE_UNAVAILABLE", id="database"),
        pytest.param(NotFoundError(), "NOT_FOUND", id="chat gone"),
        pytest.param(
            DataError("insert", {}, Exception("refused")),
            "INTERNAL_SERVER_ERROR",
            id="the database refuses the data",
        ),
    ],
)
async def test_a_turn_that_cannot_be_stored_ends_with_an_error_and_no_done(
    error: Exception, code: str
) -> None:
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["ok"]), FakeHistory(error=error))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": "ok"}),
        ("error", {"code": code}),
    ]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"question": "a\x00b"}, id="NUL in the question"),
        pytest.param({"question": "q", "session_id": ""}, id="empty session id"),
        pytest.param({"question": "q", "session_id": "a\x00"}, id="NUL in the id"),
        pytest.param({"question": "q", "session_id": "x" * 65}, id="long session id"),
    ],
)
async def test_a_value_that_cannot_be_stored_is_a_422(body: dict[str, str]) -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever, FakeModel(["unused"]))

    response = await post(app, json=body, headers=auth_header())

    assert response.status_code == 422
    assert retriever.calls == []


# RAG-5.5: one trace per chat request that reaches retrieval.
TRACED_CHUNK = TracedChunk(
    "c1", "guards.md", ("Guards",), 0.25, "Guards decide access."
)


def make_traced_app(
    retriever: FakeRetriever, model: FakeModel, history: FakeHistory | None = None
) -> tuple[FastAPI, FakeTracer]:
    app = make_app(retriever, model, history)
    tracer = FakeTracer()
    app.dependency_overrides[get_tracer] = lambda: tracer
    return app, tracer


async def test_an_answered_question_is_traced_with_its_chunks_prompt_and_answer() -> (
    None
):
    model = FakeModel(["A guard", " decides"])
    app, tracer = make_traced_app(FakeRetriever([CHUNK]), model)

    await post(app, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.question, trace.account_id) == (QUESTION["question"], ACCOUNT_ID)
    assert trace.session_id == NEW_SESSION_ID
    assert trace.chunks == [TRACED_CHUNK]
    assert trace.model == "qwen3:8b"
    # What the trace shows is what the model was given.
    assert trace.prompt == [
        {"role": message.type, "content": message.text} for message in model.calls[0]
    ]
    assert trace.first_tokens == 2
    assert (trace.answer, trace.outcome) == ("A guard decides", "ok")
    # The model's step closes before the turn is stored, so a slow database is not shown as a slow model.
    assert (trace.generated, trace.steps) == (
        "A guard decides",
        ["generation_ended", "stored"],
    )


async def test_a_question_with_no_chunk_is_traced_without_a_generation() -> None:
    app, tracer = make_traced_app(FakeRetriever([]), FakeModel(["unused"]))

    await post(app, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.chunks, trace.prompt) == ([], None)
    assert (trace.answer, trace.outcome) == (NOT_FOUND_TEXT, "ok")


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ServiceUnavailableError(), id="dependency down"),
        pytest.param(RuntimeError("bug"), id="unexpected"),
    ],
)
async def test_a_failing_retrieval_is_traced_as_an_error(error: Exception) -> None:
    app, tracer = make_traced_app(FakeRetriever([], error=error), FakeModel(["unused"]))

    async with running_client(app, raise_app_exceptions=False) as client:
        await client.post(PATH, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.chunks, trace.answer, trace.outcome) == (None, "", "error")


async def test_a_model_failing_mid_answer_is_traced_as_an_error_with_the_partial_answer() -> (
    None
):
    model = FakeModel(["partial"], error=httpx.ConnectError("refused"))
    app, tracer = make_traced_app(FakeRetriever([CHUNK]), model)

    await post(app, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.answer, trace.outcome) == ("partial", "error")


async def test_a_turn_that_cannot_be_stored_is_traced_as_an_error() -> None:
    history = FakeHistory(error=ServiceUnavailableError())
    app, tracer = make_traced_app(FakeRetriever([CHUNK]), FakeModel(["ok"]), history)

    await post(app, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.answer, trace.outcome) == ("ok", "error")


async def test_an_unexpected_error_while_storing_is_traced_as_an_error() -> None:
    history = FakeHistory(error=RuntimeError("bug"))
    app, tracer = make_traced_app(FakeRetriever([CHUNK]), FakeModel(["ok"]), history)

    async with running_client(app, raise_app_exceptions=False) as client:
        await client.post(PATH, json=QUESTION, headers=auth_header())

    (trace,) = tracer.traces
    assert (trace.answer, trace.outcome) == ("ok", "error")


async def test_a_client_that_leaves_mid_answer_leaves_a_cancelled_trace() -> None:
    gate = asyncio.Event()  # never set: the model stays held after its first piece
    app, tracer = make_traced_app(
        FakeRetriever([CHUNK]), FakeModel(["first", "second"], gate=gate)
    )

    async with serving(app) as base_url, httpx.AsyncClient(base_url=base_url) as client:
        async with client.stream(
            "POST", PATH, json=QUESTION, headers=auth_header()
        ) as response:
            await asyncio.wait_for(anext(response.aiter_lines()), 5)
            outcome_while_streaming = tracer.traces[0].outcome
        await asyncio.wait_for(tracer.traces[0].ended.wait(), 5)

    # Open while the answer streamed, ended when the client left.
    assert outcome_while_streaming is None
    assert (tracer.traces[0].answer, tracer.traces[0].outcome) == (
        "first",
        "cancelled",
    )


@pytest.mark.parametrize(
    ("body", "headers_of", "status"),
    [
        pytest.param(QUESTION, dict, 401, id="no token"),
        pytest.param(
            {**QUESTION, "session_id": "theirs"}, auth_header, 404, id="not my chat"
        ),
        pytest.param({"question": ""}, auth_header, 422, id="bad question"),
    ],
)
async def test_a_request_refused_before_retrieval_leaves_no_trace(
    body: dict[str, str], headers_of: Callable[[], dict[str, str]], status: int
) -> None:
    app, tracer = make_traced_app(FakeRetriever([CHUNK]), FakeModel(["unused"]))

    response = await post(app, json=body, headers=headers_of())

    assert (response.status_code, tracer.traces) == (status, [])


def rewriting_app(
    retriever: FakeRetriever,
    model: FakeModel,
    history: FakeHistory,
    rewriter: FakeQueryRewriter,
    tracer: FakeTracer | None = None,
) -> FastAPI:
    app = create_app(make_settings())
    app.dependency_overrides[get_chat_history_service] = lambda: history
    app.dependency_overrides[get_chat_history_turns_service] = lambda: history
    chat = ChatService(
        retriever, model, top_k=5, max_distance=0.55, query_rewriter=rewriter
    )
    app.dependency_overrides[get_chat_service] = lambda: chat
    if tracer is not None:
        app.dependency_overrides[get_tracer] = lambda: tracer
    return app


async def test_a_follow_up_is_searched_as_its_rewrite_but_asked_stored_and_traced_as_written() -> (
    None
):
    retriever = FakeRetriever([CHUNK])
    model = FakeModel(["Use @UseGuards()"])
    history = FakeHistory(sessions=("chat-1",))
    history.earlier = [StoredTurn("What is a guard?", "A class that decides access.")]
    rewriter = FakeQueryRewriter("How do I apply a guard to a controller?")
    tracer = FakeTracer()
    app = rewriting_app(retriever, model, history, rewriter, tracer)
    body = {"question": "How do I apply it?", "session_id": "chat-1"}

    response = await post(app, json=body, headers=auth_header())

    assert response.status_code == 200
    assert retriever.calls == [("How do I apply a guard to a controller?", 5)]
    # RAG-6.12: the rewrite reads the conversation state, which a missing checkpoint rebuilds from the stored turns (the last 20) once.
    assert history.recent_calls == [20]
    assert rewriter.calls == [("How do I apply it?", history.earlier)]
    assert [turn[2] for turn in history.turns] == ["How do I apply it?"]
    assert tracer.traces[0].question == "How do I apply it?"
    assert "How do I apply it?" in str(model.calls[0][-1].content)
    assert "a controller?" not in str(model.calls[0][-1].content)


async def test_a_first_question_has_no_history_to_read_and_is_searched_as_asked() -> (
    None
):
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory()
    rewriter = FakeQueryRewriter("never used")
    app = rewriting_app(retriever, FakeModel(["a"]), history, rewriter)

    await post(app, json=QUESTION, headers=auth_header())

    assert (retriever.calls, history.recent_calls) == ([("What is a guard?", 5)], [])


async def test_with_the_rewrite_off_a_chat_with_no_stored_turn_is_counted_and_not_read() -> (
    None
):
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory(sessions=("chat-1",))
    app = make_app(retriever, FakeModel(["a"]), history)

    await post(app, json={**QUESTION, "session_id": "chat-1"}, headers=auth_header())

    # RAG-6.12: the conversation graph counts the stored turns once per turn; with none there is nothing to read (it replaces the ADR-139 check that no turn is read).
    assert (retriever.calls, history.recent_calls, history.count_calls) == (
        [("What is a guard?", 5)],
        [],
        [(ACCOUNT_ID, "chat-1")],
    )


async def test_a_rewriter_that_cannot_answer_is_a_503_before_any_search_or_trace(
    caplog: pytest.LogCaptureFixture,
) -> None:
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory(sessions=("chat-1",))
    history.earlier = [StoredTurn("q", "a")]
    tracer = FakeTracer()
    rewriter = FakeQueryRewriter(error=QueryRewriteUnavailable())
    app = rewriting_app(retriever, FakeModel(["a"]), history, rewriter, tracer)

    response = await post(
        app,
        json={"question": "How do I apply it?", "session_id": "chat-1"},
        headers=auth_header(),
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert (retriever.calls, tracer.traces, history.turns) == ([], [], [])
    assert "How do I apply" not in caplog.text


async def test_a_chat_of_another_account_is_not_found_before_the_rewriter_is_asked() -> (
    None
):
    history = FakeHistory(sessions=())
    rewriter = FakeQueryRewriter()
    app = rewriting_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history, rewriter)

    response = await post(
        app, json={**QUESTION, "session_id": "theirs"}, headers=auth_header()
    )

    assert (response.status_code, rewriter.calls, history.recent_calls) == (404, [], [])


@pytest.mark.parametrize(("on", "turns"), [(True, 4), (False, 0)], ids=["on", "off"])
def test_the_app_s_chat_service_has_the_rewriter_of_the_settings(
    on: bool, turns: int
) -> None:
    # The real wiring (`create_app` to `get_chat_service`): a dropped argument would quietly turn the technique off.
    settings = make_settings().model_copy(
        update={"chat_query_rewrite": on, "chat_rewrite_history_turns": 4}
    )
    app = create_app(settings)
    # Building the retrieval service opens no connection, so a placeholder factory is enough here.
    app.state.session_factory = object()
    request = Request({"type": "http", "app": app})

    chat = get_chat_service(request, settings, get_retrieval_service(request, settings))

    assert chat.history_turns == turns
