"""Query planning for HyDE: a hypothetical passage is the one extra query. Task: RAG-6.5 (ADR-142).

The passage is embedded and ranked like the question, and the two rankings are fused (`FusedPlanning`), so the question stays a guard
against a bad passage. A passage that cannot be written is a 503: no fallback to the single-question search (P2, ADR-135).
"""

from collections.abc import Awaitable, Callable

from app.core.errors import ServiceUnavailableError
from app.services.retrievals.fused_planning import FusedPlanning
from app.services.retrievals.hyde.passage import PassageGenerating, PassageUnavailable
from app.services.retrievals.strategies import FirstStageSearch, QueryVector


class HydePlanning(FusedPlanning):
    def __init__(
        self,
        passage_generator: PassageGenerating,
        embed: Callable[[str], Awaitable[list[float]]],
        first_stage_search: FirstStageSearch,
        rrf_k: int,
    ) -> None:
        super().__init__(first_stage_search, rrf_k)
        self._passage_generator = passage_generator
        # The service's own embedding of a query, so the passage is embedded, checked and mapped to a 503 like the question.
        self._embed = embed

    async def queries(self, question: str) -> list[QueryVector]:
        """The passage that answers `question`, with its embedding. Runs before any database session opens."""
        try:
            passage = await self._passage_generator.generate(question)
        except PassageUnavailable as error:
            raise ServiceUnavailableError from error
        return [QueryVector(passage, await self._embed(passage))]
