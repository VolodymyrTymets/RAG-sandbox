"""Makes run 0 from full eval runs. Task: RAG-5.6 (ADR-133).

No file, database or model: entries of the score history go in, the baseline comes out. It refuses what would make the mean mean nothing:
too few runs, runs that did not measure the same thing (P2), a run from another commit or from code with uncommitted changes.
"""

from datetime import datetime

from app.schemas.eval.baseline import MIN_SOURCE_RUNS, Baseline, SourceRun
from app.schemas.eval.score_history import ScoreEntry, Scores


class BaselineBuildError(ValueError):
    """The entries cannot make a baseline. The message says why, without the scores."""


class BaselineBuilder:
    @staticmethod
    def from_entries(entries: list[ScoreEntry], frozen_at: datetime) -> Baseline:
        BaselineBuilder._check(entries)
        names = list(entries[0].scores.model_dump())
        columns = {
            name: [entry.scores.model_dump()[name] for entry in entries]
            for name in names
        }
        scores = Scores(**{name: sum(v) / len(v) for name, v in columns.items()})
        means = [entry.mean_score for entry in entries]
        return Baseline(
            frozen_at=frozen_at,
            settings=entries[0].settings,
            dataset_sha256=entries[0].dataset_sha256,
            scores=scores,
            mean_score=scores.mean(),
            low=Scores(**{name: min(v) for name, v in columns.items()}),
            high=Scores(**{name: max(v) for name, v in columns.items()}),
            mean_low=min(means),
            mean_high=max(means),
            answers_judged=min(entry.answers_judged for entry in entries),
            answers_refused=max(entry.answers_refused for entry in entries),
            source_runs=[
                SourceRun(recorded_at=entry.recorded_at, commit=entry.commit)
                for entry in entries
            ],
        )

    @staticmethod
    def _check(entries: list[ScoreEntry]) -> None:
        if len(entries) < MIN_SOURCE_RUNS:
            raise BaselineBuildError(
                f"run 0 needs at least {MIN_SOURCE_RUNS} runs, got {len(entries)}"
            )
        first = entries[0]
        # The first run may carry the reason: it starts the series the other two follow. A marker later would mean another series began.
        if any(entry.new_baseline_reason is not None for entry in entries[1:]):
            raise BaselineBuildError(
                "only the first of the runs may be marked as a new baseline: a later mark starts another series"
            )
        if any(entry.settings != first.settings for entry in entries):
            raise BaselineBuildError("the runs were made with different settings")
        if any(entry.dataset_sha256 != first.dataset_sha256 for entry in entries):
            raise BaselineBuildError("the runs used different datasets")
        # One commit, so the three runs measured the same code; an older run cannot slip in.
        if any(entry.commit != first.commit for entry in entries):
            raise BaselineBuildError("the runs were made on different commits")
        if any(entry.commit.endswith("-dirty") for entry in entries):
            raise BaselineBuildError(
                "a run was made with uncommitted changes (-dirty): run it again on a clean tree"
            )
