"""Whether an eval run is worse than the one before it, or than run 0. Tasks: RAG-5.4.a (ADR-131), RAG-5.6 (ADR-133).

No file, database or model: entries of the score history and the baseline go in, what got worse comes out. A unit test runs it on the committed
files, so CI sees a worse run without running the eval.
"""

from typing import ClassVar

from app.schemas.eval.baseline import Baseline
from app.schemas.eval.score_history import RunSettings, ScoreEntry


class ScoreRegression:
    # How far a score may drop. The search gives the same numbers on every run; the answers are sampled and judged by a local model.
    # Runs of the same code were 0.0486 apart on faithfulness (RAG-5.6), so a strict "never lower" would fail on noise, and so did 0.03 (ADR-133).
    # The mean's limit is what the three answer limits can add up to (3 x 0.05 / 6): apart from rounding, no run can fail on the mean alone.
    ALLOWED_DROPS: ClassVar[dict[str, float]] = {
        "recall_at_5": 0.0,
        "mrr_at_5": 0.0,
        "precision_at_5": 0.0,
        "faithfulness": 0.05,
        "answer_relevancy": 0.05,
        "context_precision": 0.05,
        "mean_score": 0.025,
    }
    # A drop of exactly the allowed size passes, whatever the last bits of the float subtraction say.
    _FLOAT_SLACK = 1e-9

    @staticmethod
    def _values(entry: ScoreEntry) -> dict[str, float]:
        return {**entry.scores.model_dump(), "mean_score": entry.mean_score}

    @staticmethod
    def _changes(
        settings: RunSettings, dataset_sha256: str, other: ScoreEntry
    ) -> list[str]:
        """What `other` measured differently from `settings` and `dataset_sha256`; empty when the two are comparable. The commit is not part of it."""
        before = settings.model_dump()
        changed = [
            name
            for name, value in other.settings.model_dump().items()
            if before[name] != value
        ]
        if other.dataset_sha256 != dataset_sha256:
            changed.append("dataset")
        return changed

    @staticmethod
    def _worse(before: dict[str, float], after: dict[str, float]) -> list[str]:
        return [
            f"{name}: {before[name]:.4f} -> {after[name]:.4f}, allowed drop {allowed}"
            for name, allowed in ScoreRegression.ALLOWED_DROPS.items()
            if before[name] - after[name] > allowed + ScoreRegression._FLOAT_SLACK
        ]

    @staticmethod
    def _segments(entries: list[ScoreEntry]) -> list[list[ScoreEntry]]:
        """The history cut into series: an entry with a new-baseline reason starts one, the first entry starts the first.

        A series is a place in the history, not only equal settings: a change that no recorded setting shows (hybrid search and a reranker are
        recorded since ADR-136, a reworded prompt since ADR-154) is marked once, and every later run belongs to its series, not to the one before it (ADR-133).
        """
        segments: list[list[ScoreEntry]] = []
        for entry in entries:
            if entry.new_baseline_reason is not None or not segments:
                segments.append([])
            segments[-1].append(entry)
        return segments

    @staticmethod
    def baseline_series(
        baseline: Baseline, entries: list[ScoreEntry]
    ) -> list[ScoreEntry]:
        """The entries of the series that run 0 was made in; empty when none of its source runs is in `entries`."""
        sources = {run.recorded_at for run in baseline.source_runs}
        for segment in ScoreRegression._segments(entries):
            if any(entry.recorded_at in sources for entry in segment):
                return segment
        return []

    @staticmethod
    def refused_ceiling(earlier: list[ScoreEntry], newest: ScoreEntry) -> int:
        """The most answers any earlier run of the same series refused: the runs since the last new-baseline entry.

        The chat is sampled, so a question it refused in one run can be answered in the next and refused again in the one after (3, 2, 3 in
        RAG-5.6). Only a count above everything seen so far means the chat got more cautious.
        """
        # The runs since the last new-baseline entry only: an older series measured something else.
        series = ScoreRegression._segments(earlier)[-1] if earlier else []
        return max(
            (
                entry.answers_refused
                for entry in series
                if not ScoreRegression._changes(
                    newest.settings, newest.dataset_sha256, entry
                )
            ),
            default=0,
        )

    @staticmethod
    def problems(
        previous: ScoreEntry, newest: ScoreEntry, *, refused_ceiling: int | None = None
    ) -> list[str]:
        """What is wrong with `newest` against `previous`, one line each; empty when nothing is.

        An entry with a new-baseline reason starts a new series and is not compared. Without one, other settings or another dataset are a
        problem of their own: the two numbers do not measure the same thing (P2), and passing them would hide a worse run.
        `refused_ceiling` is the most answers refused so far in the series; without it, the previous run's count.
        """
        if newest.new_baseline_reason is not None:
            return []
        changed = ScoreRegression._changes(
            previous.settings, previous.dataset_sha256, newest
        )
        if changed:
            return [
                f"not comparable, {', '.join(changed)} changed: mark the run as a new baseline (EVAL_NEW_BASELINE) if that is meant"
            ]
        found = ScoreRegression._worse(
            ScoreRegression._values(previous), ScoreRegression._values(newest)
        )
        # Refused answers are left out of the answer means, so refusing more could raise them.
        ceiling = max(previous.answers_refused, refused_ceiling or 0)
        if newest.answers_refused > ceiling:
            found.append(
                f"refused answers: {ceiling} -> {newest.answers_refused}, allowed rise 0"
            )
        return found

    @staticmethod
    def below_baseline(baseline: Baseline, entry: ScoreEntry) -> list[str]:
        """What is wrong with `entry` against run 0, one line each; empty when nothing is (the floor, ADR-133).

        Only a run that measured what run 0 measured is held to it. A run with a new-baseline reason, or with other settings or another
        dataset, is another series: a technique of Phase 6 is compared with run 0 by hand, not failed by it. The caller passes only the entries
        of run 0's series (`baseline_series`), so the runs after a marker are never asked.
        """
        if entry.new_baseline_reason is not None:
            return []
        if ScoreRegression._changes(baseline.settings, baseline.dataset_sha256, entry):
            return []
        found = ScoreRegression._worse(
            {**baseline.scores.model_dump(), "mean_score": baseline.mean_score},
            ScoreRegression._values(entry),
        )
        if entry.answers_refused > baseline.answers_refused:
            found.append(
                f"refused answers: {baseline.answers_refused} -> {entry.answers_refused}, allowed rise 0"
            )
        return found
