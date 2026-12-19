"""Which query planning a service runs. Task: RAG-6.5 (ADR-142).

As `SearchFactory` does for the first stage: the choice between techniques lives here, so `RetrievalService` has no branch per technique
(ADR-138). HyDE and multi-query both plan extra queries, and only one of them runs.
"""

from collections.abc import Awaitable, Callable

from app.services.retrievals.hyde.passage import PassageGenerating
from app.services.retrievals.hyde.planning import HydePlanning
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.strategies import FirstStageSearch, QueryPlanning


class PlanningFactory:
    @staticmethod
    def create(
        expander: QueryExpanding | None,
        hyde: PassageGenerating | None,
        embed: Callable[[str], Awaitable[list[float]]],
        ranking: FirstStageSearch,
        rrf_k: int,
    ) -> QueryPlanning:
        """HyDE with a passage generator, else multi-query, which with no expander plans nothing (the baseline)."""
        if hyde is None:
            return MultiQueryPlanning(expander, embed, ranking, rrf_k)
        if expander is not None:
            # `Settings` refuses the pair from the environment; a service built by hand must not drop one of them silently.
            raise ValueError("an expander and a passage generator cannot both be given")
        return HydePlanning(hyde, embed, ranking, rrf_k)
