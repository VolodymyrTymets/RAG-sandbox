"""The request and the events of `POST /chat/stream`. Task: RAG-4.2 (ADR-117)."""

from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.core.errors import ErrorCode

MAX_QUESTION_LENGTH = 2000

# Trimmed first, so a question of spaces is empty and refused.
Question = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH
    ),
]


class ChatStreamRequest(BaseModel):
    question: Question


class TokenEvent(BaseModel):
    """`event: token`: one piece of the answer; the pieces joined are the answer."""

    text: str


class DoneEvent(BaseModel):
    """`event: done`: the answer is complete. Absent when the stream ended with an `error` event."""


class ErrorEvent(BaseModel):
    """`event: error`: the model failed after the stream started (an HTTP status can no longer change)."""

    code: ErrorCode
