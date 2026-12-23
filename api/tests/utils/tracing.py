"""A tracer that records the chat traces instead of sending them to Langfuse (RAG-5.5).

It satisfies the `ChatTracer` protocol of `app.core.tracing`.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.core.tracing import Outcome, TracedChunk


@dataclass
class FakeTrace:
    question: str
    account_id: str
    session_id: str | None
    chunks: list[TracedChunk] | None = None
    attempts: int | None = None
    model: str | None = None
    prompt: list[dict[str, str]] | None = None
    first_tokens: int = 0
    answer: str | None = None
    outcome: Outcome | None = None
    # Set on `end`, so a test of a client that left waits on it with a limit.
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    # The order in which the steps after the model's tokens were reported.
    steps: list[str] = field(default_factory=list)
    generated: str | None = None

    def retrieved(self, chunks: Sequence[TracedChunk], attempts: int) -> None:
        self.chunks = list(chunks)
        self.attempts = attempts

    def generation_started(
        self, model: str, prompt: Sequence[Mapping[str, str]]
    ) -> None:
        self.model = model
        self.prompt = [dict(message) for message in prompt]

    def first_token(self) -> None:
        self.first_tokens += 1

    def generation_ended(self, answer: str) -> None:
        self.generated = answer
        self.steps.append("generation_ended")

    def stored(self, session_id: str) -> None:
        self.steps.append("stored")
        self.session_id = session_id

    def end(self, answer: str, outcome: Outcome) -> None:
        if self.outcome is None:
            self.answer = answer
            self.outcome = outcome
            self.ended.set()


class FakeTracer:
    """In memory only: nothing here opens a connection."""

    def __init__(self) -> None:
        self.traces: list[FakeTrace] = []
        self.closed = False

    def start_chat(
        self, question: str, *, account_id: str, session_id: str | None
    ) -> FakeTrace:
        trace = FakeTrace(question, account_id, session_id)
        self.traces.append(trace)
        return trace

    async def close(self) -> None:
        self.closed = True
