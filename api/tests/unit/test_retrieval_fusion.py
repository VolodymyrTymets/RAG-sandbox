"""Reciprocal rank fusion of `RetrievalService.fuse` on made-up rankings. Task: RAG-6.1 (ADR-134)."""

import pytest

from app.services.chat.retrieval.service import RetrievalService

RRF_K = 60


def test_a_chunk_both_lists_rank_high_beats_one_that_a_single_list_ranks_first() -> (
    None
):
    fused = RetrievalService.fuse([["a", "b", "c"], ["b", "x", "y"]], 5, RRF_K)

    assert fused[0] == "b"


def test_a_chunk_in_one_list_scores_one_over_rrf_k_plus_its_rank() -> None:
    # "a" is first in one list only: 1/61. "x" is third in the other only: 1/63, so "a" is ahead of it.
    fused = RetrievalService.fuse([["a"], ["p", "q", "x"]], 5, RRF_K)

    assert fused.index("a") < fused.index("x")


def test_the_scores_of_the_two_lists_add_up() -> None:
    # "m" is ranked 3rd in both lists: 2/63. "p" is ranked 1st in one list only: 1/61. 2/63 > 1/61.
    fused = RetrievalService.fuse([["p", "q", "m"], ["r", "s", "m"]], 5, RRF_K)

    assert fused[0] == "m"


def test_equal_scores_come_back_in_id_order() -> None:
    # Both are first in one list and absent from the other: the same score.
    assert RetrievalService.fuse([["b"], ["a"]], 5, RRF_K) == ["a", "b"]


def test_swapped_ranks_of_the_same_two_chunks_tie_and_follow_id_order() -> None:
    assert RetrievalService.fuse([["b", "a"], ["a", "b"]], 5, RRF_K) == ["a", "b"]


def test_the_result_is_cut_to_k() -> None:
    assert RetrievalService.fuse([["a", "b", "c", "d"], ["e", "f"]], 3, RRF_K) == [
        "a",
        "e",
        "b",
    ]


def test_an_empty_keyword_list_leaves_the_vector_order() -> None:
    assert RetrievalService.fuse([["c", "a", "b"], []], 5, RRF_K) == ["c", "a", "b"]


def test_no_lists_give_no_chunks() -> None:
    assert RetrievalService.fuse([[], []], 5, RRF_K) == []


def test_a_chunk_in_both_lists_appears_once() -> None:
    assert RetrievalService.fuse([["a", "b"], ["a", "b"]], 5, RRF_K) == ["a", "b"]


@pytest.mark.parametrize(
    ("rrf_k", "expected_first"),
    [(1, "a"), (1000, "a")],
    ids=["small-k", "large-k"],
)
def test_the_constant_does_not_change_which_list_leader_wins_a_double_listing(
    rrf_k: int, expected_first: str
) -> None:
    # "a" is first in both lists, so it leads whatever the constant is.
    assert (
        RetrievalService.fuse([["a", "b"], ["a", "c"]], 5, rrf_k)[0] == expected_first
    )
