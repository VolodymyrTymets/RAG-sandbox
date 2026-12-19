"""The docs section a question points to, picked by the local chat model. Task: RAG-6.6 (ADR-143).

A question often names its area of the docs, and a chunk of another area that reads alike can outrank the right one. The model reads the
sections with the pages in them and names at most one; the search then ranks that section too and fuses the two rankings.

The reply is asked against a JSON schema whose `section` is one of the listed names or `none`, at temperature 0. There is no fallback: a model
that does not answer, or names something else, is `SectionExtractionUnavailable` (P2, ADR-135). The log names the class of a failure, never the
question or the reply (D8).
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.core.llm import create_chat_model

logger = logging.getLogger(__name__)

# What "Ollama is down" looks like for a call of the model: the same classes the query expander reads.
_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)

# The reply for "no section". A string, because the model never chose a JSON `null` offered in the same list (R0 of RAG-6.6).
NO_SECTION = "none"

# The key of the pages that belong to no section: the files at the top of the corpus folder.
ROOT = ""


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(schema)` gives: `ainvoke(prompt)` returns the parsed reply."""

    async def ainvoke(self, prompt: str, /) -> object: ...


class SectionExtracting(Protocol):
    """What `RetrievalService` needs of an extractor; tests pass a fake with the same member."""

    async def extract(
        self, question: str, sections: Mapping[str, Sequence[str]]
    ) -> str | None: ...


class SectionExtractionUnavailable(Exception):
    """The model could not be reached, or its reply is not one of the sections. The search maps it to a 503."""


class SectionExtractor:
    PROMPT = (
        "The question below is about the NestJS framework documentation, which is split into sections. Each line is a section and the pages "
        "in it; the line none lists pages that belong to no section.\n{sections}\n"
        "Name the one section the question itself clearly points to. If it names no area, or fits more than one equally, answer none.\n"
        "Question: {question}"
    )

    def __init__(
        self, structured: Callable[[dict[str, object]], StructuredModel]
    ) -> None:
        # The schema holds the section names, which are read per search, so the model is wrapped per call.
        self._structured = structured

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """The extractor of the app and of the eval, or `None` while `RETRIEVAL_SELF_QUERY` is off (the baseline).

        Building the client opens no connection, so the app boots with Ollama down. Ollama keeps one copy of the chat model whatever the
        temperature, so this second client costs no memory (R0, P4).
        """
        if not settings.retrieval_self_query:
            return None
        chat = create_chat_model(settings, temperature=0)
        return cls(
            lambda schema: chat.with_structured_output(schema, method="json_schema")
        )

    @staticmethod
    def schema(names: Sequence[str]) -> dict[str, object]:
        """The JSON schema of the reply: `section` is one of `names` or `none`."""
        return {
            "title": "SectionReply",
            "type": "object",
            "properties": {"section": {"type": "string", "enum": [NO_SECTION, *names]}},
            "required": ["section"],
        }

    @staticmethod
    def listing(sections: Mapping[str, Sequence[str]]) -> str:
        """One line per section with its pages; the pages of no section come under `none`."""
        return "\n".join(
            f"- {name or NO_SECTION}: {', '.join(pages)}"
            for name, pages in sorted(sections.items())
        )

    async def extract(
        self, question: str, sections: Mapping[str, Sequence[str]]
    ) -> str | None:
        """The section of `sections` the question points to, or `None`. With no section to choose from, no model is asked."""
        # A folder that happens to be called `none` could not be told from "no section", so it is not offered.
        names = sorted(name for name in sections if name not in (ROOT, NO_SECTION))
        if not names:
            return None
        prompt = self.PROMPT.format(sections=self.listing(sections), question=question)
        try:
            reply = await self._structured(self.schema(names)).ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "self-query: the chat model is down: %s", type(error).__name__
            )
            raise SectionExtractionUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text (D8): neither logged nor chained.
            logger.warning("self-query: the reply is not usable: OutputParserException")
            raise SectionExtractionUnavailable from None
        section = reply.get("section") if isinstance(reply, dict) else None
        if section == NO_SECTION:
            return None
        if not isinstance(section, str) or section not in names:
            logger.warning("self-query: the reply names no listed section")
            raise SectionExtractionUnavailable
        return section
