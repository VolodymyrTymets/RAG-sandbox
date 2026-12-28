"""Reports the steps of the turn graph to the trace of RAG-5.5. Tasks: RAG-5.5 (ADR-132), RAG-6.10 (ADR-148)."""

from collections.abc import Sequence

from app.core.tracing import ChatTrace, TracedChunk, TracedMemory
from app.services.chat.chat import ChatService
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.chat.tracing.turn_trace import TurnTrace
from app.services.retrievals.chunks import RetrievedChunk


class TraceObserver:
    """Reports the steps of the turn graph to the trace of RAG-5.5, in the order the old route did: the trace starts with the search."""

    def __init__(self, traced: TurnTrace, service: ChatService, model: str) -> None:
        self._traced = traced
        self._service = service
        self._model = model
        self._question = ""
        self._account_id = ""
        self._session_id: str | None = None
        self._begun = False
        self._trace: ChatTrace | None = None
        # Found before the trace starts (it starts with the first search, after the rewrite, ADR-139): held until it does.
        self._recalled: tuple[tuple[TracedMemory, ...], float] | None = None

    def begin(self, question: str, account_id: str, session_id: str | None) -> None:
        """Says whose turn this is, once the request is read; nothing is traced before the first search."""
        self._question = question
        self._account_id = account_id
        self._session_id = session_id
        self._begun = True

    @property
    def traced(self) -> TurnTrace:
        return self._traced

    @property
    def trace(self) -> ChatTrace:
        # A turn abandoned before its first search never reported one; the trace is then started late, and ended with it.
        if not self._begun:
            raise RuntimeError("the turn was not begun")
        if self._trace is None:
            self._trace = self._traced.start(
                self._question, self._account_id, self._session_id
            )
            if self._recalled is not None:
                self._trace.recalled(*self._recalled)
        return self._trace

    def searching(self) -> None:
        _ = self.trace

    def recalled(self, memories: Sequence[Memory], seconds: float) -> None:
        self._recalled = (
            tuple(TracedMemory(memory.key, memory.text) for memory in memories),
            seconds,
        )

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
