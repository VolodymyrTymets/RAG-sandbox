"""Query planning: which queries are searched besides the question. Task: RAG-6.3 (ADR-137); moved here by RAG-6.4.0 (ADR-138).

Multi-query is a step on top of the first stage: the question and a few rewordings of it, written by the chat model, are each ranked the same way
and the rankings are fused. Each kept chunk carries its distance to the question, so the chat's limit reads what it always read. A model that cannot
write the rewordings is a 503: no fallback to the single-question search, which would make a measured run measure something else (ADR-135, ADR-137).
"""

from collections.abc import Awaitable, Callable

from app.core.errors import ServiceUnavailableError
from app.services.retrievals.fused_planning import FusedPlanning
from app.services.retrievals.multi_query.query_expander import (
    QueryExpanding,
    QueryExpansionUnavailable,
)
from app.services.retrievals.strategies import FirstStageSearch, QueryVector


class MultiQueryPlanning(FusedPlanning):
    def __init__(
        self,
        query_expander: QueryExpanding | None,
        embed: Callable[[str], Awaitable[list[float]]],
        first_stage_search: FirstStageSearch,
        rrf_k: int,
    ) -> None:
        self._query_expander = query_expander
        # The service's own embedding of a query, so a wording is embedded, checked and mapped to a 503 like the question.
        self._embed = embed
        super().__init__(first_stage_search, rrf_k)

    async def queries(self, question: str) -> list[QueryVector]:
        """The rewordings of `question` with their embeddings; none when multi-query is off. Runs before any database session opens."""
        if self._query_expander is None:
            return []
        try:
            wordings = await self._query_expander.expand(question)
        except QueryExpansionUnavailable as error:
            raise ServiceUnavailableError from error
        return [
            QueryVector(wording, await self._embed(wording)) for wording in wordings
        ]
