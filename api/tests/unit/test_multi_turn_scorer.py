"""`MultiTurnScorer`: the two arms, one rule, no fallback. Task: RAG-6.4.a (ADR-140)."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from utils.eval.reviewing import (
    EXCERPT,
    FILE_TEXT,
    corpus_with,
    multi_turn_case,
    multi_turn_dataset_of,
)

from app.schemas.eval.multi_turn_dataset import MultiTurnCase
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.eval.multi_turn_scorer import (
    MultiTurnReporter,
    MultiTurnScorer,
    RewriterDoesNothingError,
)
from app.services.eval.retrieval_scorer import NothingToScoreError
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import (
    QueryRewriteUnavailable,
)

RIGHT = f"# Providers\n\n{EXCERPT}"


def chunk(text: str, chunk_id: str = "c") -> RetrievedChunk:
    return RetrievedChunk(chunk_id, "p.md", ("Providers",), text, 0.2)


def case(case_id: str, question: str) -> MultiTurnCase:
    return multi_turn_case(case_id).model_copy(update={"question": question})


class FakeSearcher:
    def __init__(self, by_query: dict[str, list[RetrievedChunk]]) -> None:
        self._by_query = by_query
        self.calls: list[tuple[str, int]] = []

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        self.calls.append((question, k))
        return self._by_query.get(question, [])


class FakeRewriter:
    def __init__(
        self,
        rewrites: dict[str, str],
        history_turns: int = 3,
        error: Exception | None = None,
    ) -> None:
        self._rewrites = rewrites
        self._history_turns = history_turns
        self._error = error
        self.calls: list[tuple[str, list[StoredTurn]]] = []

    @property
    def history_turns(self) -> int:
        return self._history_turns

    async def rewrite(
        self,
        question: str,
        turns: Sequence[StoredTurn],
        summary: str = "",
        memories: Sequence[str] = (),
    ) -> str:
        self.calls.append((question, list(turns)))
        if self._error is not None:
            raise self._error
        return self._rewrites.get(question, question)


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    return corpus_with(tmp_path / "corpus", {"p.md": FILE_TEXT})


async def test_each_arm_is_scored_on_what_it_searched(corpus: Path) -> None:
    # m001: the rewrite finds the source at 1 where the question missed; m002: found at 3 both ways;
    # m003: found at 1 as asked, lost by the rewrite; m004: missed both ways.
    searcher = FakeSearcher(
        {
            "Q1": [chunk("x")],
            "standalone 1": [chunk(RIGHT)],
            "Q2": [chunk("x"), chunk("y"), chunk(RIGHT)],
            "Q3": [chunk(RIGHT)],
            "standalone 3": [chunk("x")],
        }
    )
    rewriter = FakeRewriter(
        {"Q1": "standalone 1", "Q2": "Q2", "Q3": "standalone 3", "Q4": "standalone 4"}
    )
    cases = [case(f"m00{n}", f"Q{n}") for n in (1, 2, 3, 4)]

    report = await MultiTurnScorer(searcher, rewriter).score(
        multi_turn_dataset_of(corpus, *cases)
    )

    assert (report.control.ranks, report.technique.ranks) == (
        (None, 3, 1, None),
        (1, 3, None, None),
    )
    assert (report.control.recall, report.technique.recall) == (0.5, 0.5)
    assert report.control.mrr == pytest.approx((1 / 3 + 1) / 4)
    assert report.technique.mrr == pytest.approx((1 + 1 / 3) / 4)
    assert report.control.precision == pytest.approx(2 / (5 * 4))
    assert [item.outcome for item in report.comparisons] == [
        "better",
        "same",
        "worse",
        "same",
    ]
    assert [report.count(name) for name in ("better", "worse", "same")] == [1, 1, 2]


async def test_both_arms_search_with_the_same_depth_and_the_control_asks_as_written(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({})
    rewriter = FakeRewriter({"Q1": "standalone 1"})

    await MultiTurnScorer(searcher, rewriter, k=4).score(
        multi_turn_dataset_of(corpus, case("m001", "Q1"))
    )

    assert searcher.calls == [("Q1", 4), ("standalone 1", 4)]


async def test_the_rewriter_gets_the_follow_up_as_asked_and_the_history_in_order(
    corpus: Path,
) -> None:
    rewriter = FakeRewriter({})
    first = case("m001", "Q1")

    await MultiTurnScorer(FakeSearcher({}), rewriter).score(
        multi_turn_dataset_of(corpus, first)
    )

    assert rewriter.calls == [
        ("Q1", [StoredTurn("What is a module?", "A module groups providers.")])
    ]


async def test_a_rewrite_that_equals_the_question_is_reported_as_unchanged(
    corpus: Path,
) -> None:
    report = await MultiTurnScorer(FakeSearcher({}), FakeRewriter({})).score(
        multi_turn_dataset_of(corpus, case("m001", "Q1"))
    )

    assert report.comparisons[0].unchanged is True
    assert "(rewrite equals the question)" in MultiTurnReporter.render(report)


async def test_a_rewriter_that_cannot_answer_fails_the_score_with_no_fallback(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({})
    rewriter = FakeRewriter({}, error=QueryRewriteUnavailable())

    with pytest.raises(QueryRewriteUnavailable):
        await MultiTurnScorer(searcher, rewriter).score(
            multi_turn_dataset_of(corpus, case("m001", "Q1"))
        )


def test_a_rewriter_that_reads_no_history_is_refused() -> None:
    with pytest.raises(RewriterDoesNothingError):
        MultiTurnScorer(FakeSearcher({}), FakeRewriter({}, history_turns=0))


def test_a_depth_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="k must be at least 1"):
        MultiTurnScorer(FakeSearcher({}), FakeRewriter({}), k=0)


async def test_a_dataset_with_no_case_cannot_be_scored(corpus: Path) -> None:
    with pytest.raises(NothingToScoreError):
        await MultiTurnScorer(FakeSearcher({}), FakeRewriter({})).score(
            multi_turn_dataset_of(corpus, case("m001", "Q1")).model_copy(
                update={"cases": []}
            )
        )


async def test_the_report_names_the_settings_both_arms_and_every_case(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({"standalone 1": [chunk(RIGHT)]})
    rewriter = FakeRewriter({"Q1": "standalone 1"})
    report = await MultiTurnScorer(searcher, rewriter).score(
        multi_turn_dataset_of(corpus, case("m001", "Q1"), case("m002", "Q2"))
    )

    text = MultiTurnReporter.render(report, ["header line"])

    lines = text.splitlines()
    assert lines[0] == "header line"
    assert "scored 2 follow-up cases" in lines
    assert "recall@5        0.0000 (0/2)      0.5000 (1/2)" in lines
    assert "m001: control miss, rewritten 1 (better)" in lines
    assert "  rewrite:   standalone 1" in lines
    assert "cases: 1 better, 0 worse, 1 same with the rewrite" in lines
