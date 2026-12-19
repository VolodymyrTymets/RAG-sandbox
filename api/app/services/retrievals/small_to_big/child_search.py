"""The vector leg of the first stage over child chunks: the parents whose best child is nearest to the query. Task: RAG-6.8 (ADR-145).

It replaces `VectorSearch` when `RETRIEVAL_SMALL_TO_BIG` is on, on its own in `vector` mode and inside the fusion in `hybrid` mode. It returns
rows of `chunks`, so the later stages see no difference. A parent's `distance` is its own, not its child's: the chat's "not found" limit
(ADR-123) was set for chunks of that size. The search is exact, as the one over `chunks` is (ADR-143).
"""

import logging

from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailableError
from app.models import Chunk, ChunkChild, Document
from app.services.embedding.child_chunks import ChildChunkBuilder
from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.hybrid_search.vector import VectorSearch

logger = logging.getLogger(__name__)


class ChildVectorSearch:
    @staticmethod
    def statement(
        vector: list[float], k: int, section: str | None = None
    ) -> Select[ChunkRow]:
        """The `k` live parents whose nearest live child is nearest to `vector`, each once, in that order."""
        nearest_child = func.min(ChunkChild.embedding.cosine_distance(vector))
        best = (
            select(ChunkChild.parent_id, nearest_child.label("child_distance"))
            .join(Chunk, ChunkChild.parent_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            # Filtered before the cut to `k`, so a dead or other-section parent takes no place in it.
            .where(
                ChunkChild.deleted.is_(False),
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                *VectorSearch.section_filter(section),
            )
            .group_by(ChunkChild.parent_id)
            # The id breaks a tie, so equal distances come back in the same order every time.
            .order_by(nearest_child, ChunkChild.parent_id)
            .limit(k)
            .subquery()
        )
        return (
            select(
                Chunk.id,
                Chunk.content,
                Chunk.chunk_metadata,
                Document.source_path,
                Chunk.embedding.cosine_distance(vector).label("distance"),
            )
            .join(best, best.c.parent_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .order_by(best.c.child_distance, Chunk.id)
        )

    async def rank(
        self,
        session: AsyncSession,
        question: str,
        vector: list[float],
        pool: int,
        section: str | None = None,
    ) -> list[Row[ChunkRow]]:
        """A live chunk without a child could never be found, so the search is refused (503) until the children are built."""
        uncovered = (
            select(Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                ChildChunkBuilder.has_no_live_child(),
            )
            .limit(1)
        )
        if (await session.execute(uncovered)).first() is not None:
            logger.warning(
                "chunks without child chunks: run `python -m app.cli --build-child-chunks`"
            )
            raise ServiceUnavailableError
        nearest = self.statement(vector, pool, section)
        return list((await session.execute(nearest)).all())
