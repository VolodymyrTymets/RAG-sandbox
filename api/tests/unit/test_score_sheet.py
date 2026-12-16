"""The entry an eval run leaves in the score history (RAG-5.4.a, ADR-131), with hand-built reports and a fake git."""

import subprocess
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from utils.eval.score_sheet import ScoreSheet, current_commit, read_code_changes
from utils.eval.scores import SETTINGS

from app.schemas.eval.golden_dataset import GoldenCase
from app.schemas.eval.score_history import ScoreEntry
from app.services.eval.answer_scorer import (
    Answer,
    AnswerMarks,
    AnswerReport,
    AnswerScore,
)
from app.services.eval.retrieval_scorer import CaseScore, RetrievalReport

CASE = GoldenCase(
    id="q001",
    kind="off-topic",
    question="a question",
    answerable=False,
    expected_answer="an answer",
    sources=[],
)
SEARCH = RetrievalReport(k=5, scores=(CaseScore(CASE, 2, 1),), left_out=0)


def answers(marks: AnswerMarks) -> AnswerReport:
    judged = AnswerScore(CASE, Answer("text", ("chunk",), refused=False), marks)
    refused = AnswerScore(CASE, Answer("no", (), refused=True), None)
    return AnswerReport((judged, refused), left_out=0)


def entry_of(sheet: ScoreSheet, reason: str | None = None) -> ScoreEntry:
    return sheet.entry(
        commit="abc",
        recorded_at=datetime(2026, 1, 1, tzinfo=UTC),
        dataset_sha256="b" * 64,
        new_baseline_reason=reason,
    )


def test_both_reports_make_one_entry() -> None:
    sheet = ScoreSheet()
    sheet.answers_done(answers(AnswerMarks(0.9, 0.8, 0.7)))
    sheet.search_done(SEARCH, SETTINGS)

    entry = entry_of(sheet, "chunk size 500")

    assert (
        list(entry.scores.model_dump().values()),
        entry.mean_score,
        entry.answers_judged,
        entry.answers_refused,
        entry.new_baseline_reason,
    ) == ([1.0, 0.5, 0.2, 0.9, 0.8, 0.7], 0.6833, 1, 1, "chunk size 500")


@pytest.mark.parametrize(
    ("fill", "why"),
    [
        pytest.param(
            lambda sheet: sheet.search_done(SEARCH, SETTINGS),
            "the answer test did not run",
            id="the search alone",
        ),
        pytest.param(
            lambda sheet: sheet.answers_done(answers(AnswerMarks(0.9, 0.8, 0.7))),
            "the search test did not run",
            id="the answers alone",
        ),
        pytest.param(
            lambda sheet: (
                sheet.search_done(SEARCH, SETTINGS),
                sheet.answers_done(answers(AnswerMarks(None, 0.8, 0.7))),
            ),
            "no answer got a mark for faithfulness",
            id="a metric with no mark",
        ),
    ],
)
def test_an_incomplete_run_has_no_entry(
    fill: Callable[[ScoreSheet], object], why: str
) -> None:
    sheet = ScoreSheet()
    fill(sheet)

    assert why in (sheet.missing() or "")
    with pytest.raises(ValueError, match=why):
        entry_of(sheet)


def test_a_run_with_a_failed_test_is_not_written() -> None:
    sheet = ScoreSheet()
    sheet.answers_done(answers(AnswerMarks(0.9, 0.8, 0.7)))
    sheet.search_done(SEARCH, SETTINGS)

    assert sheet.missing(failed_tests=1) == "1 test(s) of this run failed"


def test_the_dirty_check_covers_what_can_move_a_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="")

    monkeypatch.setattr(subprocess, "run", run)

    read_code_changes()

    assert asked[0][asked[0].index("--") + 1 :] == [
        ":/api/app",
        ":/api/tests",
        ":/api/migrations",
        ":/api/pyproject.toml",
        ":/api/uv.lock",
    ]


@pytest.mark.parametrize(
    ("status", "commit"),
    [
        pytest.param("", "abc1234", id="clean"),
        pytest.param(" M api/app/config.py\n", "abc1234-dirty", id="changed code"),
    ],
)
def test_the_commit_says_when_the_code_was_changed(status: str, commit: str) -> None:
    assert current_commit(lambda: "abc1234\n", lambda: status) == commit
