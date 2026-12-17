"""The run 0 schema: what a baseline file may hold (RAG-5.6, ADR-133)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError
from utils.eval.scores import score_entry

from app.schemas.eval.baseline import Baseline
from app.schemas.eval.score_history import Scores
from app.services.eval.baseline_builder import BaselineBuilder


def baseline_data() -> dict[str, Any]:
    entries = [score_entry(faithfulness=f) for f in (0.90, 0.95, 0.91)]
    baseline = BaselineBuilder.from_entries(entries, datetime(2026, 2, 1, tzinfo=UTC))
    return baseline.model_dump(mode="json")


def test_a_built_baseline_is_valid_and_round_trips() -> None:
    data = baseline_data()

    assert Baseline.model_validate(data).model_dump(mode="json") == data


def test_a_mean_that_is_not_the_average_is_refused() -> None:
    data = baseline_data()
    data["mean_score"] = 0.5

    with pytest.raises(ValidationError, match="not the average"):
        Baseline.model_validate(data)


def test_a_score_outside_its_spread_is_refused() -> None:
    data = baseline_data()
    data["scores"]["faithfulness"] = 0.99
    # Keep the mean right, so only the spread rule can refuse it.
    data["mean_score"] = Scores.model_validate(data["scores"]).mean()
    data["mean_high"] = data["mean_score"]

    with pytest.raises(ValidationError, match="between its low and its high"):
        Baseline.model_validate(data)


def test_fewer_than_three_source_runs_are_refused() -> None:
    data = baseline_data()
    data["source_runs"] = data["source_runs"][:2]

    with pytest.raises(ValidationError, match="at least 3"):
        Baseline.model_validate(data)


def test_an_unknown_key_is_refused() -> None:
    data = baseline_data()
    data["floor"] = 0.5

    with pytest.raises(ValidationError, match="floor"):
        Baseline.model_validate(data)
