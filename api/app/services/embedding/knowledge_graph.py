"""The Neo4j writer of the knowledge graph. Task: RAG-6.11 (GraphRAG).

Graph model: `(:Chunk {id})` holds a Postgres chunk id, `(:Entity {name})` a normalised entity name; `(c)-[:MENTIONS]->(e)` says a chunk
lists an entity, `(a)-[:RELATED {label, chunk_id}]->(b)` that a chunk relates two. A chunk's node, mentions and relations are written in
one transaction, so the `Chunk` node is what marks the chunk as built: a write that fails partway leaves nothing and the chunk stays
pending. Every statement is idempotent (`MERGE`), so a rerun changes nothing. Neo4j is a derived index: `remove_chunks` drops what Postgres
no longer holds live.

Every call goes through `guarded`: a driver error becomes `GraphUnavailableError` with no query text (D8).
"""

from collections.abc import Collection

from neo4j import AsyncDriver, AsyncManagedTransaction

from app.core.graph_db import guarded
from app.schemas.embedding.graph_entities import ChunkGraph


class KnowledgeGraph:
    _CONSTRAINTS = (
        "CREATE CONSTRAINT entity_name IF NOT EXISTS FOR (e:Entity) REQUIRE e.name IS UNIQUE",
        "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
    )

    def __init__(self, driver: AsyncDriver) -> None:
        self._driver = driver

    async def ensure_schema(self) -> None:
        async def run() -> None:
            async with self._driver.session() as session:
                for statement in self._CONSTRAINTS:
                    await (await session.run(statement)).consume()

        await guarded(run)

    async def write_chunk(self, chunk_id: str, graph: ChunkGraph) -> None:
        """The chunk, its entities and its relations, in one transaction. A chunk with no entity still gets its node: it is built."""
        relations = [relation.model_dump() for relation in graph.relations]

        async def work(tx: AsyncManagedTransaction) -> None:
            await (await tx.run("MERGE (:Chunk {id: $id})", id=chunk_id)).consume()
            await (
                await tx.run(
                    "MATCH (c:Chunk {id: $id}) UNWIND $names AS name "
                    "MERGE (e:Entity {name: name}) MERGE (c)-[:MENTIONS]->(e)",
                    id=chunk_id,
                    names=list(graph.entities),
                )
            ).consume()
            await (
                await tx.run(
                    "UNWIND $relations AS r "
                    "MATCH (a:Entity {name: r.source}), (b:Entity {name: r.target}) "
                    "MERGE (a)-[:RELATED {label: r.label, chunk_id: $id}]->(b)",
                    id=chunk_id,
                    relations=relations,
                )
            ).consume()

        async def run() -> None:
            async with self._driver.session() as session:
                await session.execute_write(work)

        await guarded(run)

    async def built_chunk_ids(self, chunk_ids: Collection[str]) -> set[str]:
        """Which of `chunk_ids` have a node."""

        async def work(tx: AsyncManagedTransaction) -> set[str]:
            result = await tx.run(
                "MATCH (c:Chunk) WHERE c.id IN $ids RETURN c.id AS id",
                ids=list(chunk_ids),
            )
            return {record["id"] async for record in result}

        async def run() -> set[str]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        return await guarded(run)

    async def all_chunk_ids(self) -> set[str]:
        async def work(tx: AsyncManagedTransaction) -> set[str]:
            result = await tx.run("MATCH (c:Chunk) RETURN c.id AS id")
            return {record["id"] async for record in result}

        async def run() -> set[str]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        return await guarded(run)

    async def remove_chunks(self, chunk_ids: Collection[str]) -> None:
        """Drops the chunks' nodes and relations, then the entities nobody mentions any more, in one transaction."""
        ids = list(chunk_ids)

        async def work(tx: AsyncManagedTransaction) -> None:
            await (
                await tx.run(
                    "MATCH ()-[r:RELATED]->() WHERE r.chunk_id IN $ids DELETE r",
                    ids=ids,
                )
            ).consume()
            await (
                await tx.run(
                    "MATCH (c:Chunk) WHERE c.id IN $ids DETACH DELETE c", ids=ids
                )
            ).consume()
            await (
                await tx.run("MATCH (e:Entity) WHERE NOT (e)--() DETACH DELETE e")
            ).consume()

        async def run() -> None:
            async with self._driver.session() as session:
                await session.execute_write(work)

        await guarded(run)

    async def counts(self) -> dict[str, int]:
        """Nodes by kind and edges by kind: what a rerun must leave equal."""

        async def work(tx: AsyncManagedTransaction) -> dict[str, int]:
            found: dict[str, int] = {}
            for name, statement in (
                ("chunks", "MATCH (n:Chunk) RETURN count(n) AS n"),
                ("entities", "MATCH (n:Entity) RETURN count(n) AS n"),
                ("mentions", "MATCH ()-[r:MENTIONS]->() RETURN count(r) AS n"),
                ("relations", "MATCH ()-[r:RELATED]->() RETURN count(r) AS n"),
            ):
                record = await (await tx.run(statement)).single()
                found[name] = 0 if record is None else int(record["n"])
            return found

        async def run() -> dict[str, int]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        return await guarded(run)
