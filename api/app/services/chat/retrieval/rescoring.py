"""Rescoring: a second pass over the pool the first stage returned. Task: RAG-6.2 (ADR-135); moved here by RAG-6.4.0 (ADR-138).

A cross-encoder on the host scores each chunk against the question, and the best `k` are kept, each still with its cosine distance. A reranker that does
not answer is a 503: no fallback to the first-stage order, which would make a measured run measure something else (ADR-135).
"""

from collections.abc import Sequence

from app.core.errors import ServiceUnavailableError
from app.core.rerank import Reranker, RerankUnavailable
from app.services.chat.retrieval.chunks import RetrievedChunk


class CrossEncoderRescoring:
    def __init__(self, reranker: Reranker | None, candidates: int) -> None:
        self._reranker = reranker
        # `RETRIEVAL_RERANK_CANDIDATES`: a right chunk outside the pool cannot be found by reranking.
        self._candidates = candidates

    def pool(self, k: int) -> int:
        """How many chunks the first stage hands over: `k` with reranking off, else never fewer than `k`."""
        return k if self._reranker is None else max(k, self._candidates)

    @staticmethod
    def order(scores: Sequence[float], k: int) -> list[int]:
        """The positions of the `k` highest scores, best first; equal scores keep their first-stage order."""
        return sorted(range(len(scores)), key=lambda index: (-scores[index], index))[:k]

    async def rescore(
        self, question: str, chunks: list[RetrievedChunk], k: int
    ) -> list[RetrievedChunk]:
        if self._reranker is None or len(chunks) < 2:
            return chunks[:k]
        try:
            scores = await self._reranker.score(
                question, [chunk.content for chunk in chunks]
            )
        except RerankUnavailable as error:
            raise ServiceUnavailableError from error
        return [chunks[index] for index in self.order(scores, k)]
