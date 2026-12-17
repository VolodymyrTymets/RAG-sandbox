"""The committed score history: the newest eval run is not worse than the one before, and no run of run 0's series is below run 0 (RAG-5.4.a, RAG-5.6, ADR-131, ADR-133).

It reads `eval/scores.json` and `eval/baseline.json` only, so CI fails on a worse run that someone committed without running the eval itself.
"""

from app.services.eval.baseline_file import BaselineFile
from app.services.eval.score_history_file import ScoreHistoryFile
from app.services.eval.score_regression import ScoreRegression


def test_the_newest_eval_run_is_not_worse_than_the_one_before() -> None:
    entries = ScoreHistoryFile.load().entries
    assert len(entries) >= 2, "there is no earlier run to compare the newest with"
    newest = entries[-1]

    problems = ScoreRegression.problems(
        entries[-2],
        newest,
        refused_ceiling=ScoreRegression.refused_ceiling(entries[:-1], newest),
    )

    assert problems == [], f"the run of {newest.commit} against {entries[-2].commit}"


def test_no_committed_run_of_the_series_of_run_0_is_below_run_0() -> None:
    baseline = BaselineFile.load()
    series = ScoreRegression.baseline_series(baseline, ScoreHistoryFile.load().entries)
    assert series, "the source runs of run 0 are not in scores.json"

    below = {
        f"{entry.recorded_at:%Y-%m-%d %H:%M} {entry.commit}": problems
        for entry in series
        if (problems := ScoreRegression.below_baseline(baseline, entry))
    }

    assert below == {}, "run 0 is the floor (ADR-133); see docs/RUNBOOK.md"
