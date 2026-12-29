"""POST /api/v1/chat/stream through the chat turn graph, with the corrective loop and without it. Task: RAG-6.10 (ADR-148).

The retriever, the chat model, the grader, the reformulator and the history are the boundaries, so they are faked; the route,
the graph, the auth and the error handlers are the real ones.
"""

import json
import logging

import httpx
import pytest
from fastapi import FastAPI
from utils.chat import CHUNK, NEW_SESSION_ID, FakeHistory, FakeModel
from utils.client import running_client
from utils.corrective import (
    FakeGrader,
    FakeReformulator,
    FakeStructuredModel,
    ScriptedRetriever,
)
from utils.jwt import ACCESS_KEY, REFRESH_KEY
from utils.tracing import FakeTracer

from app.config import Settings
from app.core.security import TokenType, issue_token
from app.dependencies import (
    get_chat_history_service,
    get_chat_history_turns_service,
    get_chat_service,
    get_chunk_grader,
    get_query_reformulator,
    get_tracer,
)
from app.main import create_app
from app.services.chat.chat import ChatService
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrader, ChunkGrading

PATH = "/api/v1/chat/stream"
QUESTION = "What is a guard?"
OTHER = "How do guards decide access?"
ACCOUNT_ID = "33333333-3333-4333-8333-333333333333"
LATER = RetrievedChunk("c2", "guards.md", ("Guards", "Use"), "Use @UseGuards().", 0.2)


def auth_header() -> dict[str, str]:
    settings = Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)
    token = issue_token(settings, ACCOUNT_ID, TokenType.ACCESS)
    return {"Authorization": f"Bearer {token}"}


class Rig:
    """The app with its fakes, kept so a test reads what each of them saw."""

    def __init__(
        self,
        retriever: ScriptedRetriever,
        model: FakeModel,
        grader: ChunkGrading,
        reformulator: FakeReformulator | None = None,
    ) -> None:
        self.retriever = retriever
        self.model = model
        self.grader = grader
        self.reformulator = reformulator or FakeReformulator([OTHER])
        self.history = FakeHistory()
        self.tracer = FakeTracer()
        settings = Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)
        self.app: FastAPI = create_app(settings)
        chat = ChatService(retriever, model, top_k=5, max_distance=0.55)
        self.app.dependency_overrides[get_chat_service] = lambda: chat
        self.app.dependency_overrides[get_chat_history_service] = lambda: self.history
        self.app.dependency_overrides[get_chat_history_turns_service] = lambda: (
            self.history
        )
        self.app.dependency_overrides[get_chunk_grader] = lambda: self.grader
        self.app.dependency_overrides[get_query_reformulator] = lambda: (
            self.reformulator
        )
        self.app.dependency_overrides[get_tracer] = lambda: self.tracer

    async def ask(self) -> httpx.Response:
        async with running_client(self.app) as client:
            return await client.post(
                PATH, json={"question": QUESTION}, headers=auth_header()
            )


def events(response: httpx.Response) -> list[tuple[str, dict[str, object]]]:
    parsed: list[tuple[str, dict[str, object]]] = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        parsed.append((fields["event"], json.loads(fields["data"])))
    return parsed


async def test_a_rejected_search_is_redone_with_the_reformulation_and_the_answer_comes_from_it() -> (
    None
):
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK], OTHER: [LATER]}),
        FakeModel(["Use ", "guards"]),
        FakeGrader([False, True]),
    )

    response = await rig.ask()

    assert response.status_code == 200
    assert events(response) == [
        ("token", {"text": "Use "}),
        ("token", {"text": "guards"}),
        (
            "sources",
            {"sources": [{"source_path": "guards.md", "headings": ["Guards", "Use"]}]},
        ),
        ("done", {"session_id": NEW_SESSION_ID}),
    ]
    assert rig.retriever.queries == [QUESTION, OTHER]
    assert rig.history.turns == [(ACCOUNT_ID, None, QUESTION, "Use guards", ["c2"])]


async def test_a_turn_the_grader_keeps_rejecting_ends_as_not_found_and_stores_no_source() -> (
    None
):
    model = FakeModel(["never"])
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK], OTHER: [CHUNK], "again": [CHUNK]}),
        model,
        FakeGrader([False]),
        FakeReformulator([OTHER, "again"]),
    )

    response = await rig.ask()

    assert events(response) == [
        ("token", {"text": NOT_FOUND_TEXT}),
        ("sources", {"sources": []}),
        ("done", {"session_id": NEW_SESSION_ID}),
    ]
    assert (model.calls, rig.history.turns[0][4]) == ([], [])
    trace = rig.tracer.traces[0]
    assert (trace.attempts, trace.chunks, trace.model) == (3, [], None)


async def test_the_trace_holds_the_attempts_the_model_and_the_steps_after_the_tokens() -> (
    None
):
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK], OTHER: [LATER]}),
        FakeModel(["ok"]),
        FakeGrader([False, True]),
    )

    await rig.ask()

    trace = rig.tracer.traces[0]
    assert (trace.attempts, [chunk.chunk_id for chunk in trace.chunks or []]) == (
        2,
        ["c2"],
    )
    assert (trace.model, trace.first_tokens, trace.steps) == (
        Settings().ollama_llm_model,
        1,
        ["generation_ended", "stored"],
    )


async def test_with_the_technique_off_the_search_is_graded_once_and_never_reformulated() -> (
    None
):
    reformulator = FakeReformulator(["unused"])
    grader = FakeGrader([True], max_retries=0)
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK]}), FakeModel(["a"]), grader, reformulator
    )

    response = await rig.ask()

    assert response.status_code == 200
    assert (len(grader.calls), reformulator.calls, rig.retriever.queries) == (
        1,
        [],
        [QUESTION],
    )


async def test_a_chat_model_that_is_down_before_its_first_piece_is_a_503_with_no_stream() -> (
    None
):
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK]}),
        FakeModel([], error=httpx.ConnectError("refused")),
        FakeGrader([True], max_retries=0),
    )

    response = await rig.ask()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert (rig.history.turns, rig.tracer.traces[0].outcome) == ([], "error")


async def test_a_grader_that_cannot_answer_is_a_503_before_the_stream_and_logs_no_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel(["never"])
    # The real grader over a model that fails, so its own logging is what is read.
    grader = ChunkGrader(
        FakeStructuredModel(error=httpx.ConnectError(QUESTION)), max_retries=2
    )
    rig = Rig(ScriptedRetriever({QUESTION: [CHUNK]}), model, grader)

    with caplog.at_level(logging.DEBUG):
        response = await rig.ask()

    assert response.status_code == 503
    assert (model.calls, rig.history.turns) == ([], [])
    assert QUESTION not in caplog.text


async def test_a_model_that_fails_after_its_first_piece_is_an_error_event() -> None:
    rig = Rig(
        ScriptedRetriever({QUESTION: [CHUNK]}),
        FakeModel(["partial"], error=httpx.ConnectError("refused")),
        FakeGrader([True], max_retries=0),
    )

    response = await rig.ask()

    assert events(response) == [
        ("token", {"text": "partial"}),
        ("error", {"code": "SERVICE_UNAVAILABLE"}),
    ]
    assert rig.history.turns == []
