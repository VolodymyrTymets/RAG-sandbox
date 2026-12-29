"""Which last stage a service runs: the cross-encoder or MMR. Task: RAG-6.7 (ADR-144).

As `PlanningFactory` does for query planning: the choice between techniques lives here, so `RetrievalService` has no branch per technique
(ADR-138). Both reorder a pool and keep the best `k`, and only one of them runs.
"""

from app.core.rerank import Reranker
from app.services.retrievals.mmr.embeddings_reader import ChunkEmbeddingsReading
from app.services.retrievals.mmr.reranking import MmrReranking
from app.services.retrievals.reranking.cross_encoder import CrossEncoderReranking
from app.services.retrievals.strategies import Reranking


class RerankingFactory:
    @staticmethod
    def create(
        reranker: Reranker | None,
        rerank_candidates: int,
        *,
        mmr_lambda: float | None,
        mmr_candidates: int,
        chunk_embeddings_reader: ChunkEmbeddingsReading,
    ) -> Reranking:
        """MMR with a lambda, else the cross-encoder, which with no reranker returns the pool as it is."""
        if mmr_lambda is None:
            return CrossEncoderReranking(reranker, rerank_candidates)
        # `Settings` refuses the pair from the environment; a service built by hand must not drop one of them silently.
        if reranker is not None:
            raise ValueError("only one of a reranker and MMR can be given")
        return MmrReranking(chunk_embeddings_reader, mmr_lambda, mmr_candidates)
