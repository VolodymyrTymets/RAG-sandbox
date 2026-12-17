"""`get_retrieval_service` hands the retrieval settings to the service. Tasks: RAG-6.1 (ADR-134), RAG-6.2 (ADR-135)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request

from app.config import Settings
from app.core.rerank import RerankerClient
from app.dependencies import get_retrieval_service


def request_with_state(reranker: RerankerClient | None = None) -> Request:
    state = SimpleNamespace(
        session_factory=object(), embeddings=object(), reranker=reranker
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_the_provider_builds_the_baseline_service_by_default() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert service.mode == "vector"


def test_the_provider_passes_the_hybrid_mode_on() -> None:
    settings = Settings(retrieval_mode="hybrid")

    service = get_retrieval_service(request_with_state(), settings)

    assert service.mode == "hybrid"


def test_the_provider_builds_a_service_without_a_reranker_by_default() -> None:
    assert get_retrieval_service(request_with_state(), Settings()).reranker is None


async def test_the_provider_hands_the_reranker_of_the_app_state_to_the_service() -> (
    None
):
    reranker = RerankerClient("http://localhost:8081", 5)
    settings = Settings(retrieval_rerank=True)

    service = get_retrieval_service(request_with_state(reranker), settings)

    # The very object of the app state: a client built per request would never be closed (ADR-135).
    assert service.reranker is reranker
    await reranker.aclose()
