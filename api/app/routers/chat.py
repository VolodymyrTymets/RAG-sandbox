"""POST /chat/stream: the baseline RAG answer as server-sent events. Task: RAG-4.2 (ADR-117).

Retrieval is a dependency, not part of the generator: a dependency that fails answers a plain 503 before any byte of the
stream is sent, while an exception inside the generator would only break the connection. The generator catches the one
failure it can report, the model being down, as an `error` event.
"""

from collections.abc import AsyncIterable
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.core.errors import ErrorCode, ErrorResponse, ServiceUnavailableError
from app.core.security import TokenClaims
from app.dependencies import current_account, get_chat_service
from app.schemas.chat import ChatStreamRequest, DoneEvent, ErrorEvent, TokenEvent
from app.services.chat import ChatService
from app.services.retrieval import RetrievedChunk

router = APIRouter(prefix="/chat", tags=["chat"])


async def retrieved_chunks(
    body: ChatStreamRequest,
    # Listed before the service so that a bad token is a 401 before the question is embedded.
    _claims: Annotated[TokenClaims, Depends(current_account)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> list[RetrievedChunk]:
    return await service.retrieve(body.question)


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
    body: ChatStreamRequest,
    service: Annotated[ChatService, Depends(get_chat_service)],
    chunks: Annotated[list[RetrievedChunk], Depends(retrieved_chunks)],
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the docs. Events: `token` (many), then `done`; or `token`s and one `error`."""
    try:
        async for text in service.stream_answer(body.question, chunks):
            yield ServerSentEvent(event="token", data=TokenEvent(text=text))
    except ServiceUnavailableError:
        yield ServerSentEvent(
            event="error", data=ErrorEvent(code=ErrorCode.SERVICE_UNAVAILABLE)
        )
        return
    yield ServerSentEvent(event="done", data=DoneEvent())
