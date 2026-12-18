"""Other wordings of a question, written by the local chat model. Task: RAG-6.3 (ADR-137).

A question worded unlike its source passage lands far from it in embedding space, and one phrasing is all the search tries. The
expander asks `qwen3:8b` for a few rewordings; `RetrievalService` searches each like the question and fuses the rankings.

Temperature 0 and a structured reply, as the dataset drafting does (RAG-5.1): the variants vary as little as the model allows between
runs, so a retrieval-only run is repeatable. The prompt says the docs are NestJS's: without it the experiment of R0 gave off-corpus
variants ("an exception filter in C#", "a healthcare provider", docs/features/RAG-6.3/verification.md).

There is no fallback: a model that does not answer, or answers nothing usable, is `QueryExpansionUnavailable`. A search that quietly
dropped to the single question would make a measured run measure something else (P2, ADR-135).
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

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes the dataset drafting reads.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)


class VariantsReply(BaseModel):
    """The structured reply asked of the model: its other wordings of the question."""

    queries: list[str]


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(VariantsReply)` gives: `ainvoke(prompt)` returns a `VariantsReply` or a dict."""

    async def ainvoke(self, prompt: str, /) -> object: ...


class QueryExpanding(Protocol):
    """What `RetrievalService` needs of an expander; tests pass a fake with the same two members."""

    @property
    def variants(self) -> int: ...

    async def expand(self, question: str) -> list[str]: ...


class QueryExpansionUnavailable(Exception):
    """The model could not be reached, or its reply holds no usable variant. The search maps it to a 503."""


class QueryExpander:
    # One wording per line of the model's reply; the number is the count asked, the cleaning keeps at most that many.
    PROMPT = (
        "The question below is about the NestJS framework documentation. Write {count} different search queries, each worded "
        "differently from the question and from each other, that would find the passages of the NestJS docs which answer it. "
        "Keep the meaning.\nQuestion: {question}"
    )

    def __init__(self, model: StructuredModel, variants: int) -> None:
        self._model = model
        self._variants = variants

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """The expander of the app and of the eval, or `None` while `RETRIEVAL_MULTI_QUERY` is off (the baseline).

        Building the client opens no connection, so the app boots with Ollama down. A second client of the one chat model: Ollama keeps a
        single copy of it whatever the temperature (checked in R0 of RAG-6.3), so it costs no memory (P4).
        """
        if not settings.retrieval_multi_query:
            return None
        chat = create_chat_model(settings, temperature=0)
        return cls(
            chat.with_structured_output(VariantsReply),
            settings.retrieval_multi_query_variants,
        )

    @property
    def variants(self) -> int:
        return self._variants

    @staticmethod
    def normalise(text: str) -> str:
        """The form two wordings are compared in: case and runs of spaces do not make a new variant."""
        return " ".join(text.casefold().split())

    @staticmethod
    def clean(question: str, replies: Sequence[str], count: int) -> list[str]:
        """The first `count` replies that are not blank, not the question and not a repeat; each is trimmed."""
        seen = {QueryExpander.normalise(question)}
        kept: list[str] = []
        for reply in replies:
            key = QueryExpander.normalise(reply)
            if not key or key in seen:
                continue
            seen.add(key)
            kept.append(" ".join(reply.split()))
            if len(kept) == count:
                break
        return kept

    async def expand(self, question: str) -> list[str]:
        """Up to `variants` other wordings of `question`, never the question itself.

        The log names the class of a failure, never the question or a wording (D8).
        """
        prompt = self.PROMPT.format(count=self._variants, question=question)
        try:
            reply = await self._model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "query expansion: the chat model is down: %s", type(error).__name__
            )
            raise QueryExpansionUnavailable from error
        except OutputParserException:
            # `with_structured_output` parses the reply inside `ainvoke`, and the parser's message holds the model's raw text, which is
            # the rewordings of the user's question (D8): so neither the message is logged nor the exception chained.
            logger.warning(
                "query expansion: the reply is not usable: OutputParserException"
            )
            raise QueryExpansionUnavailable from None
        try:
            parsed = VariantsReply.model_validate(
                reply.model_dump() if isinstance(reply, BaseModel) else reply
            )
        except ValidationError as error:
            logger.warning(
                "query expansion: the reply is not usable: %s", type(error).__name__
            )
            # Pydantic's message quotes the input value, which is the model's raw text (D8): not chained.
            raise QueryExpansionUnavailable from None
        variants = self.clean(question, parsed.queries, self._variants)
        if not variants:
            logger.warning("query expansion: the reply holds no usable variant")
            raise QueryExpansionUnavailable
        return variants
