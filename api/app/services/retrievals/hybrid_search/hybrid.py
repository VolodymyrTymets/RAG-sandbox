"""The hybrid search: the vector ranking and a Postgres full-text one merged by reciprocal rank fusion (RRF). Task: RAG-6.1 (ADR-134); moved here by RAG-6.5.0 (ADR-141).

The keyword leg is `ts_rank_cd` over a stored `tsvector`, which is not BM25 (no inverse document frequency, no length normalisation); ADR-134 says what that costs.
"""

from collections.abc import Callable, Sequence

from sqlalchemy import ColumnElement, Row, Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document
from app.services.retrievals.chunks import ChunkRow
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.strategies import FirstStageSearch

# The text-search configuration of `chunks.content_tsv` (revision 0004_chunks_fts). The question must be read with the
# same one, or its words would not match the stored ones.
TEXT_SEARCH_CONFIG = "english"


class HybridSearch:
    """The best chunks by reciprocal rank fusion of the vector ranking and the keyword one (ADR-134)."""

    def __init__(
        self,
        candidates: int,
        rrf_k: int,
        nearest: FirstStageSearch | None = None,
        keywords: Callable[[str, int, str | None], Select[str]] | None = None,
    ) -> None:
        # The vector leg: over the chunks themselves (the default), or over their child chunks (RAG-6.8, ADR-145).
        self._nearest: FirstStageSearch = (
            nearest if nearest is not None else VectorSearch()
        )
        # The keyword leg: over `chunks.content_tsv` (the default), or over the contextual text (RAG-6.9, ADR-146).
        self._keywords = keywords if keywords is not None else self.keyword_statement
        # `RETRIEVAL_CANDIDATES` and `RETRIEVAL_RRF_K`.
        self._candidates = candidates
        self._rrf_k = rrf_k

    @staticmethod
    def fuse(rankings: Sequence[Sequence[str]], k: int, rrf_k: int) -> list[str]:
        """Reciprocal rank fusion: each list gives a chunk `1 / (rrf_k + rank)`, ranks counted from 1; the scores add up.

        A chunk both lists rank high beats one that only a single list ranks first. The id breaks a tie, so equal scores
        come back in the same order every time.
        """
        scores: dict[str, float] = {}
        for ranking in rankings:
            for rank, chunk_id in enumerate(ranking, start=1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
        ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
        return ordered[:k]

    @staticmethod
    def any_word_query(question: str) -> ColumnElement[str]:
        # `plainto_tsquery` joins the words with AND, which a whole sentence almost never satisfies (0 chunks for each of
        # the 8 questions run 0 missed, docs/features/RAG-6.1/verification.md). The OR form matches a chunk that holds any
        # word and `ts_rank_cd` puts the chunks with more of them, closer together, first.
        both = func.plainto_tsquery(TEXT_SEARCH_CONFIG, question)
        return cast(func.replace(cast(both, Text), "&", "|"), TSQUERY)

    @staticmethod
    def keyword_statement(
        question: str, pool: int, section: str | None = None
    ) -> Select[str]:
        either = HybridSearch.any_word_query(question)
        return (
            select(Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                Chunk.content_tsv.bool_op("@@")(either),
                *VectorSearch.section_filter(section),
            )
            .order_by(func.ts_rank_cd(Chunk.content_tsv, either).desc(), Chunk.id)
            .limit(pool)
        )

    @staticmethod
    def by_id_statement(vector: list[float], ids: Sequence[str]) -> Select[ChunkRow]:
        """The rows of these chunks with their distance to `vector`; hybrid and multi-query read it for a chunk only one leg found."""
        distance = Chunk.embedding.cosine_distance(vector)
        return (
            select(
                Chunk.id,
                Chunk.content,
                Chunk.chunk_metadata,
                Document.source_path,
                distance.label("distance"),
            )
            .join(Document, Chunk.document_id == Document.id)
            # The legs and this read are separate statements, so a re-ingestion (ADR-121) can soft-delete a chunk in
            # between: it is skipped, never returned.
            .where(
                Chunk.id.in_(ids),
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
            )
        )

    async def rank(
        self,
        session: AsyncSession,
        question: str,
        vector: list[float],
        pool: int,
        section: str | None = None,
    ) -> list[Row[ChunkRow]]:
        # The pool is never smaller than `k`, so a large `k` is not cut short by a small `RETRIEVAL_CANDIDATES`.
        size = max(pool, self._candidates)
        nearest = await self._nearest.rank(session, question, vector, size, section)
        keyword_ids = list(
            (await session.execute(self._keywords(question, size, section)))
            .scalars()
            .all()
        )
        chosen = self.fuse(
            [[row.id for row in nearest], keyword_ids], pool, self._rrf_k
        )
        rows = {row.id: row for row in nearest}
        # A chunk only the keyword leg found has no distance yet: it is read with the same expression as the vector leg.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in rows]
        if missing:
            for row in (
                await session.execute(self.by_id_statement(vector, missing))
            ).all():
                rows[row.id] = row
        return [rows[chunk_id] for chunk_id in chosen if chunk_id in rows]
