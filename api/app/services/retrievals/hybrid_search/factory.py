"""Picks the first-stage search the mode asks for. Task: RAG-6.1 (ADR-134); moved here by RAG-6.5.0 (ADR-141)."""

from app.config import RetrievalMode
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.strategies import FirstStageSearch


class SearchFactory:
    """Builds the first-stage search the mode asks for (`RETRIEVAL_MODE`)."""

    @staticmethod
    def create(mode: RetrievalMode, candidates: int, rrf_k: int) -> FirstStageSearch:
        if mode == "hybrid":
            return HybridSearch(candidates, rrf_k)
        return VectorSearch()
