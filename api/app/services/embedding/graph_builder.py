"""Builds the knowledge graph from the live chunks. Task: RAG-6.11 (GraphRAG).

As `ContextualChunkBuilder`: own short sessions, resumable. A chunk is pending while it has no `Chunk` node in Neo4j; each extraction is in
the entity cache as soon as it is written, so a stop loses at most the chunk in flight. Before building, nodes of chunks that are no longer live
(soft-deleted chunk or document) are removed. With no extractor (the eval's mode) every chunk must be in the cache.

A chunk the model could not read twice stops the build and names the file and chunk index, unless `skip_failed`: then it is marked `failed` in
the cache, counted and left out of the graph. A `failed` marker already in the cache counts as built (`retry_failed` asks the model again).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import Row, exists, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Chunk, Document
from app.schemas.embedding.graph_entities import ChunkGraph
from app.services.embedding.document_store import StoreUnavailableError
from app.services.embedding.entity_cache import EntityCache
from app.services.embedding.entity_extractor import (
    NUM_PREDICT,
    PROMPT_VERSION,
    RETRY_SEED,
    RETRY_TEMPERATURE,
    EntityExtractor,
    ExtractionFailed,
)
from app.services.embedding.knowledge_graph import KnowledgeGraph

logger = logging.getLogger(__name__)

_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)
BUILD_COMMAND = "python -m app.cli --build-graph"


class GraphBuildError(Exception):
    """The build cannot go on. The text names the file, the chunk index and what to do, never the chunk's text."""


class ModelUnloading(Protocol):
    async def unload(self) -> None: ...


@dataclass(frozen=True)
class GraphSummary:
    chunks: int
    # Extracted by the model in this run; the rest came from the cache.
    extracted: int
    # Chunks the model could not read, left out of the graph (counted from the cache too).
    failed: int
    removed: int
    # "<file>, chunk <index>" of each chunk this run marked failed (`--skip-failed`): the cache keeps only a hash, so this is the one place they are named.
    newly_failed: tuple[str, ...] = ()


class GraphBuilder:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        graph: KnowledgeGraph,
        cache: EntityCache,
        *,
        extractor: EntityExtractor | None,
        model: str,
        unloader: ModelUnloading | None = None,
        unload_every: int = 200,
        skip_failed: bool = False,
        retry_failed: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._graph = graph
        self._cache = cache
        # `None` is the eval's mode: every chunk must be in the cache, and no model is called.
        self._extractor = extractor
        # `OLLAMA_LLM_MODEL`: part of the cache key.
        self._model = model
        self._unloader = unloader
        self._unload_every = unload_every
        self._skip_failed = skip_failed
        self._retry_failed = retry_failed
        self._asked = 0

    async def build(self) -> GraphSummary:
        await self._graph.ensure_schema()
        removed = await self._remove_dead()
        documents = await self._documents()
        chunks = extracted = failed = 0
        newly_failed: list[str] = []
        for number, document in enumerate(documents, start=1):
            built, new, bad, named = await self._build_document(
                document.id, document.source_path
            )
            chunks += built
            extracted += new
            failed += bad
            newly_failed += named
            logger.info(
                "graph: file %d of %d done (%s), %d chunks so far",
                number,
                len(documents),
                document.source_path,
                chunks,
            )
        return GraphSummary(chunks, extracted, failed, removed, tuple(newly_failed))

    async def _documents(self) -> Sequence[Row[str, str]]:
        statement = (
            select(Document.id, Document.source_path)
            .where(
                Document.deleted.is_(False),
                exists().where(
                    Chunk.document_id == Document.id, Chunk.deleted.is_(False)
                ),
            )
            .order_by(Document.source_path)
        )
        try:
            async with self._session_factory() as session:
                return (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

    async def _remove_dead(self) -> int:
        """Drops the graph's chunks that Postgres no longer holds live, and the entities left with no mention."""
        statement = (
            select(Chunk.id)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.deleted.is_(False), Document.deleted.is_(False))
        )
        try:
            async with self._session_factory() as session:
                live = set((await session.execute(statement)).scalars().all())
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        dead = await self._graph.all_chunk_ids() - live
        if dead:
            await self._graph.remove_chunks(dead)
        return len(dead)

    async def _build_document(
        self, document_id: str, source_path: str
    ) -> tuple[int, int, int, list[str]]:
        """The chunks written, the ones the model extracted, the ones left out as failed and the names of those this run marked, for one file."""
        statement = (
            select(Chunk.id, Chunk.content, Chunk.chunk_index)
            .where(Chunk.document_id == document_id, Chunk.deleted.is_(False))
            .order_by(Chunk.chunk_index)
        )
        try:
            async with self._session_factory() as session:
                rows = (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        built = await self._graph.built_chunk_ids([row.id for row in rows])
        stored = extracted = failed = 0
        named: list[str] = []
        for row in rows:
            if row.id in built:
                continue
            key = EntityCache.key(
                model=self._model,
                prompt_version=PROMPT_VERSION,
                num_predict=NUM_PREDICT,
                retry_temperature=RETRY_TEMPERATURE,
                retry_seed=RETRY_SEED,
                source_path=source_path,
                chunk=row.content,
            )
            graph, asked = await self._graph_of(key, source_path, row)
            if graph is None:
                failed += 1
                if asked:
                    name = f"{source_path}, chunk {row.chunk_index}"
                    named.append(name)
                    logger.warning("graph: left out as failed: %s", name)
                continue
            extracted += asked
            await self._graph.write_chunk(row.id, graph)
            stored += 1
        return stored, extracted, failed, named

    async def _graph_of(
        self, key: str, source_path: str, row: Row[str, str, int]
    ) -> tuple[ChunkGraph | None, int]:
        """The chunk's graph (or `None` for a failed chunk) and 1 when the model was asked."""
        known = self._cache.has(key)
        if known and not (self._retry_failed and self._cache.is_failed(key)):
            return self._cache.get(key), 0
        where = f"{source_path}, chunk {row.chunk_index}"
        if self._extractor is None:
            raise GraphBuildError(
                f"no cached entities for a chunk of {where}: run `{BUILD_COMMAND}` first"
            )
        await self._unload_when_due()
        try:
            graph = await self._extractor.extract(source_path, row.content)
        except ExtractionFailed:
            if not self._skip_failed:
                raise GraphBuildError(
                    f"the model could not read its own reply twice for {where}: rerun with --skip-failed to leave the chunk out"
                ) from None
            self._cache.put_failed(key)
            return None, 1
        self._cache.put(key, graph)
        return graph, 1

    async def _unload_when_due(self) -> None:
        """Frees what Ollama keeps for earlier prompts every `unload_every` calls (R0 of RAG-6.9, rule P4)."""
        self._asked += 1
        if self._unloader is not None and self._asked % self._unload_every == 0:
            await self._unloader.unload()
