"""Deterministic embeddings for the memory store's tests: texts that share words are near. Task: RAG-6.13."""

import hashlib
import math

from langchain_core.embeddings import Embeddings

from app.core.memory_store import EMBEDDING_DIMENSIONS


class WordEmbeddings(Embeddings):
    """A bag of words hashed into `EMBEDDING_DIMENSIONS` slots and normalised; no model, no network."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    @staticmethod
    def _embed(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIMENSIONS
        for word in text.lower().split():
            digest = hashlib.sha256(word.strip(".,?!").encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]
