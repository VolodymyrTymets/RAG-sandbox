"""Picks the first-stage search the mode asks for. Task: RAG-6.1 (ADR-134); moved here by RAG-6.5.0 (ADR-141)."""

from app.config import RetrievalMode
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.small_to_big.child_search import ChildVectorSearch
from app.services.retrievals.strategies import FirstStageSearch


class SearchFactory:
    """Builds the first-stage search the mode asks for (`RETRIEVAL_MODE`)."""

    @staticmethod
    def create(
        mode: RetrievalMode, candidates: int, rrf_k: int, *, small_to_big: bool = False
    ) -> FirstStageSearch:
        """`small_to_big` changes what the vector ranking reads, in either mode; the keyword ranking stays (RAG-6.8, ADR-145)."""
        nearest = ChildVectorSearch() if small_to_big else VectorSearch()
        if mode == "hybrid":
            return HybridSearch(candidates, rrf_k, nearest)
        return nearest
