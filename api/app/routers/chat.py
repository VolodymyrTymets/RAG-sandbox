"""POST /chat/stream: the baseline RAG answer as server-sent events. Task: RAG-4.2 (ADR-117).

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event.
"""

from collections.abc import AsyncIterable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.core.errors import ErrorCode, ErrorResponse, ServiceUnavailableError
from app.core.security import TokenClaims
from app.dependencies import current_account, get_chat_service
from app.schemas.chat.chat import ChatStreamRequest, DoneEvent, ErrorEvent, TokenEvent
from app.services.chat.chat import ChatService
from app.services.chat.retrieval import RetrievedChunk

router = APIRouter(prefix="/chat", tags=["chat"])


@dataclass(frozen=True)
class ChatTurn:
    """The validated question and the chunks retrieved for it: what the stream needs, and nothing it must fetch."""

    question: str
    chunks: list[RetrievedChunk]


async def retrieved_turn(
    # The body is declared here only: declared on the route as well, FastAPI validates it twice and lists each error twice.
    body: ChatStreamRequest,
    # Listed before the service so that a bad token is a 401 before the question is embedded.
    _claims: Annotated[TokenClaims, Depends(current_account)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> ChatTurn:
    return ChatTurn(body.question, await service.retrieve(body.question))


@router.post(
    "/stream",
    response_class=EventSourceResponse,
    responses={
        401: {"model": ErrorResponse, "description": "No valid access token"},
        503: {
            "model": ErrorResponse,
            "description": "Ollama or Postgres is down; no stream was started",
        },
    },
)
async def stream_chat(
    turn: Annotated[ChatTurn, Depends(retrieved_turn)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the docs. Events: `token` (many), then `done`; or `token`s and one `error`."""
    try:
        # aclosing: when the client leaves, this generator is cancelled and the answer (and with it the model's own
        # stream) must be closed now, so Ollama stops generating.
        async with aclosing(
            service.stream_answer(turn.question, turn.chunks)
        ) as answer:
            async for text in answer:
                yield ServerSentEvent(event="token", data=TokenEvent(text=text))
    except ServiceUnavailableError:
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.SERVICE_UNAVAILABLE)
        )
        return
    yield ServerSentEvent(event="done", data=DoneEvent())
