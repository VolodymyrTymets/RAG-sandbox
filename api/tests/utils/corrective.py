"""Fakes for the corrective loop: a retriever that answers by query, a grader and a reformulator with chosen replies. Task: RAG-6.10."""

from collections.abc import Callable, Sequence

from app.services.retrievals.chunks import RetrievedChunk


class FakeStructuredModel:
    """A stand-in for `ChatOllama.with_structured_output(...)`: it records the prompt and gives a fixed reply or raises."""

    def __init__(self, reply: object = None, error: Exception | None = None) -> None:
        self._reply = reply
        self._error = error
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        return self._reply


class ScriptedRetriever:
    """Gives `by_query[question]` (none for another question) and keeps every query it got."""

    def __init__(self, by_query: dict[str, list[RetrievedChunk]]) -> None:
        self._by_query = by_query
        self.queries: list[str] = []

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        self.queries.append(question)
        return self._by_query.get(question, [])


class FakeGrader:
    """Gives the next of `verdicts` (the last one again when they run out) or raises `error`; keeps every call."""

    def __init__(
        self,
        verdicts: list[bool],
        *,
        max_retries: int = 2,
        error: Exception | None = None,
        on_call: Callable[[], None] | None = None,
    ) -> None:
        self._verdicts = verdicts
        self._max_retries = max_retries
        self._error = error
        # Runs at the start of each grading, for a test that acts while the grader works (a client that leaves).
        self.on_call = on_call
        self.calls: list[tuple[str, list[str]]] = []

    @property
    def max_retries(self) -> int:
        return self._max_retries

    async def grade(self, question: str, chunks: Sequence[RetrievedChunk]) -> bool:
        self.calls.append((question, [chunk.chunk_id for chunk in chunks]))
        if self.on_call is not None:
            self.on_call()
        if self._error is not None:
            raise self._error
        index = min(len(self.calls), len(self._verdicts)) - 1
        return self._verdicts[index]


class FakeReformulator:
    """Gives the next of `replies` (the last one again when they run out) or raises `error`; keeps every call."""

    def __init__(self, replies: list[str], *, error: Exception | None = None) -> None:
        self._replies = replies
        self._error = error
        self.calls: list[tuple[str, list[str]]] = []

    async def reformulate(self, question: str, tried: Sequence[str]) -> str:
        self.calls.append((question, list(tried)))
        if self._error is not None:
            raise self._error
        return self._replies[min(len(self.calls), len(self._replies)) - 1]
