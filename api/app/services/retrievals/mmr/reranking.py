"""MMR as the last stage of a search: it picks `k` chunks of the pool the earlier stages gave. Task: RAG-6.7 (ADR-144).

The stored embeddings say how alike two chunks are, so nothing is embedded again and no model is asked. Each chunk keeps its distance to the
question.
"""

from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.mmr.embeddings_reader import ChunkEmbeddingsReading
from app.services.retrievals.mmr.selection import MmrSelection


class MmrReranking:
    def __init__(
        self,
        chunk_embeddings_reader: ChunkEmbeddingsReading,
        lam: float,
        candidates: int,
    ) -> None:
        self._chunk_embeddings_reader = chunk_embeddings_reader
        # `RETRIEVAL_MMR_LAMBDA`: 1 is relevance only, 0 is diversity only.
        self._lam = lam
        # `RETRIEVAL_MMR_CANDIDATES`.
        self._candidates = candidates

    def pool(self, k: int) -> int:
        """How many chunks the earlier stages hand over: never fewer than `k`."""
        return max(k, self._candidates)

    async def rerank(
        self, question: str, chunks: list[RetrievedChunk], k: int
    ) -> list[RetrievedChunk]:
        if len(chunks) < 2:
            return chunks[:k]
        stored = await self._chunk_embeddings_reader.read(
            [chunk.chunk_id for chunk in chunks]
        )
        # A chunk with no embedding is a `KeyError`: leaving it out would return another pool than the one searched.
        similarity = MmrSelection.similarities(
            [stored[chunk.chunk_id] for chunk in chunks]
        )
        return [chunks[index] for index in MmrSelection.order(similarity, self._lam, k)]
