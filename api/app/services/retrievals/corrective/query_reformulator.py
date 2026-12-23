"""A new search query for a question whose search found too little. Decided by the local chat model. Task: RAG-6.10 (ADR-148).

`qwen3:8b` at temperature 0 with a structured reply, as the query rewriter of RAG-6.4, is told which queries were already tried and writes one other
line to search with. Only the search reads it: the prompt, the stored turn and the trace keep the user's question.

Built always and, with `CHAT_CORRECTIVE` off (no model), `idle`: it hands the question back and calls nothing (and the graph never asks it, because the
grader has no retry). A repeat of a query already tried is **not** an error here: it is returned, and the graph ends the loop as exhausted. An
unusable reply is `QueryReformulationUnavailable` at once, with no retry and no fallback to the old query (P2).
"""

import logging
from collections.abc import Sequence
from typing import Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.core.llm import create_chat_model
from app.services.retrievals.query_rewriting.query_rewriter import (
    QueryRewriter,
    StructuredModel,
)

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes as the query rewriter.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)


class ReformulationReply(BaseModel):
    """The structured reply asked of the model: one other search query."""

    query: str


class QueryReformulating(Protocol):
    """What the graph needs of a reformulator; tests pass a fake with the same method."""

    async def reformulate(self, question: str, tried: Sequence[str]) -> str: ...


class QueryReformulationUnavailable(Exception):
    """The model could not be reached, or its reply holds no usable query. The chat maps it to a 503 (before the first token) or an `error` event."""


class QueryReformulator:
    PROMPT = (
        "A search of the NestJS framework documentation for the question below found nothing useful.\n"
        "Question: {question}\nQueries already tried:\n{tried}\n"
        "Write one different search query, in one line, that could find the answer."
    )

    def __init__(self, model: StructuredModel | None) -> None:
        self._model = model

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """The reformulator of the app: with no model while `CHAT_CORRECTIVE` is off (the baseline)."""
        if not settings.chat_corrective:
            return cls(None)
        return cls(
            create_chat_model(settings, temperature=0).with_structured_output(
                ReformulationReply
            )
        )

    @property
    def idle(self) -> bool:
        """True while the technique is off: it has no model and gives the question back."""
        return self._model is None

    async def reformulate(self, question: str, tried: Sequence[str]) -> str:
        """One search query other than (it should be) the `tried` ones; `question` itself while the technique is off.

        The log names the class of a failure, never the question, the queries or the reply (D8).
        """
        if self._model is None:
            return question
        prompt = self.PROMPT.format(
            question=question, tried="\n".join(f"- {query}" for query in tried)
        )
        try:
            reply = await self._model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "query reformulation: the chat model is down: %s", type(error).__name__
            )
            raise QueryReformulationUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text (D8): neither logged nor chained.
            logger.warning(
                "query reformulation: the reply is not usable: OutputParserException"
            )
            raise QueryReformulationUnavailable from None
        try:
            parsed = ReformulationReply.model_validate(
                reply.model_dump() if isinstance(reply, BaseModel) else reply
            )
        except ValidationError as error:
            # Pydantic's message quotes the input value, which is the model's raw text (D8): not chained.
            logger.warning(
                "query reformulation: the reply is not usable: %s",
                type(error).__name__,
            )
            raise QueryReformulationUnavailable from None
        query = QueryRewriter.clean(parsed.query)
        if not query:
            logger.warning("query reformulation: the reply holds no usable query")
            raise QueryReformulationUnavailable
        return query
