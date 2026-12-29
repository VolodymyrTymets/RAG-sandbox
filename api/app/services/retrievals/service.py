"""Find the chunks that best answer a question. Task: RAG-4.2 (ADR-117); one module per technique since RAG-6.4.0 (ADR-138).

The service owns a short session per search instead of taking the request's: the chat route streams for as long as the
model generates, and a request session stays open until the stream ends, so it would hold a pooled connection that long.
This departs from "a service is a class over an `AsyncSession`", as `HealthService` does (ADR-110).

It embeds the question and runs the stages that are enabled: the first-stage search (`hybrid_search/`: `vector`, the baseline of run 0, or
`hybrid`, ADR-134; `small_to_big/`, ADR-145, changes what its vector ranking reads, and `contextual_retrieval/`, ADR-146, what both rankings read), query planning (`multi_query/`: ADR-137, `hyde/`: ADR-142, or `self_query/`: ADR-143, or `graph_rag/`: ADR-149) and reranking (`reranking/`:
ADR-135, or `mmr/`: ADR-144).
"""

import logging
from collections.abc import Sequence
from typing import Self

from langchain_core.embeddings import Embeddings
from sqlalchemy import Select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import RetrievalMode, Settings
from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.core.rerank import Reranker
from app.services.retrievals.chunks import ChunkRow, RetrievedChunk
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.hybrid_search.factory import SearchFactory
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hyde.passage import PassageGenerating
from app.services.retrievals.mmr.embeddings_reader import ChunkEmbeddingsReader
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.planning import PlanningFactory
from app.services.retrievals.reranking.cross_encoder import CrossEncoderReranking
from app.services.retrievals.reranking_factory import RerankingFactory
from app.services.retrievals.self_query.extractor import (
    SectionExtracting,
)
from app.services.retrievals.self_query.sections_extractor import (
    SectionsExtractor,
)
from app.services.retrievals.strategies import (
    FirstStageSearch,
    QueryPlanning,
    Reranking,
)

logger = logging.getLogger(__name__)

# What "Postgres is down" looks like here: a connection that cannot be made or kept. The wider DEPENDENCY_ERRORS of
# ADR-110 would also catch a wrong vector length or a missing table (`DataError`, `ProgrammingError`), which are
# configuration bugs that must stay visible as a 500, not read as "unreachable".
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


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
        query_expander: QueryExpanding | None = None,
        passage_generator: PassageGenerating | None = None,
        section_extractor: SectionExtracting | None = None,
        mmr_lambda: float | None = None,
        mmr_candidates: int = 20,
        small_to_big: bool = False,
        contextual: bool = False,
        graph_rag: GraphRag | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        # `VECTOR_DIMENSION`: the length the `chunks.embedding` column takes (ADR-112).
        self._dimension = dimension
        # `RETRIEVAL_MODE`, `RETRIEVAL_RRF_K` and `RETRIEVAL_CANDIDATES` (ADR-134). The defaults are the baseline.
        self._mode = mode
        # `RETRIEVAL_SMALL_TO_BIG` (ADR-145). Off is the baseline: the chunks' own embeddings are ranked.
        self._small_to_big = small_to_big
        # `RETRIEVAL_CONTEXTUAL` (ADR-146). Off is the baseline too: `chunk_contexts` is not read.
        self._contextual = contextual
        self._first_stage = SearchFactory.create(
            mode, candidates, rrf_k, small_to_big=small_to_big, contextual=contextual
        )
        self._rrf_k = rrf_k
        self._candidates = candidates
        # `RETRIEVAL_RERANK` and `RETRIEVAL_RERANK_CANDIDATES` (ADR-135). No reranker is the baseline: nothing below changes.
        self._reranker = reranker
        self._rerank_candidates = rerank_candidates
        # `RETRIEVAL_MMR` (ADR-144): a lambda switches it on. None is the baseline too: no embedding is read.
        self._mmr_lambda = mmr_lambda
        self._mmr_candidates = mmr_candidates
        # Always built; with no reranker and no lambda it returns the pool as it is and never calls anything.
        self._reranking: Reranking = RerankingFactory.create(
            reranker,
            rerank_candidates,
            mmr_lambda=mmr_lambda,
            mmr_candidates=mmr_candidates,
            chunk_embeddings_reader=ChunkEmbeddingsReader(session_factory),
        )
        # `RETRIEVAL_MULTI_QUERY` (ADR-137). No expander is the baseline: the question is embedded and ranked once.
        self._query_expander = query_expander
        # `RETRIEVAL_HYDE` (ADR-142). No generator is the baseline too: no passage is asked for.
        self._passage_generator = passage_generator
        # `RETRIEVAL_SELF_QUERY` (ADR-143). No extractor is the baseline too: no section is read and none is asked for.
        self._section_extractor = section_extractor
        # `RETRIEVAL_GRAPH` (ADR-149). No graph is the baseline too: Neo4j is not touched and no entity is asked for.
        self._graph_rag = graph_rag
        # Always built; with no expander, generator, extractor or graph it plans no query and never calls anything.
        self._planning: QueryPlanning = PlanningFactory.create(
            query_expander,
            passage_generator,
            self._embed_query,
            self._first_stage,
            rrf_k,
            section_extractor=section_extractor,
            sections_reader=SectionsExtractor(session_factory),
            graph_rag=graph_rag,
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        reranker: Reranker | None,
        query_expander: QueryExpanding | None = None,
        passage_generator: PassageGenerating | None = None,
        section_extractor: SectionExtracting | None = None,
        graph_rag: GraphRag | None = None,
    ) -> Self:
        """The one place that turns the retrieval settings into a service, for the app and for the eval (ADR-136).

        Two copies of this list is how an eval run could measure `vector` while its settings said `hybrid`. The client is passed in,
        because its owner closes it (`app/main.py`, the eval fixture); that it exists exactly when `RETRIEVAL_RERANK` is on is checked here.
        """
        if settings.retrieval_rerank != (reranker is not None):
            raise RuntimeError(
                "RETRIEVAL_RERANK and the reranker disagree: a run would not measure what its settings say"
            )
        if settings.retrieval_multi_query != (query_expander is not None):
            raise RuntimeError(
                "RETRIEVAL_MULTI_QUERY and the expander disagree: a run would not measure what its settings say"
            )
        if settings.retrieval_hyde != (passage_generator is not None):
            raise RuntimeError(
                "RETRIEVAL_HYDE and the passage generator disagree: a run would not measure what its settings say"
            )
        if settings.retrieval_self_query != (section_extractor is not None):
            raise RuntimeError(
                "RETRIEVAL_SELF_QUERY and the section extractor disagree: a run would not measure what its settings say"
            )
        if settings.retrieval_graph != (graph_rag is not None):
            raise RuntimeError(
                "RETRIEVAL_GRAPH and the graph disagree: a run would not measure what its settings say"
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
            query_expander=query_expander,
            passage_generator=passage_generator,
            section_extractor=section_extractor,
            mmr_lambda=settings.retrieval_mmr_lambda
            if settings.retrieval_mmr
            else None,
            mmr_candidates=settings.retrieval_mmr_candidates,
            small_to_big=settings.retrieval_small_to_big,
            contextual=settings.retrieval_contextual,
            graph_rag=graph_rag,
        )

    @property
    def mode(self) -> RetrievalMode:
        return self._mode

    @property
    def first_stage(self) -> FirstStageSearch:
        return self._first_stage

    @property
    def planning(self) -> QueryPlanning:
        return self._planning

    @property
    def reranking(self) -> Reranking:
        return self._reranking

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
    def mmr_lambda(self) -> float | None:
        return self._mmr_lambda

    @property
    def mmr_candidates(self) -> int:
        return self._mmr_candidates

    @property
    def small_to_big(self) -> bool:
        return self._small_to_big

    @property
    def contextual(self) -> bool:
        return self._contextual

    @property
    def query_expander(self) -> QueryExpanding | None:
        return self._query_expander

    @property
    def passage_generator(self) -> PassageGenerating | None:
        return self._passage_generator

    @property
    def section_extractor(self) -> SectionExtracting | None:
        return self._section_extractor

    @property
    def graph_rag(self) -> GraphRag | None:
        return self._graph_rag

    @property
    def reranker(self) -> Reranker | None:
        return self._reranker

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        """The `k` live chunks of live documents that best answer `question`, best first, each with its cosine distance (the chat's limit reads it).

        Ollama or Postgres being unreachable is a 503. Anything else is a bug and propagates as one (ADR-110): a vector
        of the wrong length (the embedding model and `VECTOR_DIMENSION` disagree) raises `RuntimeError`, and a database
        error that is not a lost connection is not mapped either. The log names the class of the error, never the question.
        A model or reranker that does not answer is a 503 too, with no fallback to the plainer search (ADR-135, ADR-137).
        """
        vector = await self._embed_query(question)
        queries = await self._planning.queries(question)
        pool = self._reranking.pool(k)
        try:
            async with self._session_factory() as session:
                rows = await self._first_stage.rank(session, question, vector, pool)
                rows = await self._planning.merge(session, rows, vector, queries, pool)
        except _DATABASE_DOWN as error:
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        chunks = [RetrievedChunk.from_row(row) for row in rows]
        # The session is closed: a slow reranker must not hold a database connection.
        return await self._reranking.rerank(question, chunks, k)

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

    @staticmethod
    def rerank_order(scores: Sequence[float], k: int) -> list[int]:
        """The positions of the `k` highest scores, best first (moved to `retrievals/reranking/cross_encoder.py`; the tests call it here)."""
        return CrossEncoderReranking.order(scores, k)

    @staticmethod
    def fuse(rankings: Sequence[Sequence[str]], k: int, rrf_k: int) -> list[str]:
        """Reciprocal rank fusion (moved to `HybridSearch.fuse` in `retrievals/hybrid_search/hybrid.py`; the tests call it here)."""
        return HybridSearch.fuse(rankings, k, rrf_k)

    @staticmethod
    def _by_id_statement(vector: list[float], ids: Sequence[str]) -> Select[ChunkRow]:
        return HybridSearch.by_id_statement(vector, ids)
