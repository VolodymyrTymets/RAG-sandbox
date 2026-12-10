"""Which files and headings an answer lists as its sources. Task: RAG-4.3 (ADR-122).

Pure on purpose, like `chat_prompt`: no I/O, so the rule is tested without a model.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.retrieval import RetrievedChunk

# What a model adds around a fixed reply (quotes, markdown emphasis, a full stop); none of it makes it another answer.
_WRAPPING = " \t\r\n\"'`*_."


@dataclass(frozen=True)
class SourceEntry:
    """One line of an answer's sources: a file of the docs and the heading path inside it, outermost first."""

    source_path: str
    headings: tuple[str, ...]


def _is_not_found(answer: str) -> bool:
    # Only the whole answer: a text that goes on after the refusal still says something about the chunks.
    return answer.strip(_WRAPPING).casefold() == NOT_FOUND_TEXT


def list_sources(answer: str, chunks: Sequence[RetrievedChunk]) -> list[SourceEntry]:
    """Every distinct file and heading path of the chunks the model was given, in their order (nearest first).

    A "not found in the docs" answer used none of them, so it lists nothing (non-negotiable P3).
    """
    if _is_not_found(answer):
        return []
    # A dict keeps the first place of a repeated entry: two pieces of one long section are one source.
    return list(
        dict.fromkeys(
            SourceEntry(chunk.source_path, chunk.headings) for chunk in chunks
        )
    )
