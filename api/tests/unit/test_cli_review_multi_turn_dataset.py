"""`python -m app.cli --review-multi-turn-dataset` (RAG-6.4): the sheet, the exit status, and every way it must refuse."""

import json
from pathlib import Path

import pytest
from utils.eval.reviewing import (
    EXCERPT,
    FILE_TEXT,
    corpus_with,
    multi_turn_case,
    multi_turn_dataset_of,
)

from app.cli import main, review_multi_turn_dataset
from app.config import Settings
from app.schemas.eval.multi_turn_dataset import MultiTurnCase


def run(corpus: Path, dataset_path: Path) -> int:
    return review_multi_turn_dataset.review_multi_turn_dataset(
        Settings(corpus_dir=corpus), dataset_path
    )


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    return corpus_with(tmp_path / "corpus", {"p.md": FILE_TEXT})


def saved(
    tmp_path: Path,
    corpus: Path,
    cases: list[MultiTurnCase],
    digest: str | None = None,
) -> Path:
    path = tmp_path / "mt.json"
    dataset = multi_turn_dataset_of(corpus, *cases, digest=digest)
    path.write_text(json.dumps(dataset.model_dump(mode="json")), encoding="utf-8")
    return path


def test_a_clean_dataset_prints_one_section_per_case_and_exits_zero(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = saved(tmp_path, corpus, [multi_turn_case(), multi_turn_case("m002")])

    status = run(corpus, path)

    out = capsys.readouterr().out
    assert status == 0
    assert [line for line in out.splitlines() if line.startswith("## ")] == [
        "## m001",
        "## m002",
    ]
    assert "History question: What is a module?" in out
    assert "Follow-up: Can Nest inject it into other classes?" in out
    assert f"> >>> {EXCERPT}" in out.splitlines()


def test_it_writes_nothing(tmp_path: Path, corpus: Path) -> None:
    path = saved(tmp_path, corpus, [multi_turn_case()])
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    content = path.read_bytes()

    run(corpus, path)

    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before
    assert path.read_bytes() == content


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        pytest.param(
            multi_turn_case(path="gone.md"),
            "the source file is not in the corpus",
            id="file",
        ),
        pytest.param(
            multi_turn_case(excerpt="x" * 90),
            "the excerpt is not in the source file",
            id="excerpt",
        ),
    ],
)
def test_a_source_that_cannot_be_found_is_printed_and_exits_one(
    tmp_path: Path,
    corpus: Path,
    capsys: pytest.CaptureFixture[str],
    case: MultiTurnCase,
    reason: str,
) -> None:
    status = run(corpus, saved(tmp_path, corpus, [case]))

    assert status == 1
    assert f"PROBLEM: {reason}" in capsys.readouterr().out


def test_a_changed_corpus_exits_one_with_the_warning_first(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = saved(tmp_path, corpus, [multi_turn_case()], digest="0" * 64)

    status = run(corpus, path)

    assert status == 1
    assert capsys.readouterr().out.splitlines()[0].startswith("WARNING:")


def test_a_missing_file_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = run(corpus, tmp_path / "none.json")

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_an_invalid_file_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "mt.json"
    path.write_text('{"meta": {}, "cases": []}', encoding="utf-8")

    status = run(corpus, path)

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_a_missing_corpus_folder_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = saved(tmp_path, corpus, [multi_turn_case()])

    status = run(tmp_path / "no-corpus", path)

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_main_runs_it_on_the_committed_file_with_the_corpus_folder(
    corpus: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CORPUS_DIR", str(corpus))

    status = main(["--review-multi-turn-dataset"])

    # The committed file points at the real corpus, so against this tiny one it reports problems: the point is that the
    # command is wired, reads the committed file and prints a sheet.
    assert status == 1
    assert capsys.readouterr().out.startswith("WARNING:")
