"""Run 0, the frozen baseline, `eval/baseline.json`: the mean of three full eval runs and how far they differed. Task: RAG-5.6 (ADR-133).

The module does no file I/O (`services/eval/baseline_file.py` reads and writes the file) and imports nothing from `services/`.
"""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.schemas.eval.score_history import (
    MEAN_ROUNDING,
    Digest,
    RunSettings,
    Score,
    Scores,
    Text,
)

SCHEMA_VERSION: Literal[1] = 1
# Three runs is the least that shows a spread at all; the answers are sampled (ADR-131).
MIN_SOURCE_RUNS = 3


class _Strict(BaseModel):
    # An unknown key is a typo in a hand edit, not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceRun(_Strict):
    """One entry of `scores.json` that run 0 was made from."""

    recorded_at: AwareDatetime
    commit: Text


class Baseline(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    frozen_at: AwareDatetime
    # What makes runs comparable (P2): the settings and the dataset every source run shared.
    settings: RunSettings
    dataset_sha256: Digest
    # The mean of each score over the source runs, and the mean of those six means.
    scores: Scores
    mean_score: Score
    # The lowest and the highest each score took in the source runs: how far a run of the same code can differ from run 0.
    low: Scores
    high: Scores
    mean_low: Score
    mean_high: Score
    # The fewest answers judged and the most answers refused in any source run: the worst case the floor allows.
    answers_judged: Annotated[int, Field(ge=0)]
    answers_refused: Annotated[int, Field(ge=0)]
    source_runs: Annotated[list[SourceRun], Field(min_length=MIN_SOURCE_RUNS)]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if abs(self.mean_score - self.scores.mean()) > MEAN_ROUNDING:
            raise ValueError("mean_score is not the average of the six scores")
        # The mean of values lies between their lowest and highest; rounding may move it by half a unit of the last decimal.
        slack = MEAN_ROUNDING
        scores, low, high = (
            self.scores.model_dump(),
            self.low.model_dump(),
            self.high.model_dump(),
        )
        for name, value in scores.items():
            if not low[name] - slack <= value <= high[name] + slack:
                raise ValueError(f"{name} is not between its low and its high")
        if not self.mean_low - slack <= self.mean_score <= self.mean_high + slack:
            raise ValueError("mean_score is not between mean_low and mean_high")
        return self
