"""Collects what the two eval tests measured into one entry of the score history. Task: RAG-5.4.a (ADR-131).

Each test hands over its report only after its own assertions, so an entry exists only for a run in which both passed. It does not write:
the session fixture of `tests/eval/conftest.py` does.
"""

import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app.schemas.eval.score_history import RunSettings, ScoreEntry, Scores
from app.services.eval.answer_scorer import METRICS, AnswerReport
from app.services.eval.retrieval_scorer import RetrievalReport

API_ROOT = Path(__file__).resolve().parents[3]


# Both commands are constants, nothing from outside goes into them. `cwd` because a test body runs in a temporary directory
# (tests/conftest.py); a failing git raises, never "no commit".
def read_head() -> str:
    return subprocess.run(
        ["/usr/bin/env", "git", "rev-parse", "--short", "HEAD"],
        cwd=API_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def read_code_changes() -> str:
    """The uncommitted changes that can move a score. The paths are anchored at the repository root, because git runs in `api/`."""
    return subprocess.run(
        [
            "/usr/bin/env",
            "git",
            "status",
            "--porcelain",
            "--",
            ":/api/app",
            ":/api/tests",
            ":/api/migrations",
            ":/api/pyproject.toml",
            ":/api/uv.lock",
        ],
        cwd=API_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def current_commit(
    head: Callable[[], str] = read_head,
    changes: Callable[[], str] = read_code_changes,
) -> str:
    commit = head().strip()
    return f"{commit}-dirty" if changes().strip() else commit


class ScoreSheet:
    def __init__(self) -> None:
        self._search: tuple[RetrievalReport, RunSettings] | None = None
        self._answers: AnswerReport | None = None

    def search_done(self, report: RetrievalReport, settings: RunSettings) -> None:
        self._search = (report, settings)

    def answers_done(self, report: AnswerReport) -> None:
        self._answers = report

    def missing(self, failed_tests: int = 0) -> str | None:
        """Why there is no entry, or None when there is one. `failed_tests` is what pytest counted, fixture errors included."""
        if failed_tests:
            return f"{failed_tests} test(s) of this run failed"
        if self._search is None:
            return "the search test did not run or did not pass"
        if self._answers is None:
            return "the answer test did not run or did not pass"
        unmarked = [name for name in METRICS if self._answers.mean(name) is None]
        if unmarked:
            return f"no answer got a mark for {', '.join(unmarked)}"
        return None

    def entry(
        self,
        *,
        commit: str,
        recorded_at: datetime,
        dataset_sha256: str,
        new_baseline_reason: str | None,
    ) -> ScoreEntry:
        missing = self.missing()
        if missing is not None or self._search is None or self._answers is None:
            raise ValueError(f"there is no entry: {missing}")
        search, settings = self._search
        scores = Scores.model_validate(
            {
                "recall_at_5": search.recall,
                "mrr_at_5": search.mrr,
                "precision_at_5": search.precision,
                **{name: self._answers.mean(name) for name in METRICS},
            }
        )
        return ScoreEntry(
            recorded_at=recorded_at,
            commit=commit,
            dataset_sha256=dataset_sha256,
            settings=settings,
            scores=scores,
            mean_score=scores.mean(),
            answers_judged=len(self._answers.judged),
            answers_refused=len(self._answers.refused),
            new_baseline_reason=new_baseline_reason,
        )
