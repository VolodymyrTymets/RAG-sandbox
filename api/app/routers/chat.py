"""/chat: the baseline RAG answer as server-sent events, and the stored chats. Tasks: RAG-4.2 (ADR-117), RAG-4.4.

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event. A complete answer is followed by its sources, then
`done` (ADR-122): only the whole answer says whether it used any.

The turn is stored before `sources` and `done` (ADR-124), so a stream that ends with `done` has been saved, and one
that ends with `error` or is abandoned has stored nothing.
"""

import logging
from collections.abc import AsyncIterable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import (
    AppError,
    ErrorCode,
    ErrorResponse,
    ServiceUnavailableError,
)
from app.core.pagination import Page, PageParams, page_params
from app.core.security import TokenClaims
from app.dependencies import get_chat_history_service, get_chat_service, live_account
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
from app.services.chat.chat_history import ChatHistoryService
from app.services.chat.retrieval import RetrievedChunk

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


@dataclass(frozen=True)
class ChatTurn:
    """The validated question and the chunks retrieved for it: what the stream needs, and nothing it must fetch."""

    account_id: str
    session_id: str | None
    question: str
    chunks: list[RetrievedChunk]


async def retrieved_turn(
    # The body is declared here only: declared on the route as well, FastAPI validates it twice and lists each error twice.
    body: ChatStreamRequest,
    # Listed before the service so that a bad token is a 401 before the question is embedded.
    claims: Annotated[TokenClaims, Depends(live_account)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
) -> ChatTurn:
    # Before the question is embedded: a chat that is not the caller's is a 404 and no work is done.
    if body.session_id is not None:
        await history.require_session(claims.account_id, body.session_id)
    chunks = await service.retrieve(body.question)
    return ChatTurn(claims.account_id, body.session_id, body.question, chunks)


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
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the docs. Events: `token` (many), `sources`, `done`; or `token`s and one `error`."""
    pieces: list[str] = []
    try:
        # aclosing: when the client leaves, this generator is cancelled and the answer (and with it the model's own
        # stream) must be closed now, so Ollama stops generating.
        async with aclosing(
            service.stream_answer(turn.question, turn.chunks)
        ) as answer:
            async for text in answer:
                pieces.append(text)
                yield ServerSentEvent(event="token", data=TokenEvent(text=text))
    except ServiceUnavailableError:
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.SERVICE_UNAVAILABLE)
        )
        return
    answer_text = "".join(pieces)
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
        # The database went away, or the chat did, while the model was answering.
        yield ServerSentEvent(event="error", data=ErrorEvent(code=error.code))
        return
    except SQLAlchemyError as error:
        # A bug, not a lost connection. The 200 is sent, so an event is the only way left to say the turn is not stored.
        # The class only: the text of a database error can carry the question or the answer (D8).
        logger.error("storing the turn failed: %s", type(error).__name__)
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.INTERNAL_SERVER_ERROR)
        )
        return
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
