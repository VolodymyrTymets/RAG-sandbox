import pytest
from utils.eval.scores import SETTINGS, score_entry

from app.schemas.eval.score_history import ScoreEntry
from app.services.eval.score_regression import ScoreRegression

PREVIOUS = score_entry()


@pytest.mark.parametrize(
    "newest",
    [
        pytest.param(score_entry(), id="the same scores"),
        pytest.param(score_entry(recall_at_5=0.9, faithfulness=0.95), id="better"),
        pytest.param(score_entry(faithfulness=0.87), id="exactly the allowed drop"),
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
            score_entry(faithfulness=0.8699),
            "faithfulness: 0.9000 -> 0.8699, allowed drop 0.03",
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


def test_the_mean_has_a_smaller_allowed_drop_than_one_answer_score() -> None:
    # The three answer scores drop together and the search scores not at all. At 0.02 each the mean drops by 0.01, which still passes; at
    # 0.03 each, every score is within its own limit and only the mean fails.
    at_the_limit = score_entry(
        faithfulness=0.88, answer_relevancy=0.88, context_precision=0.78
    )
    over_it = score_entry(
        faithfulness=0.87, answer_relevancy=0.87, context_precision=0.77
    )

    assert ScoreRegression.problems(PREVIOUS, at_the_limit) == []
    (problem,) = ScoreRegression.problems(PREVIOUS, over_it)
    assert problem.startswith("mean_score: ")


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
