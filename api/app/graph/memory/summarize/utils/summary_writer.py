"""The summary of the older turns of a chat, written by the local chat model after the answer. Task: RAG-6.12 (ADR-150).

Only the query rewrite reads it (P3): it says what "it" and "that" refer to in a follow-up when the turns that said so have left the state. The call is
`qwen3:8b` itself (the maintainer's decision of 2026-12-25: a smaller second model evicts it from memory on the 16 GB machine, P4), at temperature 0 with a
structured reply, `num_ctx` of every chat call and `CHAT_SUMMARY_MAX_TOKENS` to write. It extends the summary there is, and is given whole turns only, with
the answers cut as the rewrite cuts them, so one call is bounded by `PromptBudget.summary_allowance`.

A model that does not answer, or answers nothing usable, is `SummaryUnavailable`: the turn is already done, so the caller logs the class and leaves the state
as it was; the history is trimmed by budget meanwhile.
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
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes as the query rewriter.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)


class SummaryUnavailable(RuntimeError):
    """The model did not give a usable summary. The message is empty: a model's text can be the user's words (D8)."""


class SummaryReply(BaseModel):
    """The structured reply asked of the model: the whole summary, old and new."""

    summary: str


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(SummaryReply)` gives: `ainvoke(prompt)` returns a `SummaryReply` or a dict."""

    async def ainvoke(self, prompt: str, /) -> object: ...


class SummaryWriting(Protocol):
    """What the conversation's summarizer needs of a writer; tests pass a fake with the same member."""

    async def write(self, old_summary: str, turns: Sequence[StoredTurn]) -> str: ...


class SummaryWriter:
    # The prompt without the summary and the turns: what `PromptBudget.summary_allowance` counts as fixed.
    INSTRUCTIONS = (
        "You keep a short running summary of a conversation between a user and an assistant about the NestJS framework documentation. "
        "Extend the summary with the new turns below and return the whole summary, under 120 words. "
        "Keep what later questions may refer to: the topics, and the names of classes, decorators, modules and settings. "
        "Do not add anything that is not in the summary or the turns."
    )
    PROMPT = INSTRUCTIONS + "\nSummary so far:\n{summary}\nNew turns:\n{conversation}"

    def __init__(self, model: StructuredModel) -> None:
        self._model = model

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """The writer of the app, on `CHAT_SUMMARY_MODEL` or, when that is blank, the chat model. Building the client opens no connection."""
        chat = create_chat_model(
            settings,
            temperature=0,
            num_predict=settings.chat_summary_max_tokens,
            model=settings.chat_summary_model,
        )
        return cls(chat.with_structured_output(SummaryReply))

    async def write(self, old_summary: str, turns: Sequence[StoredTurn]) -> str:
        """The summary that holds `old_summary` and `turns`, or `SummaryUnavailable`. The log names the class of a failure, never a text (D8)."""
        prompt = self.PROMPT.format(
            summary=old_summary or "(none yet)",
            conversation=QueryRewriter.conversation(turns),
        )
        try:
            reply = await self._model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning("summary: the chat model is down: %s", type(error).__name__)
            raise SummaryUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text, which is the user's conversation reworded (D8): neither logged nor chained.
            logger.warning("summary: the reply is not usable: OutputParserException")
            raise SummaryUnavailable from None
        try:
            parsed = SummaryReply.model_validate(
                reply.model_dump() if isinstance(reply, BaseModel) else reply
            )
        except ValidationError as error:
            logger.warning("summary: the reply is not usable: %s", type(error).__name__)
            raise SummaryUnavailable from None
        summary = " ".join(parsed.summary.split())
        if not summary:
            logger.warning("summary: the reply holds no text")
            raise SummaryUnavailable
        return summary
