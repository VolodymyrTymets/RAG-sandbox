"""The request and the events of `POST /chat/stream`. Tasks: RAG-4.2 (ADR-117), RAG-4.3 (ADR-122), RAG-4.4 (ADR-123)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.errors import ErrorCode

MAX_QUESTION_LENGTH = 2000

# Trimmed first, so a question of spaces is empty and refused.
# No NUL: Postgres text cannot hold one, and the turn is stored (RAG-4.4).
_NO_NUL = r"^[^\x00]*$"
Question = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_QUESTION_LENGTH,
        pattern=_NO_NUL,
    ),
]
# A chat's id as the server gave it. Not typed as a UUID: an id that names no chat is "not found", whatever its shape.
SessionId = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=_NO_NUL)
]


class ChatStreamRequest(BaseModel):
    question: Question
    session_id: SessionId | None = None


class TokenEvent(BaseModel):
    """`event: token`: one piece of the answer; the pieces joined are the answer."""

    text: str


class SourceItem(BaseModel):
    """A file of the docs and a heading path inside it, outermost first; no headings for text before the first one."""

    model_config = ConfigDict(from_attributes=True)

    source_path: str
    headings: list[str]


class SourcesEvent(BaseModel):
    """`event: sources`: sent once, after the last token; empty when the answer is "not found in the docs"."""

    sources: list[SourceItem]


class DoneEvent(BaseModel):
    """`event: done`: the answer is complete and stored. Absent when the stream ended with an `error` event."""

    session_id: str


class ErrorEvent(BaseModel):
    """`event: error`: the model or the store failed after the stream started (a status can no longer change)."""

    code: ErrorCode
