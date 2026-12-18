"""What every part of the retrieval hands to the next. Task: RAG-6.4.0 (moved from `retrieval.py`; RAG-4.2, ADR-117)."""

from dataclasses import dataclass
from typing import Any, Self

from sqlalchemy import Row

# One row of the chunk queries: id, content, metadata, source path, cosine distance.
ChunkRow = tuple[str, str, dict[str, Any], str, float]


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk as the prompt needs it: where it came from and its text. Plain data, so no session outlives the search."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    content: str
    # Cosine distance to the question: 0 is the same direction, and a larger value is a weaker match.
    distance: float

    @classmethod
    def from_row(cls, row: Row[ChunkRow]) -> Self:
        return cls(
            chunk_id=row.id,
            source_path=row.source_path,
            headings=headings_of(row.chunk_metadata),
            content=row.content,
            distance=row.distance,
        )


def headings_of(metadata: dict[str, object]) -> tuple[str, ...]:
    # The heading path is written by the chunker (3.3); a chunk without one simply shows its file.
    value = metadata.get("headings")
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))
