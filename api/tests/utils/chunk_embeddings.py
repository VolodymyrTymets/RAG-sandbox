"""Chosen chunk embeddings, for MMR. Task: RAG-6.7."""

from collections.abc import Sequence


class FakeChunkEmbeddings:
    """Gives the vectors it was built with for the ids it is asked about; keeps every list of ids."""

    def __init__(self, vectors: dict[str, list[float]] | None = None) -> None:
        self._vectors = vectors or {}
        self.calls: list[list[str]] = []

    async def read(self, chunk_ids: Sequence[str]) -> dict[str, list[float]]:
        self.calls.append(list(chunk_ids))
        return {
            chunk_id: self._vectors[chunk_id]
            for chunk_id in chunk_ids
            if chunk_id in self._vectors
        }
