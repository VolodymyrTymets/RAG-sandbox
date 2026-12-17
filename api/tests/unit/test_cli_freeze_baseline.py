"""`python -m app.cli --freeze-baseline` (RAG-5.6): the file, the exit status, and every way it must refuse."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from utils.eval.scores import score_entry

from app.cli import freeze_baseline, main
from app.schemas.eval.score_history import ScoreEntry, ScoreHistory
from app.services.eval.baseline_file import BaselineFile
from app.services.eval.score_history_file import ScoreHistoryFile

NOW = datetime(2026, 2, 1, tzinfo=UTC)


def history_of(folder: Path, *entries: ScoreEntry) -> Path:
    path = folder / "scores.json"
    path.write_text(ScoreHistoryFile.render(ScoreHistory(entries=list(entries))))
    return path


def runs(count: int = 3) -> list[ScoreEntry]:
    return [score_entry(faithfulness=0.90 + i / 100) for i in range(count)]


def test_the_last_three_runs_make_run_0_and_the_exit_status_is_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    older = score_entry(commit="old0000", faithfulness=0.5)
    history = history_of(tmp_path, older, *runs())
    out = tmp_path / "baseline.json"

    status = freeze_baseline.freeze_baseline(out, history, now=NOW)

    baseline = BaselineFile.load(out)
    assert status == 0
    assert baseline.frozen_at == NOW
    assert [run.commit for run in baseline.source_runs] == ["abc1234"] * 3
    assert baseline.low.faithfulness == 0.90
    assert "mean score" in capsys.readouterr().out


def test_an_existing_file_is_not_replaced_without_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    history = history_of(tmp_path, *runs())
    out = tmp_path / "baseline.json"
    out.write_text("keep me")

    status = freeze_baseline.freeze_baseline(out, history, now=NOW)

    assert status == 1
    assert out.read_text() == "keep me"
    assert "pass --force" in capsys.readouterr().err


def test_force_replaces_the_file(tmp_path: Path) -> None:
    history = history_of(tmp_path, *runs())
    out = tmp_path / "baseline.json"
    out.write_text("old")

    status = freeze_baseline.freeze_baseline(out, history, force=True, now=NOW)

    assert status == 0
    assert BaselineFile.load(out).source_runs


def test_too_few_runs_exit_one_with_one_line_and_write_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    history = history_of(tmp_path, *runs(2))
    out = tmp_path / "baseline.json"

    status = freeze_baseline.freeze_baseline(out, history, now=NOW)

    assert status == 1
    assert not out.exists()
    assert capsys.readouterr().err.count("\n") == 1


def test_a_missing_history_exits_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = freeze_baseline.freeze_baseline(
        tmp_path / "baseline.json", tmp_path / "none.json", now=NOW
    )

    assert status == 1
    assert "cannot read the score history" in capsys.readouterr().err


def test_force_gets_past_the_parser_with_freeze_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bool] = []

    def fake(*, force: bool = False) -> int:
        seen.append(force)
        return 0

    monkeypatch.setattr(freeze_baseline, "freeze_baseline", fake)

    assert main(["--freeze-baseline", "--force"]) == 0
    assert seen == [True]


def test_force_is_refused_with_another_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["--review-golden-dataset", "--force"])

    assert stopped.value.code == 2
    assert "--force only goes with" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "message"),
    [
        pytest.param(["--out", "x.json"], "--out and --seed only go with", id="--out"),
        pytest.param(["--seed", "1"], "--out and --seed only go with", id="--seed"),
        pytest.param(["--check"], "--check only goes with", id="--check"),
    ],
)
def test_options_of_other_commands_are_refused_with_freeze_baseline(
    options: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["--freeze-baseline", *options])

    assert stopped.value.code == 2
    assert message in capsys.readouterr().err
