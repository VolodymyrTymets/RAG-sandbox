"""Which last stage the factory builds. Task: RAG-6.7."""

import pytest
from utils.chunk_embeddings import FakeChunkEmbeddings
from utils.rerank import FakeReranker

from app.services.retrievals.mmr.reranking import MmrReranking
from app.services.retrievals.reranking.cross_encoder import CrossEncoderReranking
from app.services.retrievals.reranking_factory import RerankingFactory
from app.services.retrievals.strategies import Reranking


def create(reranker: FakeReranker | None, mmr_lambda: float | None) -> Reranking:
    return RerankingFactory.create(
        reranker,
        30,
        mmr_lambda=mmr_lambda,
        mmr_candidates=40,
        chunk_embeddings_reader=FakeChunkEmbeddings(),
    )


def test_with_nothing_on_the_stage_asks_for_exactly_k() -> None:
    stage = create(None, None)

    assert isinstance(stage, CrossEncoderReranking)
    assert stage.pool(5) == 5


@pytest.mark.parametrize("lam", [0.0, 0.5])
def test_a_lambda_builds_mmr_with_its_own_pool(lam: float) -> None:
    # A lambda of 0 is on: only None is off.
    stage = create(None, lam)

    assert isinstance(stage, MmrReranking)
    assert stage.pool(5) == 40


def test_a_reranker_and_mmr_together_are_refused() -> None:
    with pytest.raises(ValueError, match="only one of"):
        create(FakeReranker(), 0.5)
