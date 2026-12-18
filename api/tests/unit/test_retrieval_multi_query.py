"""The fusion across the rankings of a question and its variants. Task: RAG-6.3 (ADR-137)."""

from app.services.chat.retrieval.service import RetrievalService


def test_a_chunk_two_variants_rank_first_beats_the_one_the_question_ranks_first() -> (
    None
):
    rankings = [["a", "b"], ["c", "d"], ["c", "e"]]

    assert RetrievalService.fuse(rankings, 2, 60) == ["c", "a"]


def test_a_chunk_every_ranking_holds_beats_one_only_one_ranks_first() -> None:
    rankings = [["x", "shared"], ["y", "shared"], ["z", "shared"]]

    assert RetrievalService.fuse(rankings, 1, 60) == ["shared"]


def test_equal_scores_come_back_in_chunk_id_order_whatever_the_ranking_order() -> None:
    assert RetrievalService.fuse([["b"], ["a"]], 2, 60) == ["a", "b"]
