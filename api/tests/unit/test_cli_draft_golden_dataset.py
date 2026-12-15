"""`python -m app.cli --draft-golden-dataset` (RAG-5.1): exit status, the file, and every way it must refuse."""

from pathlib import Path

import pytest
from utils.eval.drafting import (
    GOOD_QUESTION,
    REFUSED,
    FakeModel,
    corpus_of,
    good_provider,
    provider_of,
)

from app.cli import draft_golden_dataset, main
from app.cli.draft_golden_dataset import ModelProvider
from app.config import Settings
from app.services.eval.golden_dataset_file import GoldenDatasetFile


def run(
    tmp_path: Path,
    corpus: Path,
    provider: ModelProvider,
    *,
    out: Path | None = None,
    force: bool = False,
    count: int = 2,
) -> int:
    return draft_golden_dataset.draft_golden_dataset(
        Settings(corpus_dir=corpus),
        out or tmp_path / "out" / "golden.json",
        7,
        force=force,
        count=count,
        model_factory=lambda _settings: provider,
    )


@pytest.fixture(autouse=True)
def tracing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LANGSMITH_TRACING",
        "LANGSMITH_TRACING_V2",
        "LANGCHAIN_TRACING",
        "LANGCHAIN_TRACING_V2",
    ):
        monkeypatch.delenv(name, raising=False)


def test_it_writes_the_file_prints_the_counts_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out" / "golden.json"

    status = run(tmp_path, _corpus(tmp_path, 3), good_provider(), out=out)

    captured = capsys.readouterr()
    assert (status, captured.err) == (0, "")
    assert captured.out == f"drafted 2 answerable and 6 not-answerable cases to {out}\n"
    dataset = GoldenDatasetFile.load(out)
    assert (dataset.meta.seed, dataset.meta.reviewed, dataset.meta.chat_model) == (
        7,
        False,
        "qwen3:8b",
    )
    assert len(dataset.meta.corpus_digest) == 64
    assert [c.id for c in dataset.cases] == [f"q00{n}" for n in range(1, 9)]
    paths = {c.sources[0].source_path for c in dataset.cases if c.answerable}
    assert len(paths) == 2 and paths <= {"doc0.md", "doc1.md", "doc2.md"}


def _corpus(tmp_path: Path, count: int) -> Path:
    folder = tmp_path / "corpus"
    folder.mkdir(exist_ok=True)
    return corpus_of(folder, count)


def test_an_existing_file_is_refused_and_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "golden.json"
    out.write_text("keep me")

    status = run(tmp_path, _corpus(tmp_path, 3), good_provider(), out=out)

    assert (status, out.read_text()) == (1, "keep me")
    assert "--force" in capsys.readouterr().err


def test_force_replaces_an_existing_file(tmp_path: Path) -> None:
    out = tmp_path / "golden.json"
    out.write_text("old")

    status = run(tmp_path, _corpus(tmp_path, 3), good_provider(), out=out, force=True)

    assert status == 0
    assert len(GoldenDatasetFile.load(out).cases) == 8


def test_a_model_that_is_down_is_one_stderr_line_and_no_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "golden.json"

    status = run(
        tmp_path,
        _corpus(tmp_path, 3),
        provider_of(FakeModel([REFUSED]), FakeModel([REFUSED])),
        out=out,
    )

    err = capsys.readouterr().err
    assert (status, out.exists(), len(err.splitlines())) == (1, False, 1)
    assert "Ollama" in err


def test_three_bad_replies_are_exit_one_and_no_file(tmp_path: Path) -> None:
    out = tmp_path / "golden.json"
    bad = FakeModel([{"question": "", "answer": "", "kind": "factual"}])

    status = run(
        tmp_path,
        _corpus(tmp_path, 3),
        provider_of(bad, FakeModel([GOOD_QUESTION])),
        out=out,
    )

    assert (status, out.exists(), list(tmp_path.glob("*.tmp"))) == (1, False, [])


def test_a_missing_corpus_is_one_stderr_line_and_no_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "golden.json"

    status = run(tmp_path, tmp_path / "nothing", good_provider(), out=out)

    err = capsys.readouterr().err
    assert (status, out.exists(), len(err.splitlines())) == (1, False, 1)
    assert "fetch-corpus.sh" in err


def test_too_few_eligible_files_is_exit_one(tmp_path: Path) -> None:
    assert run(tmp_path, _corpus(tmp_path, 1), good_provider(), count=2) == 1


def test_cloud_tracing_stops_it_before_the_model_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    out = tmp_path / "golden.json"
    built: list[Settings] = []

    def factory(settings: Settings) -> ModelProvider:
        built.append(settings)
        return good_provider()

    status = draft_golden_dataset.draft_golden_dataset(
        Settings(corpus_dir=_corpus(tmp_path, 3)),
        out,
        7,
        count=2,
        model_factory=factory,
    )

    assert (status, built, out.exists()) == (1, [], False)
    assert "LANGSMITH_TRACING" in capsys.readouterr().err


def test_main_passes_the_flags_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CORPUS_DIR", str(_corpus(tmp_path, 40)))
    out = tmp_path / "golden.json"

    status = main(
        ["--draft-golden-dataset", "--out", str(out), "--seed", "3"],
        models_factory=lambda _settings: good_provider(),
    )

    dataset = GoldenDatasetFile.load(out)
    assert (status, dataset.meta.seed, len(dataset.cases)) == (0, 3, 46)


def test_check_does_not_go_with_drafting() -> None:
    with pytest.raises(SystemExit):
        main(["--draft-golden-dataset", "--check"])


@pytest.mark.parametrize("flag", [["--out", "x.json"], ["--seed", "1"], ["--force"]])
def test_the_drafting_flags_are_refused_with_another_command(flag: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--export-openapi", *flag])
