"""Reads, from Neo4j, the chunks a question's entities lead to. Task: RAG-6.11 (ADR-149).

Two kinds of chunk: those that mention a matched entity (direct), and those that mention an entity one `RELATED` edge away from it (neighbour,
with the chunk the edge was written from). An entity that more than `GRAPH_MAX_ENTITY_CHUNKS` chunks mention ties too much of the corpus together
to say anything ("nestjs"): it is not followed. The reader has no `pool` (only `merge()` receives it) and returns every chunk, which the cap bounds.

Neo4j is a derived index and may hold chunks Postgres has since soft-deleted, so the reader says nothing about liveness: `GraphRagPlanning.merge()`
asks Postgres. A failure of the driver is `GraphUnavailableError` with no query text (D8).
"""

from collections.abc import Sequence
from typing import Protocol

from neo4j import AsyncDriver, AsyncManagedTransaction

from app.core.graph_db import guarded
from app.services.retrievals.strategies import RankedId

# Set from the full graph at the end of R3 (docs/features/RAG-6.11/verification.md), and recorded with every eval run. Not a setting: changing it
# changes what a score means (P2).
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
        _KNOWN + "MATCH (c:Chunk)-[:MENTIONS]->(e) "
        "RETURN c.id AS id, count(DISTINCT e) AS matched"
    )
    NEIGHBOURS = (
        _KNOWN + "MATCH (e)-[r:RELATED]-(n:Entity) "
        "WHERE n.name <> e.name AND COUNT { (n)<-[:MENTIONS]-() } <= $cap "
        "MATCH (c:Chunk)-[:MENTIONS]->(n) "
        "RETURN c.id AS id, r.chunk_id AS via, count(DISTINCT e) AS matched"
    )

    def __init__(
        self, driver: AsyncDriver, max_entity_chunks: int = GRAPH_MAX_ENTITY_CHUNKS
    ) -> None:
        self._driver = driver
        self._cap = max_entity_chunks

    @staticmethod
    def tiers(
        direct: Sequence[tuple[str, int]],
        neighbours: Sequence[tuple[str, str, int]],
    ) -> list[RankedId]:
        """Dense tiers over (direct before neighbour, more matched entities first): equal keys are one tier, a tie for the merge to break."""
        keyed: list[tuple[tuple[int, int], str, str | None]] = [
            ((0, -matched), chunk_id, None) for chunk_id, matched in direct
        ]
        keyed += [
            ((1, -matched), chunk_id, via) for chunk_id, via, matched in neighbours
        ]
        order = {
            key: tier for tier, key in enumerate(sorted({key for key, _, _ in keyed}))
        }
        return [RankedId(chunk_id, order[key], via) for key, chunk_id, via in keyed]

    async def read(self, entities: Sequence[str]) -> list[RankedId]:
        """The chunks the entities lead to, direct and one relation away; empty when none of them is in the graph (or all are too common)."""
        if not entities:
            return []
        names = list(entities)

        async def work(
            tx: AsyncManagedTransaction,
        ) -> tuple[list[tuple[str, int]], list[tuple[str, str, int]]]:
            direct = [
                (record["id"], int(record["matched"]))
                async for record in await tx.run(
                    self.DIRECT, names=names, cap=self._cap
                )
            ]
            neighbours = [
                (record["id"], record["via"], int(record["matched"]))
                async for record in await tx.run(
                    self.NEIGHBOURS, names=names, cap=self._cap
                )
            ]
            return direct, neighbours

        async def run() -> tuple[list[tuple[str, int]], list[tuple[str, str, int]]]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        direct, neighbours = await guarded(run)
        return self.tiers(direct, neighbours)
