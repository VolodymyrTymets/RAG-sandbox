"""The three places where a retrieval technique plugs in. Task: RAG-6.4.0 (ADR-138).

They are not one interface on purpose: the first stage turns a query into ranked rows, planning decides which queries are searched and merges
their rankings, and reranking reorders a finished list. Only the first is a choice between two algorithms (`vector` or `hybrid`); the other two
are stages that can be off. `RetrievalService.__init__` builds all three; a stage that is off returns an empty state (no query, the pool unchanged) and calls nothing, so the service has no branch per technique.
"""

from collections.abc import Sequence
from typing import NamedTuple, Protocol

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.retrievals.chunks import ChunkRow, RetrievedChunk


class RankedId(NamedTuple):
    """A chunk the knowledge graph points to (GraphRAG, ADR-149), before Postgres has said whether it is live."""

    chunk_id: str
    # 0 for a chunk that mentions a matched entity itself, 1 for a neighbour at one relation.
    kind: int
    # The entity of the question this hit comes from. A chunk is ranked by how many distinct ones reach it through live chunks, which only
    # Postgres can say (see `via`), so the reader does not count them.
    entity: str
    # For a neighbour at one relation, the chunk the `RELATED` edge was written from; a path whose source chunk is not live is dropped, so a
    # stale relation never steers the search. `None` for a chunk that mentions a matched entity itself.
    via: str | None = None


class QueryVector(NamedTuple):
    """An extra query to search and its embedding: a wording of the question, a passage, or the question itself within a section."""

    text: str
    # `None` is the question's own embedding, which the merge already holds: the same text is not embedded twice.
    vector: list[float] | None
    # The top folder of the docs this query is searched in (self-query, ADR-143); `None` searches everything. It travels with the query
    # because a planner is shared between requests and keeps nothing of one.
    section: str | None = None
    # The graph's ranking (RAG-6.11): the chunks Neo4j reached from the question's entities. Empty for every other technique. Chunk ids are random,
    # so an id is never a tie-break (P2).
    ranked_ids: tuple[RankedId, ...] = ()


class FirstStageSearch(Protocol):
    """Ranks the live chunks for one query: `vector` (the baseline of run 0) or `hybrid` (ADR-134)."""

    async def rank(
        self,
        session: AsyncSession,
        question: str,
        vector: list[float],
        pool: int,
        section: str | None = None,
    ) -> list[Row[ChunkRow]]:
        """The best `pool` live chunks; with `section`, only those of documents under that top folder of the docs (ADR-143)."""
        ...


class QueryPlanning(Protocol):
    """Decides which queries besides the question are searched (multi-query, ADR-137; HyDE, ADR-142; self-query, ADR-143) and merges their rankings into the question's."""

    async def queries(self, question: str) -> list[QueryVector]: ...

    async def merge(
        self,
        session: AsyncSession,
        rows: list[Row[ChunkRow]],
        vector: list[float],
        queries: Sequence[QueryVector],
        pool: int,
    ) -> list[Row[ChunkRow]]: ...


class Reranking(Protocol):
    """Reorders the pool the earlier stages gave and keeps the best `k` (reranking, ADR-135)."""

    def pool(self, k: int) -> int: ...

    async def rerank(
        self, question: str, chunks: list[RetrievedChunk], k: int
    ) -> list[RetrievedChunk]: ...
