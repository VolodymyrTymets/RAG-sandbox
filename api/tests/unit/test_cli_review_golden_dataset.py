"""`python -m app.cli --review-golden-dataset` (RAG-5.2): the sheet, the exit status, and every way it must refuse."""

from pathlib import Path
from typing import NoReturn

import pytest
from utils.eval.reviewing import (
    EXCERPT,
    FILE_TEXT,
    answerable,
    corpus_with,
    dataset_of,
    off_topic,
)

from app.cli import main, review_golden_dataset
from app.config import Settings
from app.services.eval.golden_dataset_file import GoldenDatasetFile


def run(corpus: Path, dataset_path: Path) -> int:
    return review_golden_dataset.review_golden_dataset(
        Settings(corpus_dir=corpus), dataset_path
    )


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    return corpus_with(tmp_path / "corpus", {"p.md": FILE_TEXT})


def test_a_clean_dataset_prints_one_section_per_case_and_exits_zero(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "golden.json"
    GoldenDatasetFile.write(dataset_of(corpus, answerable(), off_topic()), path)

    status = run(corpus, path)

    out = capsys.readouterr().out
    assert status == 0
    assert [line for line in out.splitlines() if line.startswith("## ")] == [
        "## q001 · concept",
        "## q002 · off-topic",
    ]
    assert f"> >>> {EXCERPT}" in out.splitlines()


def test_it_writes_nothing(tmp_path: Path, corpus: Path) -> None:
    path = tmp_path / "golden.json"
    GoldenDatasetFile.write(dataset_of(corpus, answerable()), path)
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    content = path.read_bytes()

    run(corpus, path)

    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before
    assert path.read_bytes() == content


def test_a_problem_case_is_printed_and_exits_one(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "golden.json"
    GoldenDatasetFile.write(dataset_of(corpus, answerable(path="gone.md")), path)

    status = run(corpus, path)

    out = capsys.readouterr().out
    assert status == 1
    assert "PROBLEM: the source file is not in the corpus" in out


def test_a_changed_corpus_exits_one_with_the_warning_first(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "golden.json"
    GoldenDatasetFile.write(dataset_of(corpus, answerable(), digest="0" * 64), path)

    status = run(corpus, path)

    assert status == 1
    assert capsys.readouterr().out.splitlines()[0].startswith("WARNING:")


def test_a_missing_dataset_file_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = run(corpus, tmp_path / "none.json")

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_an_invalid_dataset_file_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "golden.json"
    path.write_text('{"meta": {}, "cases": []}', encoding="utf-8")

    status = run(corpus, path)

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_a_missing_corpus_folder_is_one_stderr_line_and_empty_stdout(
    tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "golden.json"
    GoldenDatasetFile.write(dataset_of(corpus, answerable()), path)

    status = run(tmp_path / "no-corpus", path)

    captured = capsys.readouterr()
    assert (status, captured.out) == (1, "")
    assert len(captured.err.splitlines()) == 1


def test_main_runs_it_on_the_committed_dataset_with_the_corpus_folder(
    corpus: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CORPUS_DIR", str(corpus))

    status = main(["--review-golden-dataset"])

    # The committed draft points at the real corpus, so against this tiny one it reports problems: the point is that the
    # command is wired, reads the committed file and prints a sheet.
    assert status == 1
    assert capsys.readouterr().out.startswith("WARNING:")


def test_reviewing_builds_no_model_embedding_bus_or_consumer(
    corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_settings: Settings) -> NoReturn:
        raise AssertionError("the review must not build a client")

    monkeypatch.setenv("CORPUS_DIR", str(corpus))

    # The committed draft does not match this tiny corpus, so the status is 1: what matters is that no factory was called.
    status = main(
        ["--review-golden-dataset"],
        bus_factory=boom,
        consumer_factory=boom,
        store_factory=boom,
        embeddings_factory=boom,
        models_factory=boom,
    )

    assert status == 1


def test_check_does_not_go_with_reviewing() -> None:
    with pytest.raises(SystemExit):
        main(["--review-golden-dataset", "--check"])


@pytest.mark.parametrize("flag", [["--out", "x.json"], ["--seed", "1"], ["--force"]])
def test_the_drafting_flags_are_refused_with_reviewing(flag: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--review-golden-dataset", *flag])


def test_it_is_exclusive_with_the_other_commands() -> None:
    with pytest.raises(SystemExit):
        main(["--review-golden-dataset", "--draft-golden-dataset"])
