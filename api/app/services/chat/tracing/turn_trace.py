"""The trace of one chat request and how it went, until it ends. Tasks: RAG-5.5 (ADR-132), RAG-6.10 (ADR-148)."""

from app.core.tracing import ChatTrace, ChatTracer, Outcome


class TurnTrace:
    """The trace of this request and what is known about how it went, until it ends."""

    def __init__(self, tracer: ChatTracer) -> None:
        self._tracer = tracer
        self._trace: ChatTrace | None = None
        self.answer: list[str] = []
        # What it stays when nobody says otherwise: the client left and the stream was cancelled.
        self.outcome: Outcome = "cancelled"

    def start(
        self, question: str, account_id: str, session_id: str | None
    ) -> ChatTrace:
        self._trace = self._tracer.start_chat(
            question, account_id=account_id, session_id=session_id
        )
        return self._trace

    def end(self) -> None:
        if self._trace is not None:
            self._trace.end("".join(self.answer), self.outcome)
