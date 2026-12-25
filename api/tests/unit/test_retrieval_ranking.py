"""The ranking factory builds the first-stage strategy the mode asks for. Task: RAG-6.4.0 (ADR-138)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request

from app.config import Settings
from app.dependencies import get_retrieval_service
from app.services.retrievals.hybrid_search.hybrid import HybridSearch
from app.services.retrievals.hybrid_search.vector import VectorSearch


def request_with_state() -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=None,
        query_expander=None,
        hypothetical_passage=None,
        section_extractor=None,
        graph_rag=None,
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_the_baseline_mode_builds_the_vector_ranking() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert isinstance(service.first_stage, VectorSearch)


def test_the_hybrid_mode_builds_the_hybrid_ranking() -> None:
    service = get_retrieval_service(
        request_with_state(), Settings(retrieval_mode="hybrid")
    )

    assert isinstance(service.first_stage, HybridSearch)
