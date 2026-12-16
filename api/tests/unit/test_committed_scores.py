"""The committed score history: the newest eval run is not worse than the one before (RAG-5.4.a, ADR-131).

It reads `eval/scores.json` only, so CI fails on a worse run that someone committed without running the eval itself.
"""

from app.services.eval.score_history_file import ScoreHistoryFile
from app.services.eval.score_regression import ScoreRegression


def test_the_newest_eval_run_is_not_worse_than_the_one_before() -> None:
    entries = ScoreHistoryFile.load().entries
    assert len(entries) >= 2, "there is no earlier run to compare the newest with"

    problems = ScoreRegression.problems(entries[-2], entries[-1])

    assert problems == [], (
        f"the run of {entries[-1].commit} against {entries[-2].commit}"
    )
