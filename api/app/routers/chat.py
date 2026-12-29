"""/chat: the baseline RAG answer as server-sent events, and the stored chats. Tasks: RAG-4.2 (ADR-117), RAG-4.4.

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event. A complete answer is followed by its sources, then
`done` (ADR-122): only the whole answer says whether it used any.

The turn is stored before `sources` and `done` (ADR-124), so a stream that ends with `done` has been saved, and one
that ends with `error` or is abandoned has stored nothing in the chat tables. Its checkpoint may still be written (RAG-6.12): `load` rebuilds a state
that disagrees with the tables, and a failed new chat leaves a thread with no chat (ADR-150).

Each turn is traced (RAG-5.5). The trace starts with retrieval, so a request refused before it (401, 404, 422) leaves
none, and `get_turn_trace` ends it on every path: it is a dependency, whose exit runs after the last byte of the stream.
"""

import asyncio
import logging
from collections.abc import (
    AsyncGenerator,
    AsyncIterable,
    AsyncIterator,
)
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import new_id
from app.core.errors import (
    AppError,
    ErrorCode,
    ErrorResponse,
    ServiceUnavailableError,
)
from app.core.pagination import Page, PageParams, page_params
from app.core.security import TokenClaims
from app.core.tracing import ChatTrace
from app.dependencies import (
    get_chat_history_service,
    get_chat_history_turns_service,
    get_chat_service,
    get_chunk_grader,
    get_memory_recall,
    get_query_reformulator,
    get_summarizer,
    get_summary_tasks,
    get_thread_locks,
    get_trace_observer,
    get_turn_graph,
    get_turn_publisher,
    get_turn_tasks,
    live_account,
)
from app.graph.graph import Conversation, GraphBuilder, TurnEvent
from app.graph.memory.summarize.summarizer import ThreadSummarizer
from app.graph.memory.summarize.utils.summary_tasks import SummaryTasks
from app.graph.memory.summarize.utils.thread_locks import ThreadLocks
from app.graph.state import ChunksEvent, TurnContext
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
from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_history_service import ChatHistoryService
from app.services.chat.chat_history.chat_history_turns_service import (
    ChatHistoryTurnsService,
)
from app.services.chat.chat_history.chat_memory import ChatMemory
from app.services.chat.long_term_memory.memory_recall import MemoryRecalling
from app.services.chat.tracing.trace_observer import TraceObserver
from app.services.chat.tracing.turn_trace import TurnTrace
from app.services.chat.turn_publisher import TurnPublisher
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


@dataclass
class ChatTurn:
    """A turn whose graph has started: the chunks, and the answer's first piece, which the dependency waited for."""

    account_id: str
    # The chat the request named, or `None` for a new one; `thread_id` is the chat's id either way, made by the route for a new chat (RAG-6.12).
    session_id: str | None
    thread_id: str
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
    graph: Annotated[Conversation, Depends(get_turn_graph)],
    turns: Annotated[ChatHistoryTurnsService, Depends(get_chat_history_turns_service)],
    observer: Annotated[TraceObserver, Depends(get_trace_observer)],
    locks: Annotated[ThreadLocks, Depends(get_thread_locks)],
    memory_recall: Annotated[MemoryRecalling | None, Depends(get_memory_recall)],
) -> AsyncIterator[ChatTurn]:
    """Start the turn graph and wait for its first token, so a failure before it is a 503 and no byte of the stream is sent (ADR-117, ADR-148).

    The chat's lock is held from before the graph starts until this dependency exits, which is after the turn is stored (or abandoned): the
    exit of a dependency runs after the last byte of the stream.
    """
    # Before the question is embedded: a chat that is not the caller's is a 404 and no work is done.
    if body.session_id is not None:
        await turns.require_session(claims.account_id, body.session_id)
    # A new chat gets its id now: it is the thread of the conversation graph, and `record_turn` makes the chat with it.
    thread_id = body.session_id or new_id()
    async with locks.hold(thread_id):
        observer.begin(body.question, claims.account_id, body.session_id)
        memory = ChatMemory(turns, claims.account_id, thread_id)
        context = TurnContext(
            service,
            grader,
            reformulator,
            observer,
            memory,
            account_id=claims.account_id,
            memory_recall=memory_recall,
        )
        run = GraphBuilder.run(graph, body.question, [], context, thread_id)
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
                thread_id,
                body.question,
                chunks_event.chunks,
                first.text,
                run,
                context.stop,
                observer.traced,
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
    turns: Annotated[ChatHistoryTurnsService, Depends(get_chat_history_turns_service)],
    summarizer: Annotated[ThreadSummarizer | None, Depends(get_summarizer)],
    summary_tasks: Annotated[SummaryTasks, Depends(get_summary_tasks)],
    turn_publisher: Annotated[TurnPublisher, Depends(get_turn_publisher)],
    turn_tasks: Annotated[SummaryTasks, Depends(get_turn_tasks)],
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
        recorded = await turns.record_turn(
            turn.account_id,
            turn.session_id,
            turn.question,
            answer_text,
            # A "not found in the docs" answer lists no source, so it stores none (ADR-122).
            [chunk.chunk_id for chunk in turn.chunks] if entries else [],
            new_session_id=turn.thread_id if turn.session_id is None else None,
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
    session_id = recorded.session_id
    turn.trace.stored(session_id)
    turn.traced.outcome = "ok"
    if summarizer is not None:
        # In the background: `done` does not wait for the model (AC4). The summary is written after the turn is stored, so a failure of it loses nothing.
        summary_tasks.spawn(summarizer.run(turn.thread_id))
    # RAG-6.13: the memory extractor reads this event. Tracked and never awaited, so `sources`, `done` and the chat's lock do not wait for Kafka.
    turn_tasks.spawn(
        turn_publisher.publish(
            ChatTurnCompleted(
                account_id=turn.account_id,
                session_id=session_id,
                seq=recorded.answer_seq,
            )
        )
    )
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
