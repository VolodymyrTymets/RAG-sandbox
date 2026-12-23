"""Do the chunks of a search answer the question? Decided by the local chat model. Task: RAG-6.10 (ADR-148).

One call judges the whole set (not one call per chunk): the set is what the model would answer from, and one call per attempt keeps the cost low on a
16 GB machine (P4). `qwen3:8b` at temperature 0 gives a structured reply, as the query rewriter of RAG-6.4.

The grader is always built and, with `CHAT_CORRECTIVE` off (no model), accepts every search and has no retry, so a turn is retrieve then answer as
before and the caller has no branch on whether the technique is on (ADR-138). With it on there is no fallback: a model that does not answer, or
answers nothing usable, is `ChunkGradeUnavailable`, never a quiet acceptance, which would let a measured run measure something else (P2). There is no
retry of the call either, as in `QueryRewriter` and `QueryExpander`.
"""

import logging
from collections.abc import Sequence
from typing import Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError
from pydantic import BaseModel, StrictBool, ValidationError

from app.config import Settings
from app.core.llm import create_chat_model
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import StructuredModel

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes as the query rewriter.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)


class GradeReply(BaseModel):
    """The structured reply asked of the model: whether the chunks hold what is needed to answer."""

    relevant: StrictBool


class ChunkGrading(Protocol):
    """What the graph needs of a grader; tests pass a fake with the same two members."""

    @property
    def max_retries(self) -> int: ...

    async def grade(self, question: str, chunks: Sequence[RetrievedChunk]) -> bool: ...


class ChunkGradeUnavailable(Exception):
    """The model could not be reached, or its reply holds no verdict. The chat maps it to a 503 (before the first token) or an `error` event."""


class ChunkGrader:
    PROMPT = (
        "Question: {question}\n\nChunks of the NestJS documentation:\n{chunks}\n\n"
        "Do these chunks contain what is needed to answer the question? "
        "Reply relevant=true only if the answer is in them, otherwise relevant=false."
    )
    # A chunk is about 1000 characters (CHUNK_SIZE); the cut keeps a long one from filling the model's context with one chunk.
    CHUNK_LIMIT = 1200

    def __init__(self, model: StructuredModel | None, max_retries: int) -> None:
        self._model = model
        self._max_retries = max_retries

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """The grader of the app: with no model while `CHAT_CORRECTIVE` is off (the baseline), so it accepts everything.

        Building the client opens no connection, so the app boots with Ollama down. A second client of the one chat model: Ollama keeps a single
        copy of it whatever the temperature (checked in R0 of RAG-6.10), so it costs no memory (P4).
        """
        if not settings.chat_corrective:
            return cls(None, 0)
        chat = create_chat_model(settings, temperature=0)
        return cls(
            chat.with_structured_output(GradeReply),
            settings.chat_corrective_max_retries,
        )

    @property
    def max_retries(self) -> int:
        """How many times a rejected search may be redone; 0 while the technique is off."""
        return 0 if self._model is None else self._max_retries

    @classmethod
    def render(cls, chunks: Sequence[RetrievedChunk]) -> str:
        return "\n\n".join(
            f"[{number}] {chunk.source_path}"
            + (f" ({' > '.join(chunk.headings)})" if chunk.headings else "")
            + f"\n{chunk.content[: cls.CHUNK_LIMIT]}"
            for number, chunk in enumerate(chunks, 1)
        )

    async def grade(self, question: str, chunks: Sequence[RetrievedChunk]) -> bool:
        """Whether `chunks` answer `question`: always true while the technique is off, always false (with no model call) for an empty search.

        The log names the class of a failure, never the question, the chunks or the reply (D8).
        """
        if self._model is None:
            return True
        if not chunks:
            return False
        prompt = self.PROMPT.format(question=question, chunks=self.render(chunks))
        try:
            reply = await self._model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "chunk grading: the chat model is down: %s", type(error).__name__
            )
            raise ChunkGradeUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text (D8): neither logged nor chained.
            logger.warning(
                "chunk grading: the reply is not usable: OutputParserException"
            )
            raise ChunkGradeUnavailable from None
        try:
            parsed = GradeReply.model_validate(
                reply.model_dump() if isinstance(reply, BaseModel) else reply
            )
        except ValidationError as error:
            # Pydantic's message quotes the input value, which is the model's raw text (D8): not chained.
            logger.warning(
                "chunk grading: the reply is not usable: %s", type(error).__name__
            )
            raise ChunkGradeUnavailable from None
        return parsed.relevant
