"""/chat: the baseline RAG answer as server-sent events, and the stored chats. Tasks: RAG-4.2 (ADR-117), RAG-4.4.

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event. A complete answer is followed by its sources, then
`done` (ADR-122): only the whole answer says whether it used any.

The turn is stored before `sources` and `done` (ADR-124), so a stream that ends with `done` has been saved, and one
that ends with `error` or is abandoned has stored nothing.

Each turn is traced (RAG-5.5). The trace starts with retrieval, so a request refused before it (401, 404, 422) leaves
none, and `turn_trace` ends it on every path: it is a dependency, whose exit runs after the last byte of the stream.
"""

import logging
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.core.errors import (
    AppError,
    ErrorCode,
    ErrorResponse,
    ServiceUnavailableError,
)
from app.core.pagination import Page, PageParams, page_params
from app.core.security import TokenClaims
from app.core.tracing import ChatTrace, ChatTracer, Outcome, TracedChunk
from app.dependencies import (
    app_settings,
    get_chat_history_service,
    get_chat_service,
    get_tracer,
    live_account,
)
from app.schemas.chat.chat import (
    ChatStreamRequest,
    DoneEvent,
    ErrorEvent,
    SessionId,
    SourceItem,
    SourcesEvent,
    TokenEvent,
)
from app.schemas.chat.history import ChatMessageItem, ChatSessionItem
from app.services.chat.chat import ChatService
from app.services.chat.chat_history import ChatHistoryService, StoredTurn
from app.services.chat.retrieval.chunks import RetrievedChunk

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


class TurnTrace:
    """The trace of this request and what is known about how it went, until it ends."""

    def __init__(self, tracer: ChatTracer) -> None:
        self._tracer = tracer
        self._trace: ChatTrace | None = None
        self.answer: list[str] = []
        # What it stays when nobody says otherwise: the client left and the stream was cancelled.
        self.outcome: Outcome = "cancelled"

    def start(
        self, question: str, account_id: str, session_id: str | None
    ) -> ChatTrace:
        self._trace = self._tracer.start_chat(
            question, account_id=account_id, session_id=session_id
        )
        return self._trace

    def end(self) -> None:
        if self._trace is not None:
            self._trace.end("".join(self.answer), self.outcome)


async def turn_trace(
    tracer: Annotated[ChatTracer, Depends(get_tracer)],
) -> AsyncIterator[TurnTrace]:
    turn = TurnTrace(tracer)
    try:
        yield turn
    except Exception:
        turn.outcome = "error"
        raise
    finally:
        turn.end()


@dataclass(frozen=True)
class ChatTurn:
    """The validated question and the chunks retrieved for it: what the stream needs, and nothing it must fetch."""

    account_id: str
    session_id: str | None
    question: str
    chunks: list[RetrievedChunk]
    traced: TurnTrace
    trace: ChatTrace


async def retrieved_turn(
    # The body is declared here only: declared on the route as well, FastAPI validates it twice and lists each error twice.
    body: ChatStreamRequest,
    # Listed before the service so that a bad token is a 401 before the question is embedded.
    claims: Annotated[TokenClaims, Depends(live_account)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
    # "request", not "function": the trace must stay open while the answer streams.
    traced: Annotated[TurnTrace, Depends(turn_trace, scope="request")],
) -> ChatTurn:
    # Before the question is embedded: a chat that is not the caller's is a 404 and no work is done.
    turns: list[StoredTurn] = []
    if body.session_id is not None:
        await history.require_session(claims.account_id, body.session_id)
        # No turn is read while the rewrite is off (`history_turns` is 0), so the baseline path has no extra query (ADR-139).
        turns = await history.recent_turns(
            claims.account_id, body.session_id, service.history_turns
        )
    # Before the trace starts, so the `retrieval` step does not include the model call; only the search reads the standalone form.
    searched = await service.standalone_question(body.question, turns)
    trace = traced.start(body.question, claims.account_id, body.session_id)
    chunks = await service.retrieve(searched)
    trace.retrieved(
        [
            TracedChunk(
                chunk.chunk_id,
                chunk.source_path,
                chunk.headings,
                chunk.distance,
                chunk.content,
            )
            for chunk in chunks
        ]
    )
    return ChatTurn(
        claims.account_id, body.session_id, body.question, chunks, traced, trace
    )


@router.post(
    "/stream",
    response_class=EventSourceResponse,
    responses={
        401: {"model": ErrorResponse, "description": "No valid access token"},
        404: {"model": ErrorResponse, "description": "No such chat of this account"},
        503: {
            "model": ErrorResponse,
            "description": "Ollama or Postgres is down; no stream was started",
        },
    },
)
async def stream_chat(
    turn: Annotated[ChatTurn, Depends(retrieved_turn)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the docs. Events: `token` (many), `sources`, `done`; or `token`s and one `error`."""
    pieces = turn.traced.answer
    # With no chunk the model is not asked, so there is no generation to show.
    if turn.chunks:
        turn.trace.generation_started(
            settings.ollama_llm_model,
            [
                {"role": message.type, "content": message.text}
                for message in service.prompt(turn.question, turn.chunks)
            ],
        )
    try:
        # aclosing: when the client leaves, this generator is cancelled and the answer (and with it the model's own
        # stream) must be closed now, so Ollama stops generating.
        async with aclosing(
            service.stream_answer(turn.question, turn.chunks)
        ) as answer:
            async for text in answer:
                turn.trace.first_token()
                pieces.append(text)
                yield ServerSentEvent(event="token", data=TokenEvent(text=text))
    except ServiceUnavailableError:
        turn.traced.outcome = "error"
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.SERVICE_UNAVAILABLE)
        )
        return
    answer_text = "".join(pieces)
    # Before the turn is stored: the generation step is the model's time only.
    turn.trace.generation_ended(answer_text)
    entries = service.sources(answer_text, turn.chunks)
    try:
        session_id = await history.record_turn(
            turn.account_id,
            turn.session_id,
            turn.question,
            answer_text,
            # A "not found in the docs" answer lists no source, so it stores none (ADR-122).
            [chunk.chunk_id for chunk in turn.chunks] if entries else [],
        )
    except AppError as error:
        turn.traced.outcome = "error"
        # The database went away, or the chat did, while the model was answering.
        yield ServerSentEvent(event="error", data=ErrorEvent(code=error.code))
        return
    except SQLAlchemyError as error:
        turn.traced.outcome = "error"
        # A bug, not a lost connection. The 200 is sent, so an event is the only way left to say the turn is not stored.
        # The class only: the text of a database error can carry the question or the answer (D8).
        logger.error("storing the turn failed: %s", type(error).__name__)
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.INTERNAL_SERVER_ERROR)
        )
        return
    turn.trace.stored(session_id)
    turn.traced.outcome = "ok"
    sources = [SourceItem.model_validate(entry) for entry in entries]
    yield ServerSentEvent(event="sources", data=SourcesEvent(sources=sources))
    yield ServerSentEvent(event="done", data=DoneEvent(session_id=session_id))


_READ_ERRORS: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "No valid access token"},
    503: {"model": ErrorResponse, "description": "Postgres is down"},
}


@router.get("/sessions", response_model=Page[ChatSessionItem], responses=_READ_ERRORS)
async def list_chat_sessions(
    # Listed before the paging so that a bad token is a 401 before the query string is judged.
    claims: Annotated[TokenClaims, Depends(live_account)],
    params: Annotated[PageParams, Depends(page_params)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
) -> Page[ChatSessionItem]:
    """The caller's chats, most recently used first. Sort fields: `created_at`, `updated_at`."""
    chats, total = await history.list_sessions(claims.account_id, params)
    return Page(
        items=[ChatSessionItem.model_validate(chat) for chat in chats], total=total
    )


@router.get(
    "/sessions/{session_id}/messages",
    response_model=Page[ChatMessageItem],
    responses={
        **_READ_ERRORS,
        404: {"model": ErrorResponse, "description": "No such chat of this account"},
    },
)
async def list_chat_messages(
    session_id: Annotated[SessionId, Path()],
    claims: Annotated[TokenClaims, Depends(live_account)],
    params: Annotated[PageParams, Depends(page_params)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
) -> Page[ChatMessageItem]:
    """The messages of one of the caller's chats, oldest first, each answer with its sources."""
    messages, total = await history.list_messages(claims.account_id, session_id, params)
    return Page(
        items=[ChatMessageItem.model_validate(message) for message in messages],
        total=total,
    )
