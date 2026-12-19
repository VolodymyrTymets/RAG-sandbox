"""A hypothetical passage with a chosen text, for the retrieval service. Task: RAG-6.5."""


class FakePassageGenerator:
    """Gives the passage it was built with, or raises `error`; keeps every question it was asked."""

    def __init__(self, passage: str = "", *, error: Exception | None = None) -> None:
        self._passage = passage
        self._error = error
        self.calls: list[str] = []

    async def generate(self, question: str) -> str:
        self.calls.append(question)
        if self._error is not None:
            raise self._error
        return self._passage
