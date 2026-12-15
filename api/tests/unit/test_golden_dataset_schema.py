"""The golden dataset schema and its file (RAG-5.1, ADR-127)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.eval.golden_dataset import GoldenDataset
from app.services.eval.golden_dataset_file import (
    GoldenDatasetError,
    load_golden_dataset,
    render_golden_dataset,
    write_golden_dataset,
)

EXCERPT = "A guard is a class annotated with the @Injectable() decorator, which implements the CanActivate interface."


def answerable(case_id: str = "q001") -> dict[str, Any]:
    return {
        "id": case_id,
        "kind": "factual",
        "question": "What does a guard implement?",
        "answerable": True,
        "expected_answer": "The CanActivate interface.",
        "sources": [
            {"source_path": "guards.md", "headings": ["Guards"], "excerpt": EXCERPT}
        ],
    }


def not_answerable(case_id: str = "q002") -> dict[str, Any]:
    return {
        "id": case_id,
        "kind": "off-topic",
        "question": "What is the capital of Australia?",
        "answerable": False,
        "expected_answer": "not found in the docs",
        "sources": [],
    }


def dataset_of(*cases: dict[str, Any]) -> dict[str, Any]:
    return {
        "meta": {
            "chat_model": "qwen3:8b",
            "seed": 1,
            "prompt_version": "v1",
            "corpus_digest": "0" * 64,
            "reviewed": False,
        },
        "cases": list(cases),
    }


def test_a_valid_dataset_is_accepted() -> None:
    dataset = GoldenDataset.model_validate(dataset_of(answerable(), not_answerable()))

    assert [case.id for case in dataset.cases] == ["q001", "q002"]


def test_an_answerable_case_without_a_source_is_refused() -> None:
    case = answerable() | {"sources": []}

    with pytest.raises(ValidationError, match="needs 1 source"):
        GoldenDataset.model_validate(dataset_of(case))


def test_a_not_answerable_case_with_a_source_is_refused() -> None:
    case = not_answerable() | {"sources": answerable()["sources"]}

    with pytest.raises(ValidationError, match="needs 0 source"):
        GoldenDataset.model_validate(dataset_of(case))


def test_a_duplicate_id_is_refused() -> None:
    with pytest.raises(ValidationError, match="unique"):
        GoldenDataset.model_validate(dataset_of(answerable(), not_answerable("q001")))


@pytest.mark.parametrize("question", ["", "   "])
def test_an_empty_question_is_refused(question: str) -> None:
    with pytest.raises(ValidationError):
        GoldenDataset.model_validate(dataset_of(answerable() | {"question": question}))


def test_a_kind_that_contradicts_answerable_is_refused() -> None:
    with pytest.raises(ValidationError, match="cannot be of kind"):
        GoldenDataset.model_validate(dataset_of(answerable() | {"kind": "off-topic"}))


@pytest.mark.parametrize("excerpt", ["too short", "x" * 301, EXCERPT + "\nsecond line"])
def test_an_excerpt_must_be_one_line_of_80_to_300_characters(excerpt: str) -> None:
    source = answerable()["sources"][0] | {"excerpt": excerpt}

    with pytest.raises(ValidationError):
        GoldenDataset.model_validate(dataset_of(answerable() | {"sources": [source]}))


def test_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        GoldenDataset.model_validate(dataset_of(answerable() | {"extra": 1}))


def test_a_written_file_loads_back_equal(tmp_path: Path) -> None:
    dataset = GoldenDataset.model_validate(dataset_of(answerable(), not_answerable()))
    path = tmp_path / "eval" / "golden.json"

    write_golden_dataset(dataset, path)

    assert load_golden_dataset(path) == dataset
    assert path.read_text(encoding="utf-8") == render_golden_dataset(dataset)
    assert [entry.name for entry in path.parent.iterdir()] == ["golden.json"]


def test_a_missing_file_is_an_error_that_names_the_path(tmp_path: Path) -> None:
    with pytest.raises(GoldenDatasetError, match="cannot read"):
        load_golden_dataset(tmp_path / "none.json")


def test_an_invalid_file_error_does_not_quote_its_content(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text('{"meta": {}, "cases": [{"question": "SECRET QUESTION"}]}')

    with pytest.raises(GoldenDatasetError) as raised:
        load_golden_dataset(path)

    assert "SECRET QUESTION" not in str(raised.value)
