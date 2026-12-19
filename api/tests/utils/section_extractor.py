"""A section chosen in advance, for the retrieval service. Task: RAG-6.6."""

from collections.abc import Mapping, Sequence


class FakeSectionExtractor:
    """Picks the section it was built with, or raises `error`; keeps every question and section list it was asked with."""

    def __init__(
        self, section: str | None = None, *, error: Exception | None = None
    ) -> None:
        self._section = section
        self._error = error
        self.calls: list[tuple[str, dict[str, list[str]]]] = []

    async def extract(
        self, question: str, sections: Mapping[str, Sequence[str]]
    ) -> str | None:
        self.calls.append(
            (question, {name: list(pages) for name, pages in sections.items()})
        )
        if self._error is not None:
            raise self._error
        return self._section
