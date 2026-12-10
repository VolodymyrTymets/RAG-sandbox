"""Cuts one Markdown file into chunks that remember their source file and heading path. Task: RAG-3.3 (ADR-118).

It is pure: it takes the text and returns drafts, so tests need no file and no broker. Reading the file is the consumer's
job (`document_consumer.py`), and turning a draft into a `chunks` row with its embedding is 3.4.
"""

import re
from dataclasses import dataclass

from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

# The four levels the NestJS docs use (checked on the corpus, RAG-3.3). The key names are ours; the library puts the
# text of each heading it saw in the metadata under them.
_HEADER_LEVELS: tuple[tuple[str, str], ...] = (
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
)
_HEADER_KEYS = tuple(key for _marker, key in _HEADER_LEVELS)
_HEADING_LINE = re.compile(r"#{1,4} ")


@dataclass(frozen=True)
class ChunkDraft:
    """One chunk before it is embedded and stored (3.4)."""

    # Relative to the corpus folder: the `documents.source_path` of the file it came from (ADR-112).
    source_path: str
    # Counts from 0 over the whole file, in reading order: the `chunks.chunk_index` 3.4 will write.
    chunk_index: int
    # Headings above the text, outermost first and its own last; empty before the first heading. 3.4 stores them as
    # `chunks.metadata["headings"]` (ADR-118).
    headings: tuple[str, ...]
    content: str


def _only_headings(content: str) -> bool:
    # With the heading kept in the text, a section that has no text of its own comes out as heading lines alone. Such a
    # piece says nothing its path does not, and an embedding of it would match any question about the topic.
    return all(
        _HEADING_LINE.match(line) for line in content.splitlines() if line.strip()
    )


class MarkdownChunker:
    """Splits at headings first, then by length inside a section, so overlap never crosses a heading."""

    def __init__(self, *, size: int, overlap: int) -> None:
        if size <= 0 or overlap < 0 or overlap >= size:
            raise ValueError(
                "chunk size and overlap must satisfy 0 <= overlap < size, with size above 0"
            )
        # The heading line stays in the text: it is what the reader of an answer sees, and what the embedding should know.
        self._by_heading = MarkdownHeaderTextSplitter(
            list(_HEADER_LEVELS), strip_headers=False
        )
        # `split_documents` (not `split_text`) is what applies the overlap inside each section and keeps its metadata.
        self._by_length = RecursiveCharacterTextSplitter(
            chunk_size=size, chunk_overlap=overlap
        )

    def chunk(self, source_path: str, text: str) -> list[ChunkDraft]:
        sections = self._by_heading.split_text(text)
        pieces = self._by_length.split_documents(sections)
        drafts: list[ChunkDraft] = []
        for piece in pieces:
            content = piece.page_content.strip()
            if not content or _only_headings(content):
                continue
            headings = tuple(
                piece.metadata[key] for key in _HEADER_KEYS if key in piece.metadata
            )
            drafts.append(
                ChunkDraft(
                    source_path=source_path,
                    chunk_index=len(drafts),
                    headings=headings,
                    content=content,
                )
            )
        return drafts
