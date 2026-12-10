"""POST /chat/stream: the baseline RAG answer as server-sent events. Task: RAG-4.2 (ADR-117).

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event. A complete answer is followed by its sources, then
`done` (ADR-122): only the whole answer says whether it used any.

The turn is stored before `sources` and `done` (ADR-123), so a stream that ends with `done` has been saved, and one
that ends with `error` or is abandoned has stored nothing.
"""

from collections.abc import AsyncIterable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.core.errors import (
    AppError,
    ErrorCode,
    ErrorResponse,
    ServiceUnavailableError,
)
from app.core.security import TokenClaims
from app.dependencies import get_chat_history_service, get_chat_service, live_account
from app.schemas.chat.chat import (
    ChatStreamRequest,
    DoneEvent,
    ErrorEvent,
    SourceItem,
    SourcesEvent,
    TokenEvent,
)
from app.services.chat.chat import ChatService
from app.services.chat.chat_history import ChatHistoryService
from app.services.chat.retrieval import RetrievedChunk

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
    sources = [SourceItem.model_validate(entry) for entry in entries]
    yield ServerSentEvent(event="sources", data=SourcesEvent(sources=sources))
    yield ServerSentEvent(event="done", data=DoneEvent(session_id=session_id))
