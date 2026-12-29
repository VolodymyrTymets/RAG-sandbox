"""The merge every query-planning technique shares: fuse the question's ranking with one ranking per extra query. Task: RAG-6.3 (ADR-137); moved here by RAG-6.5 (ADR-142).

Multi-query (rewordings), HyDE (a hypothetical passage) and self-query (the question within one docs section) differ only in which extra queries
they search. Each kept chunk carries its
distance to the question, so the chat's limit reads what it always read.
"""

from collections.abc import Sequence

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.strategies import FirstStageSearch, QueryVector


class FusedPlanning:
    def __init__(self, first_stage_search: FirstStageSearch, rrf_k: int) -> None:
        self._first_stage_search = first_stage_search
        self._rrf_k = rrf_k

    async def merge(
        self,
        session: AsyncSession,
        rows: list[Row[ChunkRow]],
        vector: list[float],
        queries: Sequence[QueryVector],
        pool: int,
    ) -> list[Row[ChunkRow]]:
        """Fuses the ranking of the question (`rows`) with one ranking per query; every kept chunk carries its distance to the question.

        With no query (planning off) the rows come back as they are.
        """
        if not queries:
            return rows
        rankings = [[row.id for row in rows]]
        for query in queries:
            query_vector = vector if query.vector is None else query.vector
            ranked = await self._first_stage_search.rank(
                session, query.text, query_vector, pool, query.section
            )
            rankings.append([row.id for row in ranked])
        chosen = HybridSearch.fuse(rankings, pool, self._rrf_k)
        by_id = {row.id: row for row in rows}
        # A chunk only an extra query found has no distance to the question yet: it is read with the same expression as the first leg.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in by_id]
        if missing:
            for row in (
                await session.execute(HybridSearch.by_id_statement(vector, missing))
            ).all():
                by_id[row.id] = row
        return [by_id[chunk_id] for chunk_id in chosen if chunk_id in by_id]
