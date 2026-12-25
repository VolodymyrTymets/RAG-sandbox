"""What the model returns for one chunk and what the graph stores of it. Task: RAG-6.11 (GraphRAG).

`RawChunkGraph` is the model's reply as asked against a JSON schema (names as the docs write them); `ChunkGraph` is the same after
normalising, which is what the cache keeps and the graph is written from. Entities are names only: the model was never asked for a kind.
"""

from pydantic import BaseModel, ConfigDict, Field

# The caps of the prompt (R0 of RAG-6.11); the schema sent to the model holds the same numbers.
MAX_ENTITIES = 8
MAX_RELATIONS = 5


class RawRelation(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    source: str
    target: str
    label: str


class RawChunkGraph(BaseModel):
    """The reply of the model. A valid reply with no entity is an empty chunk, not a failure."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    entities: list[str] = Field(max_length=MAX_ENTITIES * 2)
    relations: list[RawRelation] = Field(max_length=MAX_RELATIONS * 2)


class Relation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    target: str
    label: str


class ChunkGraph(BaseModel):
    """Normalised: lower-cased, trimmed, one-spaced names, no repeats, and no relation to an entity the chunk did not list."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entities: tuple[str, ...]
    relations: tuple[Relation, ...]

    @property
    def is_empty(self) -> bool:
        return not self.entities
