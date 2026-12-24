"""The entities and relations of one chunk, written by the local chat model. Task: RAG-6.11 (GraphRAG).

One structured call per chunk at temperature 0 with a reply cap (`NUM_PREDICT`): R0 measured 11 s a chunk, and the same prompt without a cap
once never ended. A reply that cannot be read, or was cut at the cap, is tried once more at a fixed non-zero temperature and seed (temperature 0
would repeat itself); still unreadable, the chunk is `ExtractionFailed`. A valid reply with no entity is a result, not a failure. A model that
does not answer is `EntityExtractionUnavailable`, with no retry. The log names the class of a failure, never the chunk or the reply (D8): a
parser error holds the model's raw text, so it is neither logged nor chained.
"""

import logging
import re
from typing import ClassVar, Protocol, Self

import httpx
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError
from pydantic import ValidationError

from app.config import Settings
from app.core.llm import create_chat_model
from app.schemas.embedding.graph_entities import (
    MAX_ENTITIES,
    MAX_RELATIONS,
    ChunkGraph,
    RawChunkGraph,
    Relation,
)

logger = logging.getLogger(__name__)

_MODEL_DOWN = (OSError, ResponseError, httpx.HTTPError)

# Part of the cache key (`EntityCache.key`): another value is another extraction.
PROMPT_VERSION = 1
NUM_PREDICT = 350
RETRY_TEMPERATURE = 0.3
RETRY_SEED = 7

# A name longer than this is a sentence, not an entity.
_MAX_NAME = 80
_MAX_LABEL = 60
_SPACES = re.compile(r"\s+")


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(schema, include_raw=True)` gives: `ainvoke(prompt)` returns `{"raw", "parsed", "parsing_error"}`.

    The raw message is asked for because LangChain repairs JSON cut off at `num_predict` and hands it back as a valid reply, with the cut
    in a label or a missing relation; only the raw message says the model stopped at the cap (`done_reason == "length"`).
    """

    async def ainvoke(self, prompt: str, /) -> object: ...


class EntityExtractionUnavailable(Exception):
    """The model could not be reached. The build stops; nothing is written for the chunk."""


class ExtractionFailed(Exception):
    """The model's reply was unreadable twice. The build names the chunk's file and index and stops, or skips it with `--skip-failed`."""


class EntityExtractor:
    PROMPT = (
        "Extract a small knowledge graph from one passage of the NestJS documentation.\n"
        "List at most {entities} entities the passage is mainly about (concepts, decorators, classes, modules, packages, tools), as written in "
        "the docs, and at most {relations} relations between them. Do not invent any.\n"
        "Passage (file {path}):\n{text}"
    )

    SCHEMA: ClassVar[dict[str, object]] = {
        "title": "ChunkGraph",
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "maxItems": MAX_ENTITIES,
                "items": {"type": "string"},
            },
            "relations": {
                "type": "array",
                "maxItems": MAX_RELATIONS,
                "items": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string"},
                        "target": {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["source", "target", "label"],
                },
            },
        },
        "required": ["entities", "relations"],
    }

    def __init__(self, first: StructuredModel, retry: StructuredModel) -> None:
        self._first = first
        self._retry = retry

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """The extractor of the build command. Building the clients opens no connection; Ollama keeps one copy of the model."""

        first = create_chat_model(settings, temperature=0, num_predict=NUM_PREDICT)
        retry = create_chat_model(
            settings,
            temperature=RETRY_TEMPERATURE,
            seed=RETRY_SEED,
            num_predict=NUM_PREDICT,
        )
        return cls(
            first.with_structured_output(
                cls.SCHEMA, method="json_schema", include_raw=True
            ),
            retry.with_structured_output(
                cls.SCHEMA, method="json_schema", include_raw=True
            ),
        )

    @staticmethod
    def name(raw: str) -> str:
        """The key of an entity: lower-cased, trimmed, one-spaced. No stemming: "guards" and "guard" stay two names."""
        return _SPACES.sub(" ", raw).strip().lower()

    @staticmethod
    def normalise(raw: RawChunkGraph) -> ChunkGraph:
        """Normalised names without repeats (first spelling wins), at most the prompt's caps, and only relations between listed entities."""
        entities: list[str] = []
        for item in raw.entities:
            name = EntityExtractor.name(item)
            if name and len(name) <= _MAX_NAME and name not in entities:
                entities.append(name)
        entities = entities[:MAX_ENTITIES]
        relations: list[Relation] = []
        for relation in raw.relations:
            source = EntityExtractor.name(relation.source)
            target = EntityExtractor.name(relation.target)
            label = _SPACES.sub(" ", relation.label).strip().lower()
            if (
                source in entities
                and target in entities
                and source != target
                and label
                and len(label) <= _MAX_LABEL
            ):
                candidate = Relation(source=source, target=target, label=label)
                if candidate not in relations:
                    relations.append(candidate)
        return ChunkGraph(
            entities=tuple(entities), relations=tuple(relations[:MAX_RELATIONS])
        )

    async def extract(self, source_path: str, text: str) -> ChunkGraph:
        """The graph of one chunk; `ExtractionFailed` when two replies cannot be read, `EntityExtractionUnavailable` when the model is down."""
        prompt = self.PROMPT.format(
            entities=MAX_ENTITIES,
            relations=MAX_RELATIONS,
            path=source_path,
            text=text,
        )
        for model in (self._first, self._retry):
            raw = await self._ask(model, prompt)
            if raw is not None:
                return self.normalise(raw)
        raise ExtractionFailed

    @staticmethod
    def _complete_reply(answer: object) -> object | None:
        """The parsed reply, or `None` when the model stopped at the reply cap, or the parser gave nothing."""
        if not isinstance(answer, dict) or answer.get("parsing_error") is not None:
            return None
        metadata = getattr(answer.get("raw"), "response_metadata", None)
        if not isinstance(metadata, dict) or metadata.get("done_reason") == "length":
            return None
        return answer.get("parsed")

    @staticmethod
    async def _ask(model: StructuredModel, prompt: str) -> RawChunkGraph | None:
        """The parsed reply, or `None` when it is blank, cut off or not the schema."""
        try:
            answer = await model.ainvoke(prompt)
        except _MODEL_DOWN as error:
            logger.warning(
                "graph extraction: the chat model is down: %s", type(error).__name__
            )
            raise EntityExtractionUnavailable from error
        except OutputParserException:
            # The parser's message holds the model's raw text (D8): neither logged nor chained.
            logger.warning("graph extraction: unreadable reply: OutputParserException")
            return None
        reply = EntityExtractor._complete_reply(answer)
        if reply is None:
            # The parser's error holds the model's raw text (D8): not logged, not chained.
            logger.warning("graph extraction: unreadable reply: cut off or not parsed")
            return None
        try:
            return RawChunkGraph.model_validate(reply)
        except ValidationError:
            # Pydantic's message quotes the input (D8): the class only.
            logger.warning("graph extraction: unreadable reply: ValidationError")
            return None
