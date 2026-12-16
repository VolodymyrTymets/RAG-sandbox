"""Whether an eval run is worse than the one before it. Task: RAG-5.4.a (ADR-131).

No file, database or model: two entries of the score history go in, what got worse comes out. A unit test runs it on the committed history,
so CI sees a worse run without running the eval.
"""

from typing import ClassVar

from app.schemas.eval.score_history import ScoreEntry


class ScoreRegression:
    # How far a score may drop. The search gives the same numbers on every run; the answers are sampled and judged by a local model,
    # and two runs of the same code were 0.0112 apart on faithfulness, so a strict "never lower" would fail on noise (ADR-131).
    ALLOWED_DROPS: ClassVar[dict[str, float]] = {
        "recall_at_5": 0.0,
        "mrr_at_5": 0.0,
        "precision_at_5": 0.0,
        "faithfulness": 0.03,
        "answer_relevancy": 0.03,
        "context_precision": 0.03,
        "mean_score": 0.01,
    }
    # A drop of exactly the allowed size passes, whatever the last bits of the float subtraction say.
    _FLOAT_SLACK = 1e-9

    @staticmethod
    def _values(entry: ScoreEntry) -> dict[str, float]:
        return {**entry.scores.model_dump(), "mean_score": entry.mean_score}

    @staticmethod
    def problems(previous: ScoreEntry, newest: ScoreEntry) -> list[str]:
        """What is wrong with `newest` against `previous`, one line each; empty when nothing is.

        An entry with a new-baseline reason starts a new series and is not compared. Without one, other settings or another dataset are a
        problem of their own: the two numbers do not measure the same thing (P2), and passing them would hide a worse run.
        """
        if newest.new_baseline_reason is not None:
            return []
        changed = [
            name
            for name, value in newest.settings.model_dump().items()
            if previous.settings.model_dump()[name] != value
        ]
        if newest.dataset_sha256 != previous.dataset_sha256:
            changed.append("dataset")
        if changed:
            return [
                f"not comparable, {', '.join(changed)} changed: mark the run as a new baseline (EVAL_NEW_BASELINE) if that is meant"
            ]
        before = ScoreRegression._values(previous)
        after = ScoreRegression._values(newest)
        found = [
            f"{name}: {before[name]:.4f} -> {after[name]:.4f}, allowed drop {allowed}"
            for name, allowed in ScoreRegression.ALLOWED_DROPS.items()
            if before[name] - after[name] > allowed + ScoreRegression._FLOAT_SLACK
        ]
        # Refused answers are left out of the answer means, so refusing more could raise them.
        if newest.answers_refused > previous.answers_refused:
            found.append(
                f"refused answers: {previous.answers_refused} -> {newest.answers_refused}, allowed rise 0"
            )
        return found
