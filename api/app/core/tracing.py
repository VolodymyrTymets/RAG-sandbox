"""The tracing seam: a `ChatTracer` protocol, a `NoopTracer` and its Langfuse implementation. Task: RAG-5.5.

One chat request is one trace: a root `chat` with a `recall` step when memories were found (RAG-6.13), a `retrieval` step and, when the model is asked, a `generation`
step. One finished turn handled by the memory service is a `memory-extract` trace with a `write` step. It lives in `core`, so it takes plain values and not the types of the chat feature. Callers depend on the
protocol only: tests inject `FakeTracer` (tests/utils/tracing.py).
"""

import asyncio
import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from langfuse import Langfuse, LangfuseGeneration, LangfuseSpan
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter

from app.config import Settings

logger = logging.getLogger(__name__)

# How long a shutdown waits for traces not yet sent. With Langfuse down the SDK would otherwise hold the process for
# as long as it keeps trying.
SHUTDOWN_WAIT_SECONDS = 5.0

Outcome = Literal["ok", "error", "cancelled"]


@dataclass(frozen=True)
class TracedChunk:
    """A retrieved chunk as a trace shows it."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    distance: float
    text: str


@dataclass(frozen=True)
class TracedMemory:
    """A memory as a trace shows it. Its text is what the user said, so it is a third copy of it (ADR-151); tracing is local (P1)."""

    key: str
    text: str


@dataclass(frozen=True)
class TracedOperation:
    """One operation the memory extractor proposed for one turn, as a trace shows it; the writer may have refused it."""

    action: str
    key: str | None
    text: str | None


class MemoryTrace(Protocol):
    """The trace of one finished turn handled by the memory service (RAG-6.13)."""

    def written(
        self,
        found: Sequence[TracedMemory],
        operations: Sequence[TracedOperation],
        applied: int,
        dropped: int,
    ) -> None:
        """The extractor was shown the `found` memories and proposed `operations`; the writer applied `applied` and refused `dropped`."""
        ...

    def end(self, outcome: Outcome, note: str | None = None) -> None:
        """Close the trace. `note` says why a turn that wrote nothing ended early. Only the first call counts."""
        ...


class ChatTrace(Protocol):
    """The trace of one chat request. It starts with its retrieval step open."""

    def recalled(self, memories: Sequence[TracedMemory], seconds: float) -> None:
        """The user's memories found before the rewrite, and how long finding them took. Reported only when there are some (RAG-6.13)."""
        ...

    def retrieved(self, chunks: Sequence[TracedChunk], attempts: int) -> None:
        """The searches are over (`attempts` of them, 1 unless the corrective loop retried) and these chunks go to the answer."""
        ...

    def generation_started(
        self, model: str, prompt: Sequence[Mapping[str, str]]
    ) -> None: ...

    def first_token(self) -> None: ...

    def generation_ended(self, answer: str) -> None:
        """The model has finished, so what comes after it is not part of its time."""
        ...

    def stored(self, session_id: str) -> None:
        """The chat the turn was stored in, which a new chat only has now."""
        ...

    def end(self, answer: str, outcome: Outcome) -> None:
        """Close every step still open. Only the first call counts."""
        ...


class ChatTracer(Protocol):
    def start_chat(
        self, question: str, *, account_id: str, session_id: str | None
    ) -> ChatTrace: ...

    def start_memory_extract(
        self, question: str, *, account_id: str, session_id: str, seq: int
    ) -> MemoryTrace: ...

    async def close(self) -> None: ...


class _NoopMemoryTrace:
    def written(
        self,
        found: Sequence[TracedMemory],
        operations: Sequence[TracedOperation],
        applied: int,
        dropped: int,
    ) -> None:
        pass

    def end(self, outcome: Outcome, note: str | None = None) -> None:
        pass


class _NoopTrace:
    def recalled(self, memories: Sequence[TracedMemory], seconds: float) -> None:
        pass

    def retrieved(self, chunks: Sequence[TracedChunk], attempts: int) -> None:
        pass

    def generation_started(
        self, model: str, prompt: Sequence[Mapping[str, str]]
    ) -> None:
        pass

    def first_token(self) -> None:
        pass

    def generation_ended(self, answer: str) -> None:
        pass

    def stored(self, session_id: str) -> None:
        pass

    def end(self, answer: str, outcome: Outcome) -> None:
        pass


class NoopTracer:
    """Tracing off: nothing is recorded and nothing is sent."""

    def start_chat(
        self, question: str, *, account_id: str, session_id: str | None
    ) -> ChatTrace:
        return _NoopTrace()

    def start_memory_extract(
        self, question: str, *, account_id: str, session_id: str, seq: int
    ) -> MemoryTrace:
        return _NoopMemoryTrace()

    async def close(self) -> None:
        pass


class _LangfuseTrace:
    def __init__(self, root: LangfuseSpan) -> None:
        self._root = root
        self._retrieval: LangfuseSpan | None = root.start_observation(
            name="retrieval", as_type="span"
        )
        self._generation: LangfuseGeneration | None = None
        self._got_token = False
        self._ended = False

    def recalled(self, memories: Sequence[TracedMemory], seconds: float) -> None:
        # The SDK cannot back-date a span, and this one is written when the trace starts, after the rewrite (ADR-139): the time it took is metadata.
        recall = self._root.start_observation(
            name="recall",
            as_type="retriever",
            output=[asdict(memory) for memory in memories],
            metadata={"count": len(memories), "duration_ms": round(seconds * 1000)},
        )
        recall.end()

    def retrieved(self, chunks: Sequence[TracedChunk], attempts: int) -> None:
        if self._retrieval is None:
            return
        self._retrieval.update(
            output=[asdict(chunk) for chunk in chunks], metadata={"attempts": attempts}
        )
        self._retrieval.end()
        self._retrieval = None

    def generation_started(
        self, model: str, prompt: Sequence[Mapping[str, str]]
    ) -> None:
        self._generation = self._root.start_observation(
            name="generation",
            as_type="generation",
            model=model,
            input=[dict(message) for message in prompt],
        )

    def first_token(self) -> None:
        if self._generation is not None and not self._got_token:
            self._got_token = True
            self._generation.update(completion_start_time=datetime.now(UTC))

    def generation_ended(self, answer: str) -> None:
        if self._generation is None:
            return
        self._generation.update(output=answer)
        self._generation.end()
        self._generation = None

    def stored(self, session_id: str) -> None:
        self._root.update(metadata={"session_id": session_id})

    def end(self, answer: str, outcome: Outcome) -> None:
        if self._ended:
            return
        self._ended = True
        if self._generation is not None:
            self._generation.update(output=answer)
        self._root.update(output=answer)
        # Children before the root. A step still open here is the one that failed or was cut off.
        for step in (self._retrieval, self._generation, self._root):
            if step is None:
                continue
            if outcome == "error":
                step.update(level="ERROR", status_message=outcome)
            elif outcome == "cancelled":
                step.update(level="WARNING", status_message=outcome)
            step.end()


class _LangfuseMemoryTrace:
    def __init__(self, root: LangfuseSpan) -> None:
        self._root = root
        self._ended = False

    def written(
        self,
        found: Sequence[TracedMemory],
        operations: Sequence[TracedOperation],
        applied: int,
        dropped: int,
    ) -> None:
        step = self._root.start_observation(
            name="write",
            as_type="span",
            input=[asdict(memory) for memory in found],
            output=[asdict(operation) for operation in operations],
            metadata={"applied": applied, "dropped": dropped},
        )
        step.end()

    def end(self, outcome: Outcome, note: str | None = None) -> None:
        if self._ended:
            return
        self._ended = True
        if note is not None:
            self._root.update(metadata={"note": note})
        if outcome == "error":
            self._root.update(level="ERROR", status_message=outcome)
        elif outcome == "cancelled":
            self._root.update(level="WARNING", status_message=outcome)
        self._root.end()


class LangfuseTracer:
    """Sends chat traces to Langfuse. The SDK queues them and sends them from its own threads."""

    def __init__(
        self, client: Langfuse, *, shutdown_wait: float = SHUTDOWN_WAIT_SECONDS
    ) -> None:
        self._client = client
        self._shutdown_wait = shutdown_wait

    def start_chat(
        self, question: str, *, account_id: str, session_id: str | None
    ) -> ChatTrace:
        root = self._client.start_observation(
            name="chat",
            input=question,
            metadata={"account_id": account_id, "session_id": session_id},
        )
        return _LangfuseTrace(root)

    def start_memory_extract(
        self, question: str, *, account_id: str, session_id: str, seq: int
    ) -> MemoryTrace:
        root = self._client.start_observation(
            name="memory-extract",
            input=question,
            metadata={"account_id": account_id, "session_id": session_id, "seq": seq},
        )
        return _LangfuseMemoryTrace(root)

    async def close(self) -> None:
        # A daemon thread and not `asyncio.to_thread` for the shutdown itself: the event loop waits for its
        # executor when it closes, so a hanging send would hold the process anyway.
        sender = threading.Thread(
            target=self._client.shutdown, name="langfuse-shutdown", daemon=True
        )
        sender.start()
        await asyncio.to_thread(sender.join, self._shutdown_wait)
        if sender.is_alive():
            logger.warning("Langfuse did not answer in time; unsent traces are lost")


def create_tracer(
    settings: Settings, *, span_exporter: SpanExporter | None = None
) -> ChatTracer:
    """The tracer the settings ask for. The SDK is not built at all when they are unset.

    `span_exporter` replaces the sending of the spans, for tests.
    """
    url = settings.langfuse_base_url
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    # Settings allows all three or none; checking the other two here tells the type checker.
    if url is None or public_key is None or secret_key is None:
        return NoopTracer()
    client = Langfuse(
        # Given explicitly: the SDK's own default address is the cloud service (P1).
        base_url=url,
        public_key=public_key.get_secret_value(),
        secret_key=secret_key.get_secret_value(),
        # Its own provider. Without one the SDK takes the global one, and every library that uses OpenTelemetry
        # would send its spans to Langfuse.
        tracer_provider=TracerProvider(shutdown_on_exit=False),
        span_exporter=span_exporter,
    )
    return LangfuseTracer(client)
