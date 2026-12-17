import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from utils.eval.scores import score_entry

from app.schemas.eval.score_history import ScoreEntry, ScoreHistory
from app.services.eval.score_history_file import (
    SCORE_HISTORY_PATH,
    ScoreHistoryError,
    ScoreHistoryFile,
)


def history_file(folder: Path, *entries: ScoreEntry) -> Path:
    path = folder / "scores.json"
    path.write_text(ScoreHistoryFile.render(ScoreHistory(entries=list(entries))))
    return path


def test_an_appended_entry_is_the_last_one_and_the_earlier_one_is_kept(
    tmp_path: Path,
) -> None:
    first = score_entry(commit="aaa")
    second = score_entry(commit="bbb", recorded_at=datetime(2026, 1, 2, tzinfo=UTC))
    path = history_file(tmp_path, first)

    ScoreHistoryFile.append(second, path)

    assert ScoreHistoryFile.load(path).entries == [first, second]


def test_scores_are_stored_with_four_decimals() -> None:
    assert score_entry(faithfulness=0.912345678).scores.faithfulness == 0.9123


def test_a_missing_file_is_an_error_and_is_not_started(tmp_path: Path) -> None:
    path = tmp_path / "scores.json"

    with pytest.raises(ScoreHistoryError, match="cannot read"):
        ScoreHistoryFile.append(score_entry(), path)

    assert not path.exists()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("not json", id="not json"),
        pytest.param('{"entries": [{}]}', id="an entry with nothing in it"),
    ],
)
def test_an_invalid_file_is_an_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "scores.json"
    path.write_text(text)

    with pytest.raises(ScoreHistoryError, match="not a valid score history"):
        ScoreHistoryFile.load(path)


def test_a_mean_that_is_not_the_average_is_refused(tmp_path: Path) -> None:
    entry = score_entry()
    path = history_file(tmp_path, entry)
    path.write_text(
        path.read_text().replace(
            f'"mean_score": {entry.mean_score}', '"mean_score": 0.99'
        )
    )

    with pytest.raises(ScoreHistoryError, match="not a valid score history"):
        ScoreHistoryFile.load(path)


def test_a_failed_write_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = history_file(tmp_path, score_entry())
    before = path.read_text()

    def fail(source: object, target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    monkeypatch.setattr(Path, "replace", fail)

    with pytest.raises(OSError, match="disk full"):
        ScoreHistoryFile.append(score_entry(commit="bbb"), path)

    assert (path.read_text(), list(tmp_path.glob(".*.tmp"))) == (before, [])


def test_the_committed_history_renders_to_its_own_bytes() -> None:
    """AC1 of RAG-6.2.a: the new settings keys must not rewrite the history that run 0 sits in (P2)."""
    committed = SCORE_HISTORY_PATH.read_text()

    assert ScoreHistoryFile.render(ScoreHistoryFile.load()) == committed
