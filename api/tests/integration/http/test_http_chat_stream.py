"""POST /api/v1/chat/stream over HTTP with a fake retriever and a fake model. Task: RAG-4.2.

The database and Ollama are the boundaries here, so they are faked; the route, the auth, the validation, the error
handlers and the middleware are the real ones. The streaming test uses a real socket, because the in-process ASGI
transport only returns when the response is complete.
"""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY
from utils.server import serving

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.security import TokenType, issue_token
from app.dependencies import get_chat_service, get_retrieval_service
from app.main import create_app
from app.services.chat.chat import ChatService
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.retrieval import RetrievedChunk

PATH = "/api/v1/chat/stream"
QUESTION = {"question": "What is a guard?"}
# Tokens carry a UUID subject; the route reads no account, so none has to exist.
ACCOUNT_ID = "33333333-3333-4333-8333-333333333333"

Event = tuple[str, dict[str, object]]
# What the `sources` event lists for `CHUNK` alone.
CHUNK_SOURCE = {"source_path": "guards.md", "headings": ["Guards"]}


# Built inside a function, not at import: the autouse fixture isolates the environment only for the test itself,
# and an import-time `Settings()` would read the developer's own DATABASE_URL.
def make_settings() -> Settings:
    return Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)


def auth_header() -> dict[str, str]:
    token = issue_token(make_settings(), ACCOUNT_ID, TokenType.ACCESS)
    return {"Authorization": f"Bearer {token}"}


def make_app(retriever: FakeRetriever, model: FakeModel) -> FastAPI:
    app = create_app(make_settings())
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
        ("done", {}),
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
    assert rest[-2:] == ["event: done", "data: {}"]


async def test_a_client_that_leaves_mid_answer_closes_the_model_stream() -> None:
    gate = asyncio.Event()  # never set: the model stays held after its first piece
    model = FakeModel(["first", "second"], gate=gate)
    app = make_app(FakeRetriever([CHUNK]), model)

    async with serving(app) as base_url, httpx.AsyncClient(base_url=base_url) as client:
        async with client.stream(
            "POST", PATH, json=QUESTION, headers=auth_header()
        ) as response:
            await asyncio.wait_for(anext(response.aiter_lines()), 5)
        # The client has gone; the server must close the model's stream so Ollama stops generating (AC10).
        await asyncio.wait_for(model.closed_event.wait(), 5)

    assert model.closed is True


async def test_no_chunk_gives_the_not_found_text_and_done_without_calling_the_model() -> (
    None
):
    model = FakeModel(["must not be used"])
    app = make_app(FakeRetriever([]), model)

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        ("done", {}),
    ]
    assert model.calls == []


async def test_the_distance_limit_of_the_settings_refuses_without_calling_the_model() -> (
    None
):
    # The real `get_chat_service`, so the setting is proven to reach the service; only the search is faked.
    settings = make_settings().model_copy(update={"retrieval_max_distance": 0.2})
    app = create_app(settings)
    app.dependency_overrides[get_retrieval_service] = lambda: FakeRetriever([CHUNK])
    model = FakeModel(["must not be used"])
    app.state.chat_model = model

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        ("done", {}),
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
        ("done", {}),
    ]


async def test_a_model_that_says_nothing_gets_the_not_found_text_and_no_sources() -> (
    None
):
    app = make_app(FakeRetriever([CHUNK]), FakeModel([]))

    response = await post(app, json=QUESTION, headers=auth_header())

    assert parse_events(response.text) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        ("done", {}),
    ]


async def test_a_model_that_fails_after_the_first_token_ends_with_an_error_event_and_no_done() -> (
    None
):
    model = FakeModel(["partial"], error=httpx.ConnectError("refused"))
    app = make_app(FakeRetriever([CHUNK]), model)

    response = await post(app, json=QUESTION, headers=auth_header())

    assert response.status_code == 200
    assert parse_events(response.text) == [
        ("token", {"text": "partial"}),
        ("error", {"code": "SERVICE_UNAVAILABLE"}),
    ]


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
