"""Query planning for self-query: the question, searched within the docs section it points to, is the one extra query. Task: RAG-6.6 (ADR-143).

The section's ranking is fused with the unfiltered one (`FusedPlanning`), so the filter is soft: it lifts that section's chunks and removes
nothing from the search. It can still push an unfiltered chunk below `k`. A section that cannot be picked is a 503, with no fallback (P2, ADR-135).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence

from app.core.errors import ServiceUnavailableError
from app.services.retrievals.fused_planning import FusedPlanning
from app.services.retrievals.self_query.extractor import (
    ROOT,
    SectionExtracting,
    SectionExtractionUnavailable,
)
from app.services.retrievals.strategies import FirstStageSearch, QueryVector


class SelfQueryPlanning(FusedPlanning):
    def __init__(
        self,
        extractor: SectionExtracting,
        sections: Callable[[], Awaitable[Mapping[str, Sequence[str]]]],
        embed: Callable[[str], Awaitable[list[float]]],
        ranking: FirstStageSearch,
        rrf_k: int,
    ) -> None:
        super().__init__(ranking, rrf_k)
        self._extractor = extractor
        # The service's read of the stored documents, so the sections cannot drift from what is searched.
        self._sections = sections
        self._embed = embed

    @staticmethod
    def group_pages(paths: Sequence[str]) -> dict[str, list[str]]:
        """The pages of each section, from `documents.source_path`: the top folder names the section; a top-level file has none."""
        sections: dict[str, list[str]] = {}
        for path in paths:
            folder, slash, rest = path.partition("/")
            name, page = (folder, rest) if slash else (ROOT, path)
            sections.setdefault(name, []).append(page.removesuffix(".md"))
        return sections

    async def queries(self, question: str) -> list[QueryVector]:
        """`question` with the section it points to, or nothing. Runs before the search's database session opens."""
        sections = await self._sections()
        try:
            section = await self._extractor.extract(question, sections)
        except SectionExtractionUnavailable as error:
            raise ServiceUnavailableError from error
        if section is None:
            return []
        return [QueryVector(question, await self._embed(question), section)]
