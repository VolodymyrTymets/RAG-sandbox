"""The event published for each file of the corpus. Task: RAG-3.2 (ADR-115).

It is a contract with the consumer (3.3) and with the admin upload (7.1), so a change here is a change for both.
"""

from pathlib import PurePosixPath
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

# sha256 as lower-case hex: 64 characters.
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
# A `File.id`: a lower-case uuid4 string (`app.core.db.new_id`).
FileId = Annotated[
    str,
    Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
]
# The source path of an admin upload (RAG-7.1, ADR-152): never a corpus file.
UPLOAD_PREFIX = "uploads/"
# The `File.mime_type` of an upload: how a row of an upload is told from an image of the same name (ADR-152).
UPLOAD_MIME_TYPE = "text/markdown"


class DocumentAdded(BaseModel):
    """`document.added`: one Markdown file is ready to be ingested."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Relative to the corpus folder, `/` separated: the value `documents.source_path` holds (ADR-112).
    source_path: Annotated[str, Field(min_length=1)]
    content_hash: Sha256Hex
    # RAG-7.1 (ADR-152): set for an admin upload, whose bytes the consumer reads from the `File` row instead of the corpus
    # folder. Left out of the JSON when empty, so a corpus event keeps its bytes and an `ingest` image that is not rebuilt
    # still reads it.
    file_id: FileId | None = None

    @model_serializer(mode="wrap")
    def _omit_empty_file_id(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if data.get("file_id") is None:
            data.pop("file_id", None)
        return data

    @model_validator(mode="after")
    def _uploads_and_file_id_go_together(self) -> DocumentAdded:
        # A corpus event must not name a path the upload owns, and an upload has no corpus file to read.
        if self.source_path.startswith(UPLOAD_PREFIX) != (self.file_id is not None):
            raise ValueError(
                f"a file_id goes with a source_path under {UPLOAD_PREFIX}, and only with it"
            )
        return self

    @field_validator("source_path")
    @classmethod
    def _require_relative_posix_path(cls, value: str) -> str:
        # The message does not echo the path back: it is only a name, but a reader needs the rule, not the value.
        path = PurePosixPath(value)
        if "\\" in value or path.is_absolute() or ".." in path.parts:
            raise ValueError(
                "source_path must be relative, use '/' and not contain '..'"
            )
        return value
