"""Picks the first-stage search the mode asks for. Task: RAG-6.1 (ADR-134); moved here by RAG-6.5.0 (ADR-141)."""

from app.config import RetrievalMode
from app.services.retrievals.contextual_retrieval.search import (
    ContextualKeywordSearch,
    ContextualVectorSearch,
)
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.small_to_big.child_search import ChildVectorSearch
from app.services.retrievals.strategies import FirstStageSearch


class SearchFactory:
    """Builds the first-stage search the mode asks for (`RETRIEVAL_MODE`)."""

    @staticmethod
    def create(
        mode: RetrievalMode,
        candidates: int,
        rrf_k: int,
        *,
        small_to_big: bool = False,
        contextual: bool = False,
    ) -> FirstStageSearch:
        """`small_to_big` changes what the vector ranking reads, in either mode; the keyword ranking stays (RAG-6.8, ADR-145)."""
        # `contextual` changes what both rankings read (RAG-6.9, ADR-146); the settings refuse it together with `small_to_big`.
        nearest: FirstStageSearch = VectorSearch()
        keywords = None
        if small_to_big:
            nearest = ChildVectorSearch()
        if contextual:
            nearest = ContextualVectorSearch()
            keywords = ContextualKeywordSearch.statement
        if mode == "hybrid":
            return HybridSearch(candidates, rrf_k, nearest, keywords)
        return nearest
