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

import asyncio
import logging
from collections.abc import (
    AsyncGenerator,
    AsyncIterable,
    AsyncIterator,
    Sequence,
)
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langgraph.graph.state import CompiledStateGraph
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
    get_chunk_grader,
    get_query_reformulator,
    get_tracer,
    get_turn_graph,
    live_account,
)
from app.graph.graph import GraphBuilder, TurnEvent
from app.graph.state import ChunksEvent, RAGState, TurnContext
from app.graph.state import TokenEvent as GraphTokenEvent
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
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating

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


class TraceObserver:
    """Reports the steps of the turn graph to the trace of RAG-5.5, in the order the old route did: the trace starts with the search."""

    def __init__(
        self,
        traced: TurnTrace,
        service: ChatService,
        model: str,
        question: str,
        account_id: str,
        session_id: str | None,
    ) -> None:
        self._traced = traced
        self._service = service
        self._model = model
        self._question = question
        self._account_id = account_id
        self._session_id = session_id
        self._trace: ChatTrace | None = None

    @property
    def trace(self) -> ChatTrace:
        # A turn abandoned before its first search never reported one; the trace is then started late, and ended with it.
        if self._trace is None:
            self._trace = self._traced.start(
                self._question, self._account_id, self._session_id
            )
        return self._trace

    def searching(self) -> None:
        _ = self.trace

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        self.trace.retrieved(
            [
                TracedChunk(
                    chunk.chunk_id,
                    chunk.source_path,
                    chunk.headings,
                    chunk.distance,
                    chunk.content,
                )
                for chunk in chunks
            ],
            attempts,
        )

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        self.trace.generation_started(
            self._model,
            [
                {"role": message.type, "content": message.text}
                for message in self._service.prompt(question, chunks)
            ],
        )


@dataclass
class ChatTurn:
    """A turn whose graph has started: the chunks, and the answer's first piece, which the dependency waited for."""

    account_id: str
    session_id: str | None
    question: str
    chunks: list[RetrievedChunk]
    first_text: str
    events: AsyncGenerator[TurnEvent]
    stop: asyncio.Event
    traced: TurnTrace
    trace: ChatTrace

    async def pieces(self) -> AsyncGenerator[str]:
        """The answer's pieces in order: the first one, then what the graph still sends."""
        yield self.first_text
        async for event in self.events:
            if isinstance(event, GraphTokenEvent):
                yield event.text


async def chat_turn(
    # The body is declared here only: declared on the route as well, FastAPI validates it twice and lists each error twice.
    body: ChatStreamRequest,
    # Listed before the service so that a bad token is a 401 before the question is embedded.
    claims: Annotated[TokenClaims, Depends(live_account)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    grader: Annotated[ChunkGrading, Depends(get_chunk_grader)],
    reformulator: Annotated[QueryReformulating, Depends(get_query_reformulator)],
    graph: Annotated[
        CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState],
        Depends(get_turn_graph),
    ],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
    settings: Annotated[Settings, Depends(app_settings)],
    # "request", not "function": the trace must stay open while the answer streams.
    traced: Annotated[TurnTrace, Depends(turn_trace, scope="request")],
) -> AsyncIterator[ChatTurn]:
    """Start the turn graph and wait for its first token, so a failure before it is a 503 and no byte of the stream is sent (ADR-117, ADR-148)."""
    # Before the question is embedded: a chat that is not the caller's is a 404 and no work is done.
    turns: list[StoredTurn] = []
    if body.session_id is not None:
        await history.require_session(claims.account_id, body.session_id)
        # No turn is read while the rewrite is off (`history_turns` is 0), so the baseline path has no extra query (ADR-139).
        turns = await history.recent_turns(
            claims.account_id, body.session_id, service.history_turns
        )
    observer = TraceObserver(
        traced,
        service,
        settings.ollama_llm_model,
        body.question,
        claims.account_id,
        body.session_id,
    )
    context = TurnContext(service, grader, reformulator, observer)
    run = GraphBuilder.run(graph, body.question, turns, context)
    try:
        chunks_event = await anext(run, None)
        first = await anext(run, None)
        if not isinstance(chunks_event, ChunksEvent) or not isinstance(
            first, GraphTokenEvent
        ):
            # The graph always sends the chunks and then at least one piece; anything else is a bug, not a refusal.
            logger.error("the chat turn graph sent no answer to start the stream")
            raise ServiceUnavailableError
        yield ChatTurn(
            claims.account_id,
            body.session_id,
            body.question,
            chunks_event.chunks,
            first.text,
            run,
            context.stop,
            traced,
            observer.trace,
        )
    finally:
        # Without an await first: Starlette cancels the response with a scope that interrupts every await after it (R0 of RAG-6.10).
        context.stop.set()
        await run.aclose()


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
    turn: Annotated[ChatTurn, Depends(chat_turn)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the docs. Events: `token` (many), `sources`, `done`; or `token`s and one `error`."""
    pieces = turn.traced.answer
    try:
        # aclosing: when the client leaves, this generator is cancelled and the graph's stream closed now; `stop` ends the model's.
        async with aclosing(turn.pieces()) as answer:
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
    finally:
        turn.stop.set()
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
