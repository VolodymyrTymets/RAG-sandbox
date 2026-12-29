"""The messages of the baseline chat: the question and the retrieved chunks. Task: RAG-4.2 (ADR-117).

Pure on purpose: no I/O, so the order is tested without a model. The wording is in `app/prompt/chat.py`, a frozen baseline setting
(non-negotiable P2): change it only as its own evaluation run.
"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.prompt.chat import CHAT_ANSWER_CHUNK, CHAT_ANSWER_CONTEXT, CHAT_ANSWER_RULES
from app.services.retrievals.chunks import RetrievedChunk


def _format_chunk(number: int, chunk: RetrievedChunk) -> str:
    where = " > ".join((chunk.source_path, *chunk.headings))
    return CHAT_ANSWER_CHUNK.format(number=number, where=where, content=chunk.content)


def build_messages(
    question: str, chunks: Sequence[RetrievedChunk]
) -> list[BaseMessage]:
    """The system message (rules and numbered context) followed by the question as the last human message."""
    context = "\n\n".join(
        _format_chunk(number, chunk) for number, chunk in enumerate(chunks, start=1)
    )
    return [
        SystemMessage(
            content=CHAT_ANSWER_RULES.template
            + CHAT_ANSWER_CONTEXT.format(context=context)
        ),
        HumanMessage(content=question),
    ]
