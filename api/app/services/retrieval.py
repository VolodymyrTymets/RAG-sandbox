"""Find the chunks nearest to a question. Task: RAG-4.2 (ADR-117)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk as the prompt needs it: where it came from and its text. Plain data, so no session outlives the search."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    content: str
