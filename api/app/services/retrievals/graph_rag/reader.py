"""Reads, from Neo4j, the chunks a question's entities lead to. Task: RAG-6.11 (ADR-149).

Two kinds of chunk: those that mention a matched entity (direct), and those that mention an entity one `RELATED` edge away from it (neighbour,
with the chunk the edge was written from). An entity that more than `GRAPH_MAX_ENTITY_CHUNKS` chunks mention ties too much of the corpus together
to say anything ("nestjs"): it is not followed. The reader has no `pool` (only `merge()` receives it) and returns every hit, which the cap bounds.

Neo4j is a derived index and may hold chunks Postgres has since soft-deleted, so the reader says nothing about liveness and does not count: one
row per (chunk, entity of the question, relation), and `GraphRagPlanning.merge()` counts the distinct entities after asking Postgres which
chunks, and which relation sources, are live. A failure of the driver is `GraphUnavailableError` with no query text (D8).
"""

from collections.abc import Sequence
from typing import Protocol

from neo4j import AsyncDriver, AsyncManagedTransaction

from app.core.graph_db import guarded
from app.services.retrievals.strategies import RankedId

# Kept at 60 after R3's checkpoint on the full graph (docs/features/RAG-6.11/verification.md): 72 of 11,343 entities have more mentions and are
# not followed. Read on the 5 RAG-3.6 sample questions only, never the golden dataset. Not a setting: changing it changes what a score means
# (P2), so every eval run records it.
GRAPH_MAX_ENTITY_CHUNKS = 60
# Relations followed from a matched entity. One: the recall of two is paid for in noise (ADR-149).
GRAPH_DEPTH = 1


class GraphReading(Protocol):
    """What `GraphRagPlanning` needs of a reader; tests pass a fake with the same member."""

    async def read(self, entities: Sequence[str]) -> list[RankedId]: ...


class GraphReader:
    _KNOWN = (
        "UNWIND $names AS name MATCH (e:Entity {name: name}) "
        "WHERE COUNT { (e)<-[:MENTIONS]-() } <= $cap "
    )
    DIRECT = (
        _KNOWN + "MATCH (c:Chunk)-[:MENTIONS]->(e) RETURN c.id AS id, e.name AS entity"
    )
    NEIGHBOURS = (
        _KNOWN + "MATCH (e)-[r:RELATED]-(n:Entity) "
        "WHERE n.name <> e.name AND COUNT { (n)<-[:MENTIONS]-() } <= $cap "
        "MATCH (c:Chunk)-[:MENTIONS]->(n) "
        "RETURN c.id AS id, r.chunk_id AS via, e.name AS entity"
    )

    def __init__(
        self, driver: AsyncDriver, max_entity_chunks: int = GRAPH_MAX_ENTITY_CHUNKS
    ) -> None:
        self._driver = driver
        self._cap = max_entity_chunks

    async def read(self, entities: Sequence[str]) -> list[RankedId]:
        """The chunks the entities lead to, direct and one relation away; empty when none of them is in the graph (or all are too common)."""
        if not entities:
            return []
        names = list(entities)

        async def work(tx: AsyncManagedTransaction) -> list[RankedId]:
            direct = [
                RankedId(record["id"], 0, record["entity"])
                async for record in await tx.run(
                    self.DIRECT, names=names, cap=self._cap
                )
            ]
            neighbours = [
                RankedId(record["id"], 1, record["entity"], record["via"])
                async for record in await tx.run(
                    self.NEIGHBOURS, names=names, cap=self._cap
                )
            ]
            return direct + neighbours

        async def run() -> list[RankedId]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        return await guarded(run)
