"""MMR picks from a pool without repeating itself. Task: RAG-6.7."""

import pytest
from utils.chunk_embeddings import FakeChunkEmbeddings

from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.mmr.reranking import MmrReranking

QUESTION = "a question"
# "a" and "copy" point the same way, "other" is at a right angle to both, "third" to all three.
VECTORS = {
    "a": [1.0, 0.0, 0.0],
    "copy": [2.0, 0.0, 0.0],
    "other": [0.0, 1.0, 0.0],
    "third": [0.0, 0.0, 1.0],
}


def chunk(chunk_id: str, distance: float = 0.1) -> RetrievedChunk:
    return RetrievedChunk(chunk_id, f"{chunk_id}.md", (), chunk_id, distance)


POOL = [chunk("a", 0.4), chunk("copy", 0.1), chunk("other", 0.3), chunk("third", 0.2)]


def reranking(lam: float, candidates: int = 4) -> MmrReranking:
    return MmrReranking(FakeChunkEmbeddings(VECTORS), lam, candidates)


def ids(chunks: list[RetrievedChunk]) -> list[str]:
    return [found.chunk_id for found in chunks]


def test_the_pool_is_the_candidates_and_never_less_than_k() -> None:
    assert reranking(0.5, candidates=20).pool(5) == 20
    assert reranking(0.5, candidates=3).pool(5) == 5


async def test_a_different_chunk_is_picked_before_the_second_copy() -> None:
    found = await reranking(0.5).rerank(QUESTION, POOL, 3)

    assert ids(found) == ["a", "other", "third"]


async def test_lambda_one_keeps_the_order_of_the_pool() -> None:
    found = await reranking(1.0).rerank(QUESTION, POOL, 3)

    assert found == POOL[:3]


async def test_lambda_zero_still_picks_the_first_of_the_pool_first() -> None:
    found = await reranking(0.0).rerank(QUESTION, POOL, 3)

    assert ids(found) == ["a", "other", "third"]


async def test_each_chunk_keeps_its_distance_to_the_question() -> None:
    found = await reranking(0.5).rerank(QUESTION, POOL, 4)

    assert sorted(found, key=lambda one: one.chunk_id) == sorted(
        POOL, key=lambda one: one.chunk_id
    )


async def test_equal_scores_keep_the_order_of_the_pool() -> None:
    pool = [chunk("a"), chunk("third"), chunk("other")]

    # Lambda 0 and nothing alike: every later pick is a tie.
    found = await reranking(0.0).rerank(QUESTION, pool, 3)

    assert ids(found) == ["a", "third", "other"]


async def test_k_above_the_pool_returns_every_chunk_once() -> None:
    found = await reranking(0.5).rerank(QUESTION, POOL, 10)

    assert ids(found) == ["a", "other", "third", "copy"]


async def test_relevance_is_the_place_in_a_pool_shorter_than_asked_for() -> None:
    # Three chunks of an asked 20, at lambda 0.8. The copy (second) beats the other chunk (third) by `lambda / size - (1 - lambda)`:
    # 0.8/3 - 0.2 > 0 by the chunks there are, and 0.8/20 - 0.2 < 0 by the size asked for.
    found = await reranking(0.8, candidates=20).rerank(QUESTION, POOL[:3], 2)

    assert ids(found) == ["a", "copy"]


@pytest.mark.parametrize("pool", [[], [POOL[0]]])
async def test_a_pool_with_nothing_to_compare_reads_no_embedding(
    pool: list[RetrievedChunk],
) -> None:
    embeddings = FakeChunkEmbeddings()

    assert await MmrReranking(embeddings, 0.5, 20).rerank(QUESTION, pool, 5) == pool
    assert embeddings.calls == []


async def test_a_chunk_with_no_embedding_is_an_error_and_not_left_out() -> None:
    with pytest.raises(KeyError):
        await MmrReranking(FakeChunkEmbeddings(), 0.5, 20).rerank(QUESTION, POOL, 2)
