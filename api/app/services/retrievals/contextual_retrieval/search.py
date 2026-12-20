"""The two rankings of the first stage over `chunk_contexts`. Task: RAG-6.9 (ADR-146).

With `RETRIEVAL_CONTEXTUAL` on, `ContextualVectorSearch` replaces `VectorSearch` and `ContextualKeywordSearch.statement` replaces the keyword
statement of the hybrid search. Both return chunks of `chunks`: only the order comes from the contextual text, so the later stages, the prompt
and the chat's "not found" limit (ADR-123) read the chunk's own text and distance. The search is exact, as the one over `chunks` is (ADR-143).
"""

import logging

from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailableError
from app.models import Chunk, ChunkContext, Document
from app.services.embedding.contextual_chunks import ContextualChunkBuilder
from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hybrid_search.vector import VectorSearch

logger = logging.getLogger(__name__)


class ContextualVectorSearch:
    @staticmethod
    def statement(
        vector: list[float], k: int, section: str | None = None
    ) -> Select[ChunkRow]:
        """The `k` live chunks whose contextual embedding is nearest to `vector`, each with its own distance."""
        return (
            select(
                Chunk.id,
                Chunk.content,
                Chunk.chunk_metadata,
                Document.source_path,
                Chunk.embedding.cosine_distance(vector).label("distance"),
            )
            .join(ChunkContext, ChunkContext.chunk_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                ChunkContext.deleted.is_(False),
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                *VectorSearch.section_filter(section),
            )
            # The id breaks a tie, so equal distances come back in the same order every time.
            .order_by(ChunkContext.embedding.cosine_distance(vector), Chunk.id)
            .limit(k)
        )

    async def rank(
        self,
        session: AsyncSession,
        question: str,
        vector: list[float],
        pool: int,
        section: str | None = None,
    ) -> list[Row[ChunkRow]]:
        """A live chunk without a context could never be found, so the search is refused (503) until they are built."""
        uncovered = (
            select(Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                ContextualChunkBuilder.has_no_live_context(),
            )
            .limit(1)
        )
        if (await session.execute(uncovered)).first() is not None:
            logger.warning(
                "chunks without a context: run `python -m app.cli --build-contextual-chunks`"
            )
            raise ServiceUnavailableError
        nearest = self.statement(vector, pool, section)
        return list((await session.execute(nearest)).all())


class ContextualKeywordSearch:
    @staticmethod
    def statement(question: str, pool: int, section: str | None = None) -> Select[str]:
        """`HybridSearch.keyword_statement` over the contextual text: the same query and ranking function (ADR-134)."""
        either = HybridSearch.any_word_query(question)
        return (
            select(Chunk.id)
            .join(ChunkContext, ChunkContext.chunk_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                ChunkContext.deleted.is_(False),
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                ChunkContext.content_tsv.bool_op("@@")(either),
                *VectorSearch.section_filter(section),
            )
            .order_by(
                func.ts_rank_cd(ChunkContext.content_tsv, either).desc(), Chunk.id
            )
            .limit(pool)
        )
