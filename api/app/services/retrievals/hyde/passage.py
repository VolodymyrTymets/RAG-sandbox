"""A hypothetical passage that answers a question, written by the local chat model. Task: RAG-6.5 (ADR-142).

A question and the passage that answers it use different words and a different form, so they can sit far apart in embedding space. HyDE
searches an answer-shaped text too: `qwen3:8b` writes one, and it only steers the search. It is never shown, stored or put in the chat's
prompt, so what it invents cannot reach an answer.

Temperature 0, so a retrieval-only run is repeatable, and plain text: there is one passage and nothing to parse. There is no fallback: a
model that does not answer, or answers nothing, is `PassageUnavailable` (P2, ADR-135). The log names the class of a failure, never the
question or the passage (D8).
"""

import logging
from typing import Protocol, Self

import httpx
from ollama import ResponseError

from app.config import Settings
from app.core.llm import create_chat_model

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes the query expander reads.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)

# The most characters of a passage that are searched. A constant of its own and not `CHUNK_SIZE`, so that a change of the chunking cannot
# silently change what HyDE searches.
PASSAGE_LIMIT = 1000


class PassageModel(Protocol):
    """What `ChatOllama` gives: `ainvoke(prompt)` returns a message with a `content`."""

    async def ainvoke(self, prompt: str, /) -> object: ...


class PassageGenerating(Protocol):
    """What `RetrievalService` needs of a generator; tests pass a fake with the same member."""

    async def generate(self, question: str) -> str: ...


class PassageUnavailable(Exception):
    """The model could not be reached, or its reply holds no text. The search maps it to a 503."""


class HypotheticalPassage:
    PROMPT = (
        "The question below is about the NestJS framework documentation. Write one short passage, about 100 words, that answers it, "
        "written as the NestJS docs would write it. State the answer plainly, with no hedging and no introduction.\n"
        "Question: {question}"
    )

    def __init__(self, model: PassageModel) -> None:
        self._model = model

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """The generator of the app and of the eval, or `None` while `RETRIEVAL_HYDE` is off (the baseline).

        Building the client opens no connection, so the app boots with Ollama down. Ollama keeps one copy of the chat model whatever the
        temperature, so this second client costs no memory (R0, P4).
        """
        if not settings.retrieval_hyde:
            return None
        return cls(create_chat_model(settings, temperature=0))

    @staticmethod
    def clean(text: str, limit: int) -> str:
        """`text` trimmed and cut to at most `limit` characters, at the last space before the limit when there is one."""
        trimmed = text.strip()
        if len(trimmed) <= limit:
            return trimmed
        head = trimmed[: limit + 1]
        cut = max(head.rfind(" "), head.rfind("\n"))
        return trimmed[: cut if cut > 0 else limit].rstrip()

    async def generate(self, question: str) -> str:
        """A passage that answers `question`, at most `PASSAGE_LIMIT` characters and never blank."""
        try:
            reply = await self._model.ainvoke(self.PROMPT.format(question=question))
        except _MODEL_DOWN as error:
            logger.warning(
                "hypothetical passage: the chat model is down: %s",
                type(error).__name__,
            )
            raise PassageUnavailable from error
        content = getattr(reply, "content", None)
        passage = self.clean(content, PASSAGE_LIMIT) if isinstance(content, str) else ""
        if not passage:
            logger.warning("hypothetical passage: the reply holds no text")
            raise PassageUnavailable
        return passage
