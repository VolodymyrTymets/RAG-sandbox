"""The rules that join the steps of the chat turn graph. Task: RAG-6.10 (ADR-148)."""

import pytest

from app.graph.nodes import RagNodes
from app.graph.state import RAGState


@pytest.mark.parametrize(
    ("accepted", "attempts", "max_retries", "next_step"),
    [
        pytest.param(True, 1, 2, "generate", id="accepted"),
        pytest.param(True, 3, 2, "generate", id="accepted on the last attempt"),
        pytest.param(False, 1, 2, "reformulate", id="rejected with retries left"),
        pytest.param(False, 2, 2, "reformulate", id="rejected, the last retry left"),
        pytest.param(False, 3, 2, "not_found", id="rejected with none left"),
        pytest.param(False, 1, 0, "not_found", id="rejected when no retry is allowed"),
    ],
)
def test_a_search_is_answered_redone_or_refused_by_the_attempts_left(
    accepted: bool, attempts: int, max_retries: int, next_step: str
) -> None:
    state: RAGState = {
        "accepted": accepted,
        "attempts": attempts,
        "max_retries": max_retries,
    }

    assert RagNodes.after_grade(state) == next_step


@pytest.mark.parametrize(
    ("repeat", "next_step"),
    [(False, "retrieve"), (True, "not_found")],
    ids=["new query", "repeated query"],
)
def test_a_repeated_reformulation_is_not_searched_again(
    repeat: bool, next_step: str
) -> None:
    assert RagNodes.after_reformulate({"repeat": repeat}) == next_step
