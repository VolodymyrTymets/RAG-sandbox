"""Which query planning a service runs. Task: RAG-6.5 (ADR-142).

As `SearchFactory` does for the first stage: the choice between techniques lives here, so `RetrievalService` has no branch per technique
(ADR-138). HyDE, self-query and multi-query all plan extra queries, and only one of them runs.
"""

from collections.abc import Awaitable, Callable

from app.services.retrievals.graph_rag.planning import GraphRag, GraphRagPlanning
from app.services.retrievals.hyde.passage import PassageGenerating
from app.services.retrievals.hyde.planning import HydePlanning
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.self_query.extractor import SectionExtracting
from app.services.retrievals.self_query.planning import SelfQueryPlanning
from app.services.retrievals.self_query.sections_extractor import SectionsReading
from app.services.retrievals.strategies import FirstStageSearch, QueryPlanning


class PlanningFactory:
    @staticmethod
    def create(
        expander: QueryExpanding | None,
        hyde: PassageGenerating | None,
        embed: Callable[[str], Awaitable[list[float]]],
        ranking: FirstStageSearch,
        rrf_k: int,
        *,
        extractor: SectionExtracting | None = None,
        sections: SectionsReading | None = None,
        graph_rag: GraphRag | None = None,
    ) -> QueryPlanning:
        """GraphRAG with a graph, HyDE with a passage generator, self-query with a section extractor, else multi-query, which with no expander plans nothing."""
        # `Settings` refuses a pair from the environment; a service built by hand must not drop one of them silently.
        if sum(part is not None for part in (expander, hyde, extractor, graph_rag)) > 1:
            raise ValueError(
                "only one of an expander, a passage generator, a section extractor and a graph can be given"
            )
        if graph_rag is not None:
            return GraphRagPlanning(graph_rag, ranking, rrf_k)
        if extractor is not None:
            if sections is None:
                raise ValueError("a section extractor needs a reader of the sections")
            return SelfQueryPlanning(extractor, sections, ranking, rrf_k)
        if hyde is None:
            return MultiQueryPlanning(expander, embed, ranking, rrf_k)
        return HydePlanning(hyde, embed, ranking, rrf_k)
