"""The multi-turn dataset schema and its file. Task: RAG-6.4 (ADR-139)."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.eval.multi_turn_dataset import MAX_HISTORY_TURNS, MultiTurnDataset
from app.services.eval.multi_turn_dataset_file import (
    MULTI_TURN_DATASET_PATH,
    MultiTurnDatasetError,
    MultiTurnDatasetFile,
)

EXCERPT = "A provider is a class that Nest can inject as a dependency into other classes of the application."
DIGEST = "a" * 64


def case(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "m001",
        "history": [
            {"question": "What is a module?", "answer": "A module groups providers."}
        ],
        "question": "Can Nest inject it into other classes?",
        "expected_answer": "Yes.",
        "sources": [
            {"source_path": "p.md", "headings": ["Providers"], "excerpt": EXCERPT}
        ],
    }
    return base | changes


def dataset(*cases: dict[str, Any], **meta: Any) -> dict[str, Any]:
    return {
        "meta": {"corpus_digest": DIGEST, "reviewed": False} | meta,
        "cases": list(cases or (case(),)),
    }


def test_a_valid_dataset_parses() -> None:
    parsed = MultiTurnDataset.model_validate(dataset(case(), case(id="m002")))

    assert [item.id for item in parsed.cases] == ["m001", "m002"]
    assert parsed.cases[0].history[0].question == "What is a module?"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(case(extra=1), id="unknown key"),
        pytest.param(case(history=[]), id="empty history"),
        pytest.param(
            case(history=[{"question": "q", "answer": "a"}] * (MAX_HISTORY_TURNS + 1)),
            id="history over the limit",
        ),
        pytest.param(case(sources=[]), id="no source"),
        pytest.param(case(sources=case()["sources"] * 2), id="two sources"),
        pytest.param(case(id="q001"), id="id of the golden dataset"),
        pytest.param(case(question="   "), id="blank question"),
        pytest.param(case(history=[{"question": "q"}]), id="turn without an answer"),
    ],
)
def test_a_bad_case_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        MultiTurnDataset.model_validate(dataset(bad))


def test_a_short_excerpt_is_refused() -> None:
    short = case(
        sources=[{"source_path": "p.md", "headings": [], "excerpt": "too short"}]
    )

    with pytest.raises(ValidationError):
        MultiTurnDataset.model_validate(dataset(short))


def test_two_cases_with_one_id_are_refused() -> None:
    with pytest.raises(ValidationError, match="unique"):
        MultiTurnDataset.model_validate(dataset(case(), case()))


def test_a_file_without_a_case_is_refused() -> None:
    with pytest.raises(ValidationError):
        MultiTurnDataset.model_validate({"meta": dataset()["meta"], "cases": []})


def test_the_file_is_read(tmp_path: Path) -> None:
    path = tmp_path / "mt.json"
    path.write_text(json.dumps(dataset()), encoding="utf-8")

    assert MultiTurnDatasetFile.load(path).cases[0].id == "m001"


def test_a_missing_file_is_an_error_that_names_the_path(tmp_path: Path) -> None:
    with pytest.raises(MultiTurnDatasetError, match="none.json"):
        MultiTurnDatasetFile.load(tmp_path / "none.json")


def test_an_invalid_file_is_an_error_without_its_text(tmp_path: Path) -> None:
    path = tmp_path / "mt.json"
    path.write_text(json.dumps(dataset(case(question=" "))), encoding="utf-8")

    with pytest.raises(MultiTurnDatasetError) as raised:
        MultiTurnDatasetFile.load(path)

    assert "Can Nest inject" not in str(raised.value)


def test_the_committed_file_parses_and_holds_twelve_cases_with_a_history_each() -> None:
    parsed = MultiTurnDatasetFile.load(MULTI_TURN_DATASET_PATH)

    assert len(parsed.cases) == 12
    assert all(item.history for item in parsed.cases)
    assert [item.id for item in parsed.cases] == [f"m{n:03d}" for n in range(1, 13)]
