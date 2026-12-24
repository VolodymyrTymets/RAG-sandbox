"""The reranking keeps the order when reranking is off, and the pool it asks the first stage for is never smaller than `k`. Task: RAG-6.4.0 (ADR-138)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request

from app.config import Settings
from app.core.rerank import RerankerClient
from app.dependencies import get_retrieval_service
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.reranking.cross_encoder import CrossEncoderReranking


def request_with_reranker(reranker: RerankerClient | None) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=reranker,
        query_expander=None,
        hypothetical_passage=None,
        section_extractor=None,
        graph_rag=None,
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


async def test_with_reranking_off_the_reranking_keeps_the_first_stage_order() -> None:
    service = get_retrieval_service(request_with_reranker(None), Settings())
    chunks = [
        RetrievedChunk(str(index), "a.md", (), f"text {index}", 0.1)
        for index in range(4)
    ]

    assert isinstance(service.reranking, CrossEncoderReranking)
    assert service.reranker is None
    assert service.reranking.pool(5) == 5
    assert await service.reranking.rerank("a question", chunks, 3) == chunks[:3]


async def test_with_reranking_on_the_cross_encoder_reranking_is_built() -> None:
    reranker = RerankerClient("http://localhost:8081", 5)

    service = get_retrieval_service(
        request_with_reranker(reranker), Settings(retrieval_rerank=True)
    )

    assert isinstance(service.reranking, CrossEncoderReranking)
    assert service.reranker is reranker
    await reranker.aclose()


def test_the_pool_is_never_smaller_than_k() -> None:
    reranking = CrossEncoderReranking(cast(RerankerClient, object()), 20)

    assert (reranking.pool(5), reranking.pool(30)) == (20, 30)
