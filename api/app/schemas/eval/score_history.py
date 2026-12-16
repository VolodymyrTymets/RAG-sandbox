"""The history of eval runs, `eval/scores.json`: the six scores of each full run and the settings they were measured under. Task: RAG-5.4.a (ADR-131).

The module does no file I/O (`services/eval/score_history_file.py` reads and writes the file) and imports nothing from `services/`.
"""

from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

SCHEMA_VERSION: Literal[1] = 1
# The report prints four decimals; storing more would show differences nobody can see in a run.
DECIMALS = 4
# The room rounding may take between a stored mean and the mean of the stored scores.
MEAN_ROUNDING = 0.0001


def _rounded(value: float) -> float:
    return round(value, DECIMALS)


Score = Annotated[
    float, Field(ge=0, le=1, allow_inf_nan=False), AfterValidator(_rounded)
]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _Strict(BaseModel):
    # An unknown key is a typo in a hand edit, not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunSettings(_Strict):
    """What makes two runs comparable (P2): another value of any of these is another measurement."""

    chunk_size: int
    chunk_overlap: int
    stored_chunks: int
    corpus_digest: Digest
    embedding_model: Text
    chat_model: Text
    judge_model: Text
    top_k: int
    max_distance: float
    k: int
    ragas_version: Text


class Scores(_Strict):
    recall_at_5: Score
    mrr_at_5: Score
    precision_at_5: Score
    faithfulness: Score
    answer_relevancy: Score
    context_precision: Score

    def mean(self) -> float:
        """The plain average of the six scores, the system's one number."""
        values = list(self.model_dump().values())
        return _rounded(sum(values) / len(values))


class ScoreEntry(_Strict):
    recorded_at: AwareDatetime
    # The commit the run was made on, with `-dirty` when the code under it had uncommitted changes.
    commit: Text
    dataset_sha256: Digest
    settings: RunSettings
    scores: Scores
    mean_score: Score
    answers_judged: Annotated[int, Field(ge=0)]
    answers_refused: Annotated[int, Field(ge=0)]
    # Why this entry starts a new series and is not compared with the one before; None for an ordinary run.
    new_baseline_reason: Text | None = None

    @model_validator(mode="after")
    def _mean_is_the_mean(self) -> Self:
        if abs(self.mean_score - self.scores.mean()) > MEAN_ROUNDING:
            raise ValueError("mean_score is not the average of the six scores")
        return self


class ScoreHistory(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    # Oldest first: the last one is the newest run.
    entries: list[ScoreEntry]
