"""A reranker with chosen scores, for the retrieval service. Task: RAG-6.2."""

from collections.abc import Mapping, Sequence


class FakeReranker:
    """Scores a text by `scores` (0 for a text not in it) or raises `error`; keeps every call it got."""

    def __init__(
        self,
        scores: Mapping[str, float] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self._scores = scores or {}
        self._error = error
        self.calls: list[tuple[str, list[str]]] = []

    async def score(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls.append((query, list(texts)))
        if self._error is not None:
            raise self._error
        return [self._scores.get(text, 0.0) for text in texts]
