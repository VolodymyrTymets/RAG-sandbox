from datetime import UTC, datetime

import pytest
from utils.eval.scores import SETTINGS, score_entry

from app.schemas.eval.baseline import Baseline
from app.schemas.eval.score_history import RunSettings, ScoreEntry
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


def test_all_three_answer_scores_at_their_limit_pass_and_over_it_each_is_named() -> (
    None
):
    # Three answer scores each 0.05 lower move the mean by 0.025, which is its limit: the mean rule is the sum of the answer rules over six,
    # so, rounding aside, a failing run always has an answer or a search score named first (ADR-133).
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


def test_the_ceiling_never_lowers_the_limit_below_the_previous_run() -> None:
    three = score_entry(answers_refused=3)

    assert ScoreRegression.refused_ceiling([], three) == 0
    assert ScoreRegression.problems(three, three, refused_ceiling=0) == []


def test_the_ceiling_counts_only_the_series_since_the_last_marker() -> None:
    old = run_on(1, answers_refused=9)
    marker = score_entry(
        recorded_at=datetime(2026, 1, 2, tzinfo=UTC),
        answers_refused=2,
        new_baseline_reason="hybrid search",
    )
    after = run_on(3, answers_refused=2)

    assert ScoreRegression.refused_ceiling([old, marker, after], after) == 2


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


@pytest.mark.parametrize(
    ("changes", "changed"),
    [
        ({"retrieval_mode": "hybrid", "rrf_k": 60, "candidates": 20}, "retrieval_mode"),
        (
            {
                "rerank": True,
                "rerank_candidates": 20,
                "rerank_model": "bge-reranker-v2-m3-Q8_0.gguf",
            },
            "rerank",
        ),
    ],
    ids=["hybrid", "reranked"],
)
def test_a_technique_run_is_not_comparable_with_run_0_without_a_reason(
    changes: dict[str, object], changed: str
) -> None:
    technique = RunSettings.model_validate({**SETTINGS.model_dump(), **changes})

    problems = ScoreRegression.problems(PREVIOUS, score_entry(settings=technique))

    assert problems[0].startswith(f"not comparable, {changed}")


def test_a_run_with_the_values_of_run_0_is_comparable_whatever_the_defaults() -> None:
    # Settings written before the technique keys existed and settings built with them are the same measurement.
    same = RunSettings.model_validate_json(SETTINGS.model_dump_json())

    assert ScoreRegression.problems(PREVIOUS, score_entry(settings=same)) == []


def test_a_new_baseline_is_not_compared() -> None:
    newest = score_entry(recall_at_5=0.1, new_baseline_reason="chunk size 500")

    assert ScoreRegression.problems(PREVIOUS, newest) == []


def test_another_commit_is_still_compared() -> None:
    newest = score_entry(commit="def5678", recall_at_5=0.7)

    assert ScoreRegression.problems(PREVIOUS, newest) != []


def run_on(
    day: int,
    *,
    faithfulness: float = 0.9,
    recall_at_5: float = 0.8,
    answers_refused: int = 3,
) -> ScoreEntry:
    return score_entry(
        recorded_at=datetime(2026, 1, day, tzinfo=UTC),
        faithfulness=faithfulness,
        recall_at_5=recall_at_5,
        answers_refused=answers_refused,
    )


def a_baseline() -> Baseline:
    runs = [run_on(day, faithfulness=f) for day, f in ((1, 0.90), (2, 0.92), (3, 0.94))]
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


def test_a_series_is_a_place_in_the_history_not_only_equal_settings() -> None:
    # A technique that changes code and no recorded setting is marked once; the runs after the mark have run 0's settings and are not run 0's.
    baseline = a_baseline()
    run_0 = [
        run_on(day, faithfulness=f) for day, f in ((1, 0.90), (2, 0.92), (3, 0.94))
    ]
    marker = score_entry(
        recorded_at=datetime(2026, 1, 4, tzinfo=UTC),
        faithfulness=0.80,
        new_baseline_reason="hybrid search",
    )
    later = run_on(5, faithfulness=0.80)

    series = ScoreRegression.baseline_series(baseline, [*run_0, marker, later])

    assert series == run_0
    assert later not in series


def test_a_new_run_0_is_not_held_against_the_runs_before_its_marker() -> None:
    old = [run_on(day, recall_at_5=0.8) for day in (1, 2)]
    first = score_entry(
        recorded_at=datetime(2026, 1, 3, tzinfo=UTC),
        recall_at_5=0.85,
        new_baseline_reason="better chunking",
    )
    rest = [run_on(day, recall_at_5=0.85) for day in (4, 5)]
    baseline = BaselineBuilder.from_entries(
        [first, *rest], datetime(2026, 2, 1, tzinfo=UTC)
    )

    series = ScoreRegression.baseline_series(baseline, [*old, first, *rest])

    assert series == [first, *rest]
    # The old runs are below the new run 0 on recall, and are not asked.
    assert ScoreRegression.below_baseline(baseline, old[0]) != []


def test_without_the_source_runs_in_the_history_there_is_no_series() -> None:
    assert ScoreRegression.baseline_series(a_baseline(), [run_on(9)]) == []


def test_a_reworded_prompt_is_not_comparable_with_the_run_before_without_a_reason() -> (
    None
):
    # RAG-7.5 (ADR-154): the wording is a setting of the run (P2).
    reworded = SETTINGS.model_copy(update={"prompts": {"chat-answer-rules": 2}})

    (problem,) = ScoreRegression.problems(PREVIOUS, score_entry(settings=reworded))

    assert problem.startswith("not comparable, prompts changed")


def test_a_reworded_prompt_with_a_reason_starts_a_new_series_and_is_not_compared() -> (
    None
):
    reworded = SETTINGS.model_copy(update={"prompts": {"chat-answer-rules": 2}})
    newest = score_entry(
        settings=reworded, recall_at_5=0.1, new_baseline_reason="answer prompt v2"
    )

    assert ScoreRegression.problems(PREVIOUS, newest) == []
