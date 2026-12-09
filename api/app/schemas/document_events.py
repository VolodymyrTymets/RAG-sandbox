"""The event published for each file of the corpus. Task: RAG-3.2 (ADR-115).

It is a contract with the consumer (3.3) and with the admin upload (7.1), so a change here is a change for both.
"""

from pathlib import PurePosixPath
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

# sha256 as lower-case hex: 64 characters.
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class DocumentAdded(BaseModel):
    """`document.added`: one Markdown file is ready to be ingested."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Relative to the corpus folder, `/` separated: the value `documents.source_path` holds (ADR-112).
    source_path: Annotated[str, Field(min_length=1)]
    content_hash: Sha256Hex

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
