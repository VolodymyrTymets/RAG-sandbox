"""`python -m app.cli --freeze-baseline` (RAG-5.6, ADR-133): makes run 0 from the last three runs of the score history."""

import sys
from datetime import UTC, datetime
from pathlib import Path

from app.schemas.eval.baseline import MIN_SOURCE_RUNS
from app.services.eval.baseline_builder import BaselineBuilder, BaselineBuildError
from app.services.eval.baseline_file import BASELINE_PATH, BaselineError, BaselineFile
from app.services.eval.score_history_file import (
    SCORE_HISTORY_PATH,
    ScoreHistoryError,
    ScoreHistoryFile,
)


def freeze_baseline(
    out: Path = BASELINE_PATH,
    history: Path = SCORE_HISTORY_PATH,
    *,
    force: bool = False,
    now: datetime | None = None,
) -> int:
    """Writes `out` from the last runs of `history`. Returns the exit status; an error is one line on stderr, and the file is untouched."""
    if out.exists() and not force:
        # Run 0 is the fixed point of every comparison (P2): it is replaced on purpose only.
        sys.stderr.write(f"{out} exists: pass --force to replace it\n")
        return 1
    try:
        entries = ScoreHistoryFile.load(history).entries[-MIN_SOURCE_RUNS:]
        baseline = BaselineBuilder.from_entries(entries, now or datetime.now(UTC))
        BaselineFile.write(baseline, out)
    except (ScoreHistoryError, BaselineBuildError, BaselineError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(
        f"run 0 written to {out}: mean score {baseline.mean_score:.4f} from {len(baseline.source_runs)} runs on {baseline.source_runs[0].commit}\n"
    )
    return 0
