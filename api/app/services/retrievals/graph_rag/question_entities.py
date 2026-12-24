"""The entities a question names, picked by the local chat model. Task: RAG-6.11 (ADR-149).

The chunks were indexed with the entities the model found in them (`EntityExtractor`); the question gets the same kind of names, normalised the
same way, so that the two sides can meet in the graph. One structured call at temperature 0. There is no fallback: a model that does not answer,
or whose reply is not a list of names, is `QuestionEntitiesUnavailable` (P2, ADR-135). The log names the class of a failure, never the question or
the reply (D8).
"""

import logging
from typing import ClassVar, Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.core.llm import create_chat_model
from app.schemas.embedding.graph_entities import MAX_ENTITIES
from app.services.embedding.entity_extractor import EntityExtractor, StructuredModel

logger = logging.getLogger(__name__)

_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)
_MAX_NAME = 80


class QuestionEntityExtracting(Protocol):
    """What `GraphRagPlanning` needs of an extractor; tests pass a fake with the same member."""

    async def extract(self, question: str) -> list[str]: ...


class QuestionEntitiesUnavailable(Exception):
    """The model could not be reached, or its reply is not a list of names. The search maps it to a 503."""


class QuestionEntityExtractor:
    PROMPT = (
        "The question below is about the NestJS framework documentation. List at most {entities} entities it is about (concepts, decorators, "
        "classes, modules, packages, tools), as the documentation names them. If it names none, answer with an empty list.\n"
        "Question: {question}"
    )

    SCHEMA: ClassVar[dict[str, object]] = {
        "title": "QuestionEntities",
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "maxItems": MAX_ENTITIES,
                "items": {"type": "string"},
            }
        },
        "required": ["entities"],
    }

    def __init__(self, structured: StructuredModel) -> None:
        self._structured = structured

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """The extractor of the app and of the eval, or `None` while `RETRIEVAL_GRAPH` is off (the baseline).

        Building the client opens no connection, so the app boots with Ollama down. Ollama keeps one copy of the chat model whatever the
        temperature, so this client costs no memory (P4).
        """
        if not settings.retrieval_graph:
            return None
        chat = create_chat_model(settings, temperature=0)
        return cls(chat.with_structured_output(cls.SCHEMA, method="json_schema"))

    async def extract(self, question: str) -> list[str]:
        """The normalised names of the entities the question is about, without repeats, at most `MAX_ENTITIES`; empty when it names none."""
        prompt = self.PROMPT.format(entities=MAX_ENTITIES, question=question)
        try:
            reply = await self._structured.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "graph search: the chat model is down: %s", type(error).__name__
            )
            raise QuestionEntitiesUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text (D8): neither logged nor chained.
            logger.warning(
                "graph search: the reply is not usable: OutputParserException"
            )
            raise QuestionEntitiesUnavailable from None
        listed = reply.get("entities") if isinstance(reply, dict) else None
        if not isinstance(listed, list) or not all(
            isinstance(item, str) for item in listed
        ):
            logger.warning("graph search: the reply is not a list of names")
            raise QuestionEntitiesUnavailable
        names: list[str] = []
        for item in listed:
            name = EntityExtractor.name(item)
            if name and len(name) <= _MAX_NAME and name not in names:
                names.append(name)
        return names[:MAX_ENTITIES]
