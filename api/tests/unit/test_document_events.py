"""The shape of the `document.added` event (RAG-3.2). No Kafka."""

import json

import pytest
from pydantic import ValidationError

from app.schemas.embedding.document_events import DocumentAdded

HASH = "a" * 64


def test_an_event_round_trips_through_json() -> None:
    # Arrange
    event = DocumentAdded(
        source_path="fundamentals/custom providers.md", content_hash=HASH
    )

    # Act
    decoded = DocumentAdded.model_validate_json(event.model_dump_json())

    # Assert
    assert decoded == event
    assert json.loads(event.model_dump_json()) == {
        "source_path": "fundamentals/custom providers.md",
        "content_hash": HASH,
    }


@pytest.mark.parametrize(
    "source_path",
    ["", "/etc/passwd", "../outside.md", "a/../../b.md", "windows\\path.md"],
    ids=["empty", "absolute", "parent", "nested parent", "backslash"],
)
def test_a_source_path_that_is_not_relative_posix_is_refused(source_path: str) -> None:
    with pytest.raises(ValidationError, match="source_path"):
        DocumentAdded(source_path=source_path, content_hash=HASH)


@pytest.mark.parametrize(
    "content_hash",
    ["", "abc", "A" * 64, "g" * 64, "a" * 63, "a" * 65],
    ids=["empty", "short", "upper case", "not hex", "63", "65"],
)
def test_a_hash_that_is_not_lower_case_sha256_hex_is_refused(content_hash: str) -> None:
    with pytest.raises(ValidationError, match="content_hash"):
        DocumentAdded(source_path="first-steps.md", content_hash=content_hash)


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError, match="extra"):
        DocumentAdded.model_validate(
            {"source_path": "first-steps.md", "content_hash": HASH, "bytes": "x"}
        )


FILE_ID = "0b5f3a52-6a62-4a3e-9d3c-5c1a0a9a4f10"


def test_an_upload_event_carries_its_file_id_and_round_trips() -> None:
    event = DocumentAdded(
        source_path="uploads/notes.md", content_hash=HASH, file_id=FILE_ID
    )

    decoded = DocumentAdded.model_validate_json(event.model_dump_json())

    assert decoded == event
    assert json.loads(event.model_dump_json())["file_id"] == FILE_ID


@pytest.mark.parametrize(
    ("source_path", "file_id"),
    [("uploads/notes.md", None), ("first-steps.md", FILE_ID)],
    ids=["upload without file_id", "corpus with file_id"],
)
def test_a_file_id_goes_with_an_uploads_path_and_only_with_it(
    source_path: str, file_id: str | None
) -> None:
    with pytest.raises(ValidationError, match="file_id"):
        DocumentAdded(source_path=source_path, content_hash=HASH, file_id=file_id)


def test_a_file_id_that_is_not_a_uuid_is_refused() -> None:
    with pytest.raises(ValidationError, match="file_id"):
        DocumentAdded(
            source_path="uploads/notes.md", content_hash=HASH, file_id="not-a-uuid"
        )
