"""A query expander with chosen wordings, for the retrieval service. Task: RAG-6.3."""


class FakeQueryExpander:
    """Gives the wordings it was built with, or raises `error`; keeps every question it was asked."""

    def __init__(
        self, wordings: list[str] | None = None, *, error: Exception | None = None
    ) -> None:
        self._wordings = wordings or []
        self._error = error
        self.calls: list[str] = []

    @property
    def variants(self) -> int:
        return len(self._wordings)

    async def expand(self, question: str) -> list[str]:
        self.calls.append(question)
        if self._error is not None:
            raise self._error
        return list(self._wordings)
