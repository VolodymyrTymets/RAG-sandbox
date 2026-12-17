from datetime import UTC, datetime

import pytest
from utils.eval.scores import SETTINGS, score_entry

from app.schemas.eval.baseline import Baseline
from app.schemas.eval.score_history import ScoreEntry
from app.services.eval.baseline_builder import BaselineBuilder
from app.services.eval.score_regression import ScoreRegression

PREVIOUS = score_entry()


@pytest.mark.parametrize(
    "newest",
    [
        pytest.param(score_entry(), id="the same scores"),
        pytest.param(score_entry(recall_at_5=0.9, faithfulness=0.95), id="better"),
        pytest.param(score_entry(faithfulness=0.85), id="exactly the allowed drop"),
        pytest.param(score_entry(answers_refused=2), id="fewer refused"),
    ],
)
def test_a_run_that_is_not_worse_has_no_problem(newest: ScoreEntry) -> None:
    assert ScoreRegression.problems(PREVIOUS, newest) == []


@pytest.mark.parametrize(
    ("newest", "problem"),
    [
        pytest.param(
            score_entry(recall_at_5=0.7999),
            "recall_at_5: 0.8000 -> 0.7999, allowed drop 0.0",
            id="any drop of a search score",
        ),
        pytest.param(
            score_entry(faithfulness=0.8499),
            "faithfulness: 0.9000 -> 0.8499, allowed drop 0.05",
            id="more than the allowed drop of an answer score",
        ),
        pytest.param(
            score_entry(answers_refused=4),
            "refused answers: 3 -> 4, allowed rise 0",
            id="more refused",
        ),
    ],
)
def test_what_got_worse_is_named_with_both_values(
    newest: ScoreEntry, problem: str
) -> None:
    assert ScoreRegression.problems(PREVIOUS, newest) == [problem]


def test_all_three_answer_scores_at_their_limit_pass_and_the_mean_cannot_fail_alone() -> (
    None
):
    # Three answer scores each 0.05 lower move the mean by 0.025, which is its limit: the mean rule is the sum of the answer rules over six,
    # so the first failing line is always an answer or a search score (ADR-133).
    at_the_limit = score_entry(
        faithfulness=0.85, answer_relevancy=0.85, context_precision=0.75
    )
    over_it = score_entry(
        faithfulness=0.8499, answer_relevancy=0.8499, context_precision=0.7499
    )

    assert ScoreRegression.problems(PREVIOUS, at_the_limit) == []
    problems = ScoreRegression.problems(PREVIOUS, over_it)
    assert [p.split(":")[0] for p in problems] == [
        "faithfulness",
        "answer_relevancy",
        "context_precision",
    ]


def test_a_refused_count_may_go_down_and_up_again_within_what_was_seen() -> None:
    # 3, 2, 3 happened in RAG-5.6: the chat is sampled.
    three, two = score_entry(answers_refused=3), score_entry(answers_refused=2)
    ceiling = ScoreRegression.refused_ceiling([three, two], three)

    assert ceiling == 3
    assert ScoreRegression.problems(two, three, refused_ceiling=ceiling) == []
    assert ScoreRegression.problems(two, three) == [
        "refused answers: 2 -> 3, allowed rise 0"
    ]


def test_a_count_above_everything_seen_fails_and_names_the_ceiling() -> None:
    two, three = score_entry(answers_refused=2), score_entry(answers_refused=3)
    four = score_entry(answers_refused=4)

    problems = ScoreRegression.problems(
        two, four, refused_ceiling=ScoreRegression.refused_ceiling([three, two], four)
    )

    assert problems == ["refused answers: 3 -> 4, allowed rise 0"]


def test_the_ceiling_ignores_runs_that_measured_something_else() -> None:
    other = score_entry(
        answers_refused=9, settings=SETTINGS.model_copy(update={"top_k": 6})
    )

    assert ScoreRegression.refused_ceiling([other], score_entry()) == 0


@pytest.mark.parametrize(
    ("newest", "changed"),
    [
        pytest.param(
            score_entry(settings=SETTINGS.model_copy(update={"top_k": 6})),
            "top_k",
            id="a setting",
        ),
        pytest.param(score_entry(dataset_sha256="c" * 64), "dataset", id="the dataset"),
    ],
)
def test_runs_that_measure_different_things_are_not_compared_silently(
    newest: ScoreEntry, changed: str
) -> None:
    (problem,) = ScoreRegression.problems(PREVIOUS, newest)

    assert problem.startswith(f"not comparable, {changed} changed")


def test_a_new_baseline_is_not_compared() -> None:
    newest = score_entry(recall_at_5=0.1, new_baseline_reason="chunk size 500")

    assert ScoreRegression.problems(PREVIOUS, newest) == []


def test_another_commit_is_still_compared() -> None:
    newest = score_entry(commit="def5678", recall_at_5=0.7)

    assert ScoreRegression.problems(PREVIOUS, newest) != []


def a_baseline() -> Baseline:
    runs = [score_entry(faithfulness=f) for f in (0.90, 0.92, 0.94)]
    return BaselineBuilder.from_entries(runs, datetime(2026, 2, 1, tzinfo=UTC))


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(score_entry(faithfulness=0.92), id="the baseline's own scores"),
        pytest.param(score_entry(faithfulness=0.87), id="exactly the allowed drop"),
        pytest.param(score_entry(faithfulness=0.99), id="better"),
        pytest.param(
            score_entry(faithfulness=0.92, answers_refused=2), id="fewer refused"
        ),
    ],
)
def test_a_run_at_or_above_run_0_is_above_the_floor(entry: ScoreEntry) -> None:
    assert ScoreRegression.below_baseline(a_baseline(), entry) == []


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        pytest.param(
            score_entry(faithfulness=0.8699),
            "faithfulness: 0.9200 -> 0.8699, allowed drop 0.05",
            id="an answer score below the floor",
        ),
        pytest.param(
            score_entry(faithfulness=0.92, mrr_at_5=0.5999),
            "mrr_at_5: 0.6000 -> 0.5999, allowed drop 0.0",
            id="any drop of a search score",
        ),
        pytest.param(
            score_entry(faithfulness=0.92, answers_refused=4),
            "refused answers: 3 -> 4, allowed rise 0",
            id="more refused than any source run",
        ),
    ],
)
def test_what_is_below_run_0_is_named_with_both_values(
    entry: ScoreEntry, problem: str
) -> None:
    assert ScoreRegression.below_baseline(a_baseline(), entry) == [problem]


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(
            score_entry(recall_at_5=0.1, new_baseline_reason="hybrid search"),
            id="a new baseline",
        ),
        pytest.param(
            score_entry(
                recall_at_5=0.1, settings=SETTINGS.model_copy(update={"top_k": 6})
            ),
            id="other settings",
        ),
        pytest.param(
            score_entry(recall_at_5=0.1, dataset_sha256="c" * 64), id="another dataset"
        ),
    ],
)
def test_another_series_is_not_held_to_run_0(entry: ScoreEntry) -> None:
    assert ScoreRegression.below_baseline(a_baseline(), entry) == []
