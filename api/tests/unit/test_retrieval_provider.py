"""`get_retrieval_service` hands the retrieval settings to the service. Task: RAG-6.1 (ADR-134)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request

from app.config import Settings
from app.dependencies import get_retrieval_service


def request_with_state() -> Request:
    state = SimpleNamespace(session_factory=object(), embeddings=object())
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_the_provider_builds_the_baseline_service_by_default() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert service.mode == "vector"


def test_the_provider_passes_the_hybrid_mode_on() -> None:
    settings = Settings(retrieval_mode="hybrid")

    service = get_retrieval_service(request_with_state(), settings)

    assert service.mode == "hybrid"
