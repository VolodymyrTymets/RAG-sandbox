"""RetrievalService.rerank_order: which first-stage positions survive the rerank, and in what order (RAG-6.2)."""

import pytest

from app.services.chat.retrieval.service import RetrievalService


def test_the_highest_scores_come_first_and_the_list_is_cut_to_k() -> None:
    assert RetrievalService.rerank_order([0.1, 3.0, -2.0, 2.5], 2) == [1, 3]


def test_equal_scores_keep_the_first_stage_order() -> None:
    assert RetrievalService.rerank_order([1.0, 1.0, 1.0, 1.0], 3) == [0, 1, 2]


def test_a_tie_among_the_best_is_broken_by_the_first_stage_rank() -> None:
    assert RetrievalService.rerank_order([0.0, 2.0, 5.0, 2.0], 3) == [2, 1, 3]


def test_k_larger_than_the_pool_returns_the_whole_pool_reordered() -> None:
    assert RetrievalService.rerank_order([1.0, 2.0], 5) == [1, 0]


def test_negative_scores_still_order_best_first() -> None:
    # The server gives raw logits (R0 of RAG-6.2): the best of a bad lot is the least negative.
    assert RetrievalService.rerank_order([-11.04, -4.1, -11.0], 3) == [1, 2, 0]


@pytest.mark.parametrize("scores", [[], [0.0]])
def test_an_empty_or_single_pool_keeps_what_it_has(scores: list[float]) -> None:
    assert RetrievalService.rerank_order(scores, 5) == list(range(len(scores)))
