"""The prompt of the baseline chat: the question and the retrieved chunks. Task: RAG-4.2 (ADR-117).

Pure on purpose: no I/O, so the wording is tested without a model. The wording is a frozen baseline setting
(non-negotiable P2): change it only as its own evaluation run.
"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.services.chat.retrieval.chunks import RetrievedChunk

# What the chat says when the docs give nothing to answer from (non-negotiable P3).
NOT_FOUND_TEXT = "not found in the docs"

_SYSTEM_RULES = (
    "You answer questions about the NestJS documentation. "
    "Use only the context below. "
    f"If the context does not contain the answer, reply exactly: {NOT_FOUND_TEXT}. "
    "Never answer from memory and never guess."
)


def _format_chunk(number: int, chunk: RetrievedChunk) -> str:
    where = " > ".join((chunk.source_path, *chunk.headings))
    return f"[{number}] {where}\n{chunk.content}"


def build_messages(
    question: str, chunks: Sequence[RetrievedChunk]
) -> list[BaseMessage]:
    """The system message (rules and numbered context) followed by the question as the last human message."""
    context = "\n\n".join(
        _format_chunk(number, chunk) for number, chunk in enumerate(chunks, start=1)
    )
    return [
        SystemMessage(content=f"{_SYSTEM_RULES}\n\nContext:\n{context}"),
        HumanMessage(content=question),
    ]
