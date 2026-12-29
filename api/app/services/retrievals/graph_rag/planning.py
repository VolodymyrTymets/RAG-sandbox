"""Query planning for GraphRAG: the chunks the question's entities lead to are one extra ranking, fused with the question's. Task: RAG-6.11 (ADR-149).

All model and Neo4j work is in `queries()`, which runs before the search's Postgres session opens (as self-query and the reranker): `merge()` runs
inside that session and uses Postgres only. It keeps the graph's chunks that are live (the chunk, its document, and for a neighbour the chunk its
relation was written from), orders them by tier, cosine distance to the question, `source_path` and `chunk_index`, cuts to `pool`, and fuses that
ranking with the question's by reciprocal rank fusion. Chunk ids are random `uuid4`s: no tie is ever broken by one, so a fresh database gives the
same order (P2). `HybridSearch.fuse`, which breaks ties by id, is not used. A question with no entity, or none in the graph, plans no query and
the rows come back as they are (AC8). A model or a graph that does not answer is a 503, with no fallback (P2, ADR-135).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

from neo4j import AsyncDriver
from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.graph_db import GraphUnavailableError
from app.models import Chunk, Document
from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.fused_planning import FusedPlanning
from app.services.retrievals.graph_rag.question_entities import (
    QuestionEntitiesUnavailable,
    QuestionEntityExtracting,
    QuestionEntityExtractor,
)
from app.services.retrievals.graph_rag.reader import GraphReader, GraphReading
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.strategies import (
    FirstStageSearch,
    QueryVector,
    RankedId,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GraphRag:
    """What the graph leg needs: the extractor of the question's entities and the reader of the graph. Built once, with the driver's owner closing it."""

    extractor: QuestionEntityExtracting
    reader: GraphReading

    @classmethod
    def from_settings(
        cls, settings: Settings, driver: AsyncDriver | None
    ) -> Self | None:
        """`None` while `RETRIEVAL_GRAPH` is off (the baseline); on, the settings guarantee `NEO4J_URI` and `NEO4J_PASSWORD`, so a driver exists."""
        extractor = QuestionEntityExtractor.from_settings(settings)
        if extractor is None:
            return None
        if driver is None:
            raise RuntimeError("RETRIEVAL_GRAPH is on but there is no Neo4j driver")
        return cls(extractor, GraphReader(driver))


class GraphRagPlanning(FusedPlanning):
    def __init__(
        self,
        graph: GraphRag,
        first_stage_search: FirstStageSearch,
        rrf_k: int,
    ) -> None:
        super().__init__(first_stage_search, rrf_k)
        self._graph = graph

    async def queries(self, question: str) -> list[QueryVector]:
        """The question with the chunks its entities lead to, or nothing. Runs before the search's database session opens."""
        try:
            entities = await self._graph.extractor.extract(question)
            if not entities:
                return []
            reached = await self._graph.reader.read(entities)
        except QuestionEntitiesUnavailable as error:
            raise ServiceUnavailableError from error
        except GraphUnavailableError as error:
            raise ServiceUnavailableError from error
        if not reached:
            return []
        return [QueryVector(question, None, None, tuple(reached))]

    @staticmethod
    def fuse(
        question_ids: Sequence[str],
        graph_ids: Sequence[str],
        k: int,
        rrf_k: int,
    ) -> list[str]:
        """Reciprocal rank fusion of the question's ranking and the graph's, with a total order for equal scores.

        Equal scores are broken by the place in the question's ranking (a chunk it does not hold comes last), then by the place in the graph's,
        so disjoint rankings, where ties are routine, never fall back on a random id.
        """
        question_rank = {chunk_id: rank for rank, chunk_id in enumerate(question_ids)}
        graph_rank = {chunk_id: rank for rank, chunk_id in enumerate(graph_ids)}
        scores: dict[str, float] = {}
        for ranking in (question_ids, graph_ids):
            for rank, chunk_id in enumerate(ranking, start=1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
        absent = len(question_ids) + len(graph_ids)
        ordered = sorted(
            scores,
            key=lambda chunk_id: (
                -scores[chunk_id],
                question_rank.get(chunk_id, absent),
                graph_rank.get(chunk_id, absent),
            ),
        )
        return ordered[:k]

    @staticmethod
    def order(
        hits: Sequence[RankedId], placed: dict[str, tuple[float, str, int]]
    ) -> list[str]:
        """The live chunks of `hits`, best first. `placed` holds (distance, source_path, chunk_index) of each live chunk.

        A hit counts only when its chunk is live and, for a neighbour, so is the chunk its relation was written from. A chunk is ranked by how
        many distinct entities of the question reach it that way (more first), then direct before neighbour, then distance, file and chunk index.
        """
        reached: dict[str, set[str]] = {}
        kind: dict[str, int] = {}
        for hit in hits:
            if hit.chunk_id not in placed:
                continue
            if hit.via is not None and hit.via not in placed:
                continue
            reached.setdefault(hit.chunk_id, set()).add(hit.entity)
            kind[hit.chunk_id] = min(kind.get(hit.chunk_id, hit.kind), hit.kind)
        return sorted(
            reached,
            key=lambda chunk_id: (
                -len(reached[chunk_id]),
                kind[chunk_id],
                *placed[chunk_id],
            ),
        )

    async def merge(
        self,
        session: AsyncSession,
        rows: list[Row[ChunkRow]],
        vector: list[float],
        queries: Sequence[QueryVector],
        pool: int,
    ) -> list[Row[ChunkRow]]:
        """Fuses the question's ranking (`rows`) with the graph's; every kept chunk carries its distance to the question."""
        if not queries:
            return rows
        hits = queries[0].ranked_ids
        wanted = {hit.chunk_id for hit in hits} | {
            hit.via for hit in hits if hit.via is not None
        }
        distance = Chunk.embedding.cosine_distance(vector)
        statement = (
            select(
                Chunk.id,
                distance.label("distance"),
                Document.source_path,
                Chunk.chunk_index,
            )
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.id.in_(wanted),
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
            )
        )
        placed = {
            row.id: (row.distance, row.source_path, row.chunk_index)
            for row in (await session.execute(statement)).all()
        }
        graph_ids = self.order(hits, placed)[:pool]
        chosen = self.fuse([row.id for row in rows], graph_ids, pool, self._rrf_k)
        by_id = {row.id: row for row in rows}
        # A chunk only the graph reached has no row yet: it is read with the same expression as the first leg, and a chunk
        # soft-deleted since the live read is skipped, never returned.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in by_id]
        if missing:
            for row in (
                await session.execute(HybridSearch.by_id_statement(vector, missing))
            ).all():
                by_id[row.id] = row
        return [by_id[chunk_id] for chunk_id in chosen if chunk_id in by_id]
