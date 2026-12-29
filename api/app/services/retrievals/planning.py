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
        query_expander: QueryExpanding | None,
        passage_generator: PassageGenerating | None,
        embed: Callable[[str], Awaitable[list[float]]],
        first_stage_search: FirstStageSearch,
        rrf_k: int,
        *,
        section_extractor: SectionExtracting | None = None,
        sections_reader: SectionsReading | None = None,
        graph_rag: GraphRag | None = None,
    ) -> QueryPlanning:
        """GraphRAG with a graph, HyDE with a passage generator, self-query with a section extractor, else multi-query, which with no expander plans nothing."""
        # `Settings` refuses a pair from the environment; a service built by hand must not drop one of them silently.
        if (
            sum(
                part is not None
                for part in (
                    query_expander,
                    passage_generator,
                    section_extractor,
                    graph_rag,
                )
            )
            > 1
        ):
            raise ValueError(
                "only one of an expander, a passage generator, a section extractor and a graph can be given"
            )
        if graph_rag is not None:
            return GraphRagPlanning(graph_rag, first_stage_search, rrf_k)
        if section_extractor is not None:
            if sections_reader is None:
                raise ValueError("a section extractor needs a reader of the sections")
            return SelfQueryPlanning(
                section_extractor, sections_reader, first_stage_search, rrf_k
            )
        if passage_generator is None:
            return MultiQueryPlanning(query_expander, embed, first_stage_search, rrf_k)
        return HydePlanning(passage_generator, embed, first_stage_search, rrf_k)
