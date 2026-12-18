"""Query planning: which queries are searched besides the question. Task: RAG-6.3 (ADR-137); moved here by RAG-6.4.0 (ADR-138).

Multi-query is a step on top of the first stage: the question and a few rewordings of it, written by the chat model, are each ranked the same way
and the rankings are fused. Each kept chunk carries its distance to the question, so the chat's limit reads what it always read. A model that cannot
write the rewordings is a 503: no fallback to the single-question search, which would make a measured run measure something else (ADR-135, ADR-137).
"""

from collections.abc import Awaitable, Callable, Sequence

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailableError
from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.multi_query.query_expander import (
    QueryExpanding,
    QueryExpansionUnavailable,
)
from app.services.retrievals.strategies import FirstStageSearch, QueryVector


class MultiQueryPlanning:
    def __init__(
        self,
        expander: QueryExpanding | None,
        embed: Callable[[str], Awaitable[list[float]]],
        ranking: FirstStageSearch,
        rrf_k: int,
    ) -> None:
        self._expander = expander
        # The service's own embedding of a query, so a wording is embedded, checked and mapped to a 503 like the question.
        self._embed = embed
        self._ranking = ranking
        self._rrf_k = rrf_k

    async def queries(self, question: str) -> list[QueryVector]:
        """The rewordings of `question` with their embeddings; none when multi-query is off. Runs before any database session opens."""
        if self._expander is None:
            return []
        try:
            wordings = await self._expander.expand(question)
        except QueryExpansionUnavailable as error:
            raise ServiceUnavailableError from error
        return [(wording, await self._embed(wording)) for wording in wordings]

    async def merge(
        self,
        session: AsyncSession,
        rows: list[Row[ChunkRow]],
        vector: list[float],
        queries: Sequence[QueryVector],
        pool: int,
    ) -> list[Row[ChunkRow]]:
        """Fuses the ranking of the question (`rows`) with one ranking per query; every kept chunk carries its distance to the question.

        With no query (multi-query off) the rows come back as they are.
        """
        if not queries:
            return rows
        rankings = [[row.id for row in rows]]
        for wording, query_vector in queries:
            ranked = await self._ranking.rank(session, wording, query_vector, pool)
            rankings.append([row.id for row in ranked])
        chosen = HybridSearch.fuse(rankings, pool, self._rrf_k)
        by_id = {row.id: row for row in rows}
        # A chunk only a variant found has no distance to the question yet: it is read with the same expression as the first leg.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in by_id]
        if missing:
            for row in (
                await session.execute(HybridSearch.by_id_statement(vector, missing))
            ).all():
                by_id[row.id] = row
        return [by_id[chunk_id] for chunk_id in chosen if chunk_id in by_id]
