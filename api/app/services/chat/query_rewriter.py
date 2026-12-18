"""A follow-up question made standalone, by the local chat model. Task: RAG-6.4 (ADR-139).

"How do I apply it to a single controller?" has no subject, so its embedding sits far from any passage. With the last turns of the chat, `qwen3:8b`
(temperature 0, a structured reply, as the query expander of RAG-6.3) says what "it" is. Only the search reads the rewrite: the stored turn, the trace
and the answer prompt keep the user's own question.

The rewriter is always built and, with `CHAT_QUERY_REWRITE` off (no model), hands the question back and calls nothing, so a caller has no branch on
whether the technique is on (ADR-138). With it on, there is no fallback: a model that does not answer, or answers nothing usable, is
`QueryRewriteUnavailable`, because a quiet fall back to the raw question would let a measured run measure something else (P2, ADR-135).
"""

import logging
import re
from collections.abc import Sequence
from typing import Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.core.llm import create_chat_model
from app.schemas.chat.chat import MAX_QUESTION_LENGTH
from app.services.chat.chat_history import StoredTurn

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes as the query expander.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)
# A label the model sometimes writes before the question ("Standalone question: ...").
_LABEL = re.compile(r"^(?:standalone\s+)?question\s*:\s*", re.IGNORECASE)
# A stored answer can be long; the start of it says what the turn was about.
ANSWER_LIMIT = 400


class RewriteReply(BaseModel):
    """The structured reply asked of the model: the follow-up as a standalone question."""

    question: str


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(RewriteReply)` gives: `ainvoke(prompt)` returns a `RewriteReply` or a dict."""

    async def ainvoke(self, prompt: str, /) -> object: ...


class QueryRewriting(Protocol):
    """What `ChatService` needs of a rewriter; tests pass a fake with the same two members."""

    @property
    def history_turns(self) -> int: ...

    async def rewrite(self, question: str, turns: Sequence[StoredTurn]) -> str: ...


class QueryRewriteUnavailable(Exception):
    """The model could not be reached, or its reply holds no usable question. `ChatService` maps it to a 503."""


class QueryRewriter:
    PROMPT = (
        "Rewrite the follow-up question below into one standalone question about the NestJS framework documentation, using the conversation "
        "to say what it refers to. Keep its meaning. If it already stands alone, return it unchanged.\n"
        "Conversation:\n{history}\nFollow-up question: {question}"
    )

    def __init__(self, model: StructuredModel | None, history_turns: int) -> None:
        self._model = model
        self._history_turns = history_turns

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """The rewriter of the app: with no model while `CHAT_QUERY_REWRITE` is off (the baseline), so it does nothing.

        Building the client opens no connection, so the app boots with Ollama down. A second client of the one chat model: Ollama keeps a
        single copy of it whatever the temperature (checked in R0 of RAG-6.3 and of RAG-6.4), so it costs no memory (P4).
        """
        if not settings.chat_query_rewrite:
            return cls(None, 0)
        chat = create_chat_model(settings, temperature=0)
        return cls(
            chat.with_structured_output(RewriteReply),
            settings.chat_rewrite_history_turns,
        )

    @property
    def history_turns(self) -> int:
        """How many earlier turns the model reads: 0 while the technique is off, so the chat reads no history for it."""
        return 0 if self._model is None else self._history_turns

    @staticmethod
    def clean(reply: str) -> str:
        """The first non-blank line of the reply, without a leading label or surrounding quotes, in one line of at most the length of a question."""
        for line in reply.splitlines():
            text = " ".join(line.split())
            if text:
                break
        else:
            return ""
        text = _LABEL.sub("", text).strip().strip("\"'“”").strip()
        return text[:MAX_QUESTION_LENGTH]

    @staticmethod
    def conversation(turns: Sequence[StoredTurn]) -> str:
        return "\n".join(
            f"User: {turn.question}\nAssistant: {turn.answer[:ANSWER_LIMIT]}"
            for turn in turns
        )

    async def rewrite(self, question: str, turns: Sequence[StoredTurn]) -> str:
        """The standalone form of `question`, or `question` itself when the technique is off or the chat has no earlier turn.

        The log names the class of a failure, never the question, the history or the rewrite (D8).
        """
        if self._model is None or not turns:
            return question
        prompt = self.PROMPT.format(
            history=self.conversation(turns[-self._history_turns :]),
            question=question,
        )
        try:
            reply = await self._model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "query rewrite: the chat model is down: %s", type(error).__name__
            )
            raise QueryRewriteUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text, which is the user's question reworded (D8): neither logged nor chained.
            logger.warning(
                "query rewrite: the reply is not usable: OutputParserException"
            )
            raise QueryRewriteUnavailable from None
        try:
            parsed = RewriteReply.model_validate(
                reply.model_dump() if isinstance(reply, BaseModel) else reply
            )
        except ValidationError as error:
            # Pydantic's message quotes the input value, which is the model's raw text (D8): not chained.
            logger.warning(
                "query rewrite: the reply is not usable: %s", type(error).__name__
            )
            raise QueryRewriteUnavailable from None
        rewritten = self.clean(parsed.question)
        if not rewritten:
            logger.warning("query rewrite: the reply holds no usable question")
            raise QueryRewriteUnavailable
        return rewritten
