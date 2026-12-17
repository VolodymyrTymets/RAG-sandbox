"""Reading and writing the run 0 file (RAG-5.6, ADR-133)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from utils.eval.scores import score_entry

from app.schemas.eval.baseline import Baseline
from app.services.eval.baseline_builder import BaselineBuilder
from app.services.eval.baseline_file import BASELINE_PATH, BaselineError, BaselineFile


def a_baseline() -> Baseline:
    entries = [score_entry(faithfulness=f) for f in (0.90, 0.95, 0.91)]
    return BaselineBuilder.from_entries(entries, datetime(2026, 2, 1, tzinfo=UTC))


def test_a_written_baseline_loads_back_equal(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"

    BaselineFile.write(a_baseline(), path)

    assert BaselineFile.load(path) == a_baseline()
    assert path.read_text().endswith("}\n")


def test_writing_again_replaces_the_file(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    BaselineFile.write(a_baseline(), path)
    other = a_baseline().model_copy(update={"answers_refused": 9})

    BaselineFile.write(other, path)

    assert BaselineFile.load(path).answers_refused == 9


def test_a_failed_write_keeps_the_old_file_and_leaves_no_temporary(
    tmp_path: Path,
) -> None:
    path = tmp_path / "baseline.json"
    BaselineFile.write(a_baseline(), path)
    before = path.read_text()

    with pytest.raises(BaselineError, match="cannot write"):
        BaselineFile.write(a_baseline(), tmp_path / "missing-folder" / "baseline.json")

    assert path.read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["baseline.json"]


def test_a_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(BaselineError, match="cannot read the baseline"):
        BaselineFile.load(tmp_path / "baseline.json")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("not json", id="not json"),
        pytest.param("{}", id="nothing in it"),
    ],
)
def test_an_invalid_file_is_an_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "baseline.json"
    path.write_text(text)

    with pytest.raises(BaselineError, match="not a valid baseline"):
        BaselineFile.load(path)


def test_the_committed_baseline_renders_to_its_own_bytes() -> None:
    """AC1 of RAG-6.2.a: run 0 is frozen (P2); the new settings keys must not change its file."""
    committed = BASELINE_PATH.read_text()

    assert BaselineFile.render(BaselineFile.load()) == committed
