"""Run 0 made from full eval runs: the mean, the spread, and every way the builder must refuse (RAG-5.6, ADR-133)."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from utils.eval.scores import SETTINGS, score_entry

from app.schemas.eval.score_history import ScoreEntry
from app.services.eval.baseline_builder import BaselineBuilder, BaselineBuildError

FROZEN_AT = datetime(2026, 2, 1, tzinfo=UTC)


def three_runs() -> list[ScoreEntry]:
    return [
        score_entry(faithfulness=0.90, context_precision=0.80, answers_refused=3),
        score_entry(faithfulness=0.95, context_precision=0.84, answers_refused=2),
        score_entry(faithfulness=0.91, context_precision=0.80, answers_refused=3),
    ]


def test_each_score_is_the_mean_of_the_runs_with_four_decimals() -> None:
    baseline = BaselineBuilder.from_entries(three_runs(), FROZEN_AT)

    assert baseline.scores.faithfulness == 0.92
    assert baseline.scores.context_precision == 0.8133
    assert baseline.scores.recall_at_5 == 0.8


def test_the_mean_score_is_the_average_of_the_six_means() -> None:
    baseline = BaselineBuilder.from_entries(three_runs(), FROZEN_AT)

    assert baseline.mean_score == baseline.scores.mean()


def test_the_spread_is_the_lowest_and_the_highest_of_each_score() -> None:
    baseline = BaselineBuilder.from_entries(three_runs(), FROZEN_AT)

    assert (baseline.low.faithfulness, baseline.high.faithfulness) == (0.90, 0.95)
    assert (baseline.low.recall_at_5, baseline.high.recall_at_5) == (0.8, 0.8)
    assert baseline.mean_low <= baseline.mean_score <= baseline.mean_high


def test_the_worst_case_counts_and_the_source_runs_are_kept() -> None:
    baseline = BaselineBuilder.from_entries(three_runs(), FROZEN_AT)

    assert baseline.answers_refused == 3
    assert baseline.answers_judged == 37
    assert [run.commit for run in baseline.source_runs] == ["abc1234"] * 3
    assert baseline.settings == SETTINGS
    assert baseline.frozen_at == FROZEN_AT


def test_fewer_than_three_runs_are_refused() -> None:
    with pytest.raises(BaselineBuildError, match="at least 3 runs, got 2"):
        BaselineBuilder.from_entries(three_runs()[:2], FROZEN_AT)


@pytest.mark.parametrize(
    ("odd_run", "message"),
    [
        pytest.param(
            lambda: score_entry(
                settings=SETTINGS.model_copy(update={"chunk_size": 500})
            ),
            "different settings",
            id="settings",
        ),
        pytest.param(
            lambda: score_entry(dataset_sha256="c" * 64),
            "different datasets",
            id="dataset",
        ),
        pytest.param(
            lambda: score_entry(commit="other99"),
            "different commits",
            id="two commits",
        ),
        pytest.param(
            lambda: score_entry(new_baseline_reason="chunking"),
            "only the first",
            id="new baseline in the middle",
        ),
    ],
)
def test_runs_that_did_not_measure_the_same_thing_are_refused(
    odd_run: Callable[[], ScoreEntry], message: str
) -> None:
    runs = three_runs()
    runs[1] = odd_run()

    with pytest.raises(BaselineBuildError, match=message):
        BaselineBuilder.from_entries(runs, FROZEN_AT)


def test_the_first_run_may_start_the_series_and_no_later_one_may() -> None:
    first = score_entry(new_baseline_reason="better chunking")
    baseline = BaselineBuilder.from_entries(
        [first, score_entry(), score_entry()], FROZEN_AT
    )

    assert len(baseline.source_runs) == 3
    with pytest.raises(BaselineBuildError, match="only the first"):
        BaselineBuilder.from_entries(
            [score_entry(), score_entry(), score_entry(new_baseline_reason="x")],
            FROZEN_AT,
        )


def test_runs_made_on_uncommitted_code_are_refused() -> None:
    runs = [score_entry(commit="abc1234-dirty") for _ in range(3)]

    with pytest.raises(BaselineBuildError, match="uncommitted changes"):
        BaselineBuilder.from_entries(runs, FROZEN_AT)


def test_the_message_does_not_carry_the_scores() -> None:
    runs = three_runs()
    runs[0] = score_entry(commit="other99", faithfulness=0.9123)

    with pytest.raises(BaselineBuildError) as error:
        BaselineBuilder.from_entries(runs, FROZEN_AT)

    assert "0.9123" not in str(error.value)
