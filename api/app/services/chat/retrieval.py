"""Find the chunks nearest to a question. Task: RAG-4.2 (ADR-117); the hybrid mode is RAG-6.1 (ADR-134).

The service owns a short session per search instead of taking the request's: the chat route streams for as long as the
model generates, and a request session stays open until the stream ends, so it would hold a pooled connection that long.
This departs from "a service is a class over an `AsyncSession`", as `HealthService` does (ADR-110).

Multi-query (RAG-6.3, ADR-137) is a step on top of the mode: the question and a few rewordings of it, written by the chat model, are each ranked
with the mode, and the rankings are fused. Off, nothing below it changes.

Two modes. `vector` is the baseline of run 0: the chunks nearest to the question's embedding. `hybrid` also asks Postgres
full-text search for the chunks that hold the question's words, and merges the two rankings by reciprocal rank fusion (RRF).
The keyword leg is `ts_rank_cd` over a stored `tsvector`, which is not BM25 (no inverse document frequency, no length
normalisation); ADR-134 says what that costs.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Self

from langchain_core.embeddings import Embeddings
from sqlalchemy import Row, Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import RetrievalMode, Settings
from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.core.rerank import Reranker, RerankUnavailable
from app.models import Chunk, Document
from app.services.chat.query_expander import QueryExpanding, QueryExpansionUnavailable

logger = logging.getLogger(__name__)

# One row of the chunk queries: id, content, metadata, source path, cosine distance.
_ChunkRow = tuple[str, str, dict[str, Any], str, float]

# The text-search configuration of `chunks.content_tsv` (revision 0004_chunks_fts). The question must be read with the
# same one, or its words would not match the stored ones.
TEXT_SEARCH_CONFIG = "english"

# What "Postgres is down" looks like here: a connection that cannot be made or kept. The wider DEPENDENCY_ERRORS of
# ADR-110 would also catch a wrong vector length or a missing table (`DataError`, `ProgrammingError`), which are
# configuration bugs that must stay visible as a 500, not read as "unreachable".
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk as the prompt needs it: where it came from and its text. Plain data, so no session outlives the search."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    content: str
    # Cosine distance to the question: 0 is the same direction, and a larger value is a weaker match.
    distance: float


def headings_of(metadata: dict[str, object]) -> tuple[str, ...]:
    # The heading path is written by the chunker (3.3); a chunk without one simply shows its file.
    value = metadata.get("headings")
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


class RetrievalService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        dimension: int,
        *,
        mode: RetrievalMode = "vector",
        rrf_k: int = 60,
        candidates: int = 20,
        reranker: Reranker | None = None,
        rerank_candidates: int = 20,
        expander: QueryExpanding | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        # `VECTOR_DIMENSION`: the length the `chunks.embedding` column takes (ADR-112).
        self._dimension = dimension
        # `RETRIEVAL_MODE`, `RETRIEVAL_RRF_K` and `RETRIEVAL_CANDIDATES` (ADR-134). The defaults are the baseline.
        self._mode = mode
        self._rrf_k = rrf_k
        self._candidates = candidates
        # `RETRIEVAL_RERANK` and `RETRIEVAL_RERANK_CANDIDATES` (ADR-135). No reranker is the baseline: nothing below changes.
        self._reranker = reranker
        self._rerank_candidates = rerank_candidates
        # `RETRIEVAL_MULTI_QUERY` (ADR-137). No expander is the baseline: the question is embedded and ranked once.
        self._expander = expander

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        reranker: Reranker | None,
        expander: QueryExpanding | None = None,
    ) -> Self:
        """The one place that turns the retrieval settings into a service, for the app and for the eval (ADR-136).

        Two copies of this list is how an eval run could measure `vector` while its settings said `hybrid`. The client is passed in,
        because its owner closes it (`app/main.py`, the eval fixture); that it exists exactly when `RETRIEVAL_RERANK` is on is checked here.
        """
        if settings.retrieval_rerank != (reranker is not None):
            raise RuntimeError(
                "RETRIEVAL_RERANK and the reranker disagree: a run would not measure what its settings say"
            )
        if settings.retrieval_multi_query != (expander is not None):
            raise RuntimeError(
                "RETRIEVAL_MULTI_QUERY and the expander disagree: a run would not measure what its settings say"
            )
        return cls(
            session_factory,
            embeddings,
            settings.vector_dimension,
            mode=settings.retrieval_mode,
            rrf_k=settings.retrieval_rrf_k,
            candidates=settings.retrieval_candidates,
            reranker=reranker,
            rerank_candidates=settings.retrieval_rerank_candidates,
            expander=expander,
        )

    @property
    def mode(self) -> RetrievalMode:
        return self._mode

    @property
    def rrf_k(self) -> int:
        return self._rrf_k

    @property
    def candidates(self) -> int:
        return self._candidates

    @property
    def rerank_candidates(self) -> int:
        return self._rerank_candidates

    @property
    def expander(self) -> QueryExpanding | None:
        return self._expander

    @property
    def reranker(self) -> Reranker | None:
        return self._reranker

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        """The `k` live chunks of live documents that best answer `question`, best first.

        `vector` mode: the nearest by cosine distance. `hybrid` mode: the best by reciprocal rank fusion of that
        ranking and the keyword one; each chunk still carries its cosine distance, which the chat's limit reads.

        Ollama or Postgres being unreachable is a 503. Anything else is a bug and propagates as one (ADR-110): a vector
        of the wrong length (the embedding model and `VECTOR_DIMENSION` disagree) raises `RuntimeError`, and a database
        error that is not a lost connection is not mapped either. The log names the class of the error, never the question.

        With multi-query (ADR-137), the question and each rewording of it are ranked with the mode over the same pool and the rankings are fused by
        reciprocal rank fusion; each chunk's distance is still the one to the question, so the chat's limit reads what it always read. A model that
        cannot write the rewordings is a 503: no fallback to the single-question search, which would make a measured run measure something else.

        With a reranker, the mode gives a pool of `max(k, rerank_candidates)` chunks, a cross-encoder rescores them against the
        question, and the best `k` come back, each still with its cosine distance. A reranker that does not answer is a 503: no
        fallback to the first-stage order, which would make a measured run measure something else (ADR-135).
        """
        vector = await self._embed_query(question)
        variants = await self._variant_queries(question)
        pool = k if self._reranker is None else max(k, self._rerank_candidates)
        try:
            async with self._session_factory() as session:
                rows = await self._ranked_rows(session, question, vector, pool)
                if variants:
                    rows = await self._fuse_variants(
                        session, rows, vector, variants, pool
                    )
        except _DATABASE_DOWN as error:
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        chunks = [
            RetrievedChunk(
                chunk_id=row.id,
                source_path=row.source_path,
                headings=headings_of(row.chunk_metadata),
                content=row.content,
                distance=row.distance,
            )
            for row in rows
        ]
        if self._reranker is None or len(chunks) < 2:
            return chunks[:k]
        # The session is closed: a slow reranker must not hold a database connection.
        try:
            scores = await self._reranker.score(
                question, [chunk.content for chunk in chunks]
            )
        except RerankUnavailable as error:
            raise ServiceUnavailableError from error
        return [chunks[index] for index in self.rerank_order(scores, k)]

    async def _embed_query(self, text: str) -> list[float]:
        try:
            vector = await self._embeddings.aembed_query(text)
        except DEPENDENCY_ERRORS as error:
            logger.warning("embedding model is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        if len(vector) != self._dimension:
            raise RuntimeError(
                f"the embedding has {len(vector)} values, but VECTOR_DIMENSION is {self._dimension}"
            )
        return vector

    async def _variant_queries(self, question: str) -> list[tuple[str, list[float]]]:
        """The rewordings of `question` with their embeddings; none when multi-query is off. Runs before any database session opens."""
        if self._expander is None:
            return []
        try:
            wordings = await self._expander.expand(question)
        except QueryExpansionUnavailable as error:
            raise ServiceUnavailableError from error
        return [(wording, await self._embed_query(wording)) for wording in wordings]

    async def _ranked_rows(
        self, session: AsyncSession, question: str, vector: list[float], pool: int
    ) -> list[Row[_ChunkRow]]:
        """The first-stage ranking of one query in the current mode."""
        if self._mode == "hybrid":
            return await self._hybrid_rows(session, question, vector, pool)
        return list((await session.execute(self._vector_statement(vector, pool))).all())

    async def _fuse_variants(
        self,
        session: AsyncSession,
        rows: list[Row[_ChunkRow]],
        vector: list[float],
        variants: Sequence[tuple[str, list[float]]],
        pool: int,
    ) -> list[Row[_ChunkRow]]:
        """Fuses the ranking of the question (`rows`) with one ranking per variant; every kept chunk carries its distance to the question."""
        rankings = [[row.id for row in rows]]
        for wording, variant_vector in variants:
            ranked = await self._ranked_rows(session, wording, variant_vector, pool)
            rankings.append([row.id for row in ranked])
        chosen = self.fuse(rankings, pool, self._rrf_k)
        by_id = {row.id: row for row in rows}
        # A chunk only a variant found has no distance to the question yet: it is read with the same expression as the first leg.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in by_id]
        if missing:
            for row in (
                await session.execute(self._by_id_statement(vector, missing))
            ).all():
                by_id[row.id] = row
        return [by_id[chunk_id] for chunk_id in chosen if chunk_id in by_id]

    @staticmethod
    def rerank_order(scores: Sequence[float], k: int) -> list[int]:
        """The positions of the `k` highest scores, best first; equal scores keep their first-stage order."""
        return sorted(range(len(scores)), key=lambda index: (-scores[index], index))[:k]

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
    def _vector_statement(vector: list[float], k: int) -> Select[_ChunkRow]:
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
            .where(Chunk.deleted.is_(False), Document.deleted.is_(False))
            # The id breaks a tie, so equal distances come back in the same order every time.
            .order_by(distance, Chunk.id)
            .limit(k)
        )

    @staticmethod
    def _keyword_statement(question: str, pool: int) -> Select[str]:
        # `plainto_tsquery` joins the words with AND, which a whole sentence almost never satisfies (0 chunks for each of
        # the 8 questions run 0 missed, docs/features/RAG-6.1/verification.md). The OR form matches a chunk that holds any
        # word and `ts_rank_cd` puts the chunks with more of them, closer together, first.
        both = func.plainto_tsquery(TEXT_SEARCH_CONFIG, question)
        either = cast(func.replace(cast(both, Text), "&", "|"), TSQUERY)
        return (
            select(Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                Chunk.content_tsv.bool_op("@@")(either),
            )
            .order_by(func.ts_rank_cd(Chunk.content_tsv, either).desc(), Chunk.id)
            .limit(pool)
        )

    @staticmethod
    def _by_id_statement(vector: list[float], ids: Sequence[str]) -> Select[_ChunkRow]:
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

    async def _hybrid_rows(
        self, session: AsyncSession, question: str, vector: list[float], k: int
    ) -> list[Row[_ChunkRow]]:
        # The pool is never smaller than `k`, so a large `k` is not cut short by a small `RETRIEVAL_CANDIDATES`.
        pool = max(k, self._candidates)
        nearest = list(
            (await session.execute(self._vector_statement(vector, pool))).all()
        )
        keyword_ids = list(
            (await session.execute(self._keyword_statement(question, pool)))
            .scalars()
            .all()
        )
        chosen = self.fuse([[row.id for row in nearest], keyword_ids], k, self._rrf_k)
        rows = {row.id: row for row in nearest}
        # A chunk only the keyword leg found has no distance yet: it is read with the same expression as the vector leg.
        missing = [chunk_id for chunk_id in chosen if chunk_id not in rows]
        if missing:
            for row in (
                await session.execute(self._by_id_statement(vector, missing))
            ).all():
                rows[row.id] = row
        return [rows[chunk_id] for chunk_id in chosen if chunk_id in rows]
