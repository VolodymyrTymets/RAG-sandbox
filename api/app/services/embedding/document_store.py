"""Writes an ingested file to `documents` and `chunks`. Task: RAG-3.4 (ADR-120).

It owns a short session per call and commits itself. This departs from "services flush, routes commit": the consumer is a
long-running command with no route, and a session held while a file is embedded would hold a connection for nothing, as
in `RetrievalService`.
"""

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import create_session_factory
from app.models import Chunk, Document
from app.services.embedding.chunking import ChunkDraft

# What "Postgres is down" looks like, as in `RetrievalService`: anything else (a missing table, a wrong vector length) is a
# bug and must surface as itself.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


class StoreUnavailableError(Exception):
    """Postgres cannot be reached. The text names the setting and the error class, never the URL."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(
            f"cannot reach the database (DATABASE_URL): {type(error).__name__}"
        )


class DocumentStore(Protocol):
    async def stored_hash(self, source_path: str) -> str | None:
        """The `content_hash` of the stored file, or None when the path is not stored."""
        ...

    async def save(
        self,
        source_path: str,
        content_hash: str,
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[list[float]],
    ) -> None:
        """Store the file and its chunks, all or nothing. `embeddings[i]` belongs to `drafts[i]`."""
        ...

    async def close(self) -> None: ...


class SqlDocumentStore:
    """`DocumentStore` on Postgres. It owns the engine it is given and disposes it on `close`."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._session_factory = create_session_factory(engine)

    async def stored_hash(self, source_path: str) -> str | None:
        # WHY: no `deleted` filter, unlike every other query (RAG-3.4): the unique index on `source_path` covers
        # soft-deleted rows too (ADR-112), so filtering them out would make the insert fail on every restart.
        statement = select(Document.content_hash).where(
            Document.source_path == source_path
        )
        try:
            async with self._session_factory() as session:
                return (await session.execute(statement)).scalar_one_or_none()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

    async def save(
        self,
        source_path: str,
        content_hash: str,
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[list[float]],
    ) -> None:
        # The chunker's headings do not say their level; the first one a file has is its title in the NestJS docs.
        title = next((draft.headings[0] for draft in drafts if draft.headings), None)
        document = Document(
            source_path=source_path, title=title, content_hash=content_hash
        )
        document.chunks = [
            Chunk(
                chunk_index=draft.chunk_index,
                content=draft.content,
                embedding=embedding,
                chunk_metadata={"headings": list(draft.headings)},
            )
            for draft, embedding in zip(drafts, embeddings, strict=True)
        ]
        try:
            # One transaction: a file is never half stored.
            async with self._session_factory() as session, session.begin():
                session.add(document)
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

    async def close(self) -> None:
        await self._engine.dispose()
