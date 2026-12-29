"""Writes an ingested file to `documents` and `chunks`. Tasks: RAG-3.4 (ADR-120), RAG-3.5 (ADR-121).

It owns a short session per call and commits itself. This departs from "services flush, routes commit": the consumer is a
long-running command with no route, and a session held while a file is embedded would hold a connection for nothing, as
in `RetrievalService`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import create_session_factory
from app.models import Chunk, Document, File
from app.schemas.embedding.document_events import UPLOAD_MIME_TYPE
from app.services.embedding.chunking import ChunkDraft

# What "Postgres is down" looks like, as in `RetrievalService`: anything else (a missing table, a wrong vector length) is a
# bug and must surface as itself.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)
# SQLSTATE classes that blame the values sent: 22 data exception (a NaN in a vector), 54 program limit exceeded.
_DOCUMENT_ERROR_CLASSES = frozenset({"22", "54"})
# pgvector keeps the dimension of a `vector(n)` column as its type modifier.
_COLUMN_DIMENSION = text(
    "select atttypmod from pg_attribute where attrelid = to_regclass('chunks') and attname = 'embedding'"
)


class StoreUnavailableError(Exception):
    """Postgres cannot be reached. The text names the setting and the error class, never the URL."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(
            f"cannot reach the database (DATABASE_URL): {type(error).__name__}"
        )


class DocumentRejectedError(Exception):
    """Postgres refuses this file's data, so storing it again would fail again. The text never carries the data."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"the database rejects its data (SQLSTATE {sqlstate})")


@dataclass(frozen=True)
class StoredFile:
    content_hash: str
    # Soft-deleted: no event revives or changes it (ADR-121).
    deleted: bool


class DocumentStore(Protocol):
    async def find(self, source_path: str) -> StoredFile | None:
        """What is stored for the path, soft-deleted included, or None when the path is not stored."""
        ...

    async def save(
        self,
        source_path: str,
        content_hash: str,
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[list[float]],
    ) -> None:
        """Store the file and its chunks, all or nothing. `embeddings[i]` belongs to `drafts[i]`.

        A live document of this path is replaced: it keeps its id and its old chunks are soft-deleted.
        """
        ...

    async def read_upload(self, file_id: str, source_path: str) -> bytes | None:
        """The bytes of an admin upload (RAG-7.1, ADR-152), or None when no live row of that id, name and type holds them."""
        ...

    async def close(self) -> None: ...


class SqlDocumentStore:
    """`DocumentStore` on Postgres. It owns the engine it is given and disposes it on `close`."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._session_factory = create_session_factory(engine)

    async def find(self, source_path: str) -> StoredFile | None:
        # WHY: no `deleted` filter, unlike every other query (RAG-3.4): the unique index on `source_path` covers
        # soft-deleted rows too (ADR-112), so filtering them out would make the insert fail on every restart.
        statement = select(Document.content_hash, Document.deleted).where(
            Document.source_path == source_path
        )
        try:
            async with self._session_factory() as session:
                row = (await session.execute(statement)).one_or_none()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        return None if row is None else StoredFile(row.content_hash, row.deleted)

    async def save(
        self,
        source_path: str,
        content_hash: str,
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[list[float]],
    ) -> None:
        # The chunker's headings do not say their level; the first one a file has is its title in the NestJS docs.
        title = next((draft.headings[0] for draft in drafts if draft.headings), None)
        # A soft-deleted document is not selected, so saving over one hits the unique index on `source_path` (ADR-112)
        # and raises: the consumer never asks for that, and it must not bring one back (ADR-121).
        # Locked until the commit: a second writer of the same file (a rebalance, a consumer run by hand) waits, and
        # then replaces this version. Without it, both would leave their chunks live.
        live_document = (
            select(Document)
            .where(Document.source_path == source_path, Document.deleted.is_(False))
            .with_for_update()
        )
        try:
            # One transaction: a file is never half stored, and never left between two versions.
            async with self._session_factory() as session, session.begin():
                document = (await session.execute(live_document)).scalar_one_or_none()
                if document is None:
                    document = Document(source_path=source_path)
                    session.add(document)
                else:
                    # Flagged, not removed (convention 4): a chat answer may cite them (ADR-113).
                    await session.execute(
                        update(Chunk)
                        .where(
                            Chunk.document_id == document.id, Chunk.deleted.is_(False)
                        )
                        .values(deleted=True)
                    )
                document.title = title
                document.content_hash = content_hash
                # Gives a new document its id before the chunks point at it.
                await session.flush()
                session.add_all(
                    Chunk(
                        document_id=document.id,
                        chunk_index=draft.chunk_index,
                        content=draft.content,
                        embedding=embedding,
                        chunk_metadata={"headings": list(draft.headings)},
                    )
                    for draft, embedding in zip(drafts, embeddings, strict=True)
                )
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        except DBAPIError as error:
            sqlstate: str | None = getattr(error.orig, "sqlstate", None)
            if sqlstate is None or sqlstate[:2] not in _DOCUMENT_ERROR_CLASSES:
                raise
            # A column of another size refuses every file with the same class of error. That is a configuration bug:
            # skipping would commit the whole corpus away.
            if not await self._fits_column(embeddings):
                raise
            raise DocumentRejectedError(sqlstate) from error

    async def read_upload(self, file_id: str, source_path: str) -> bytes | None:
        # The name and the type are asked too: a client may own an image of the same name (`/files` takes any name).
        statement = select(File.content).where(
            File.id == file_id,
            File.name == source_path,
            File.mime_type == UPLOAD_MIME_TYPE,
            File.deleted.is_(False),
        )
        try:
            async with self._session_factory() as session:
                return (await session.execute(statement)).scalar_one_or_none()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

    async def _fits_column(self, embeddings: Sequence[list[float]]) -> bool:
        try:
            async with self._session_factory() as session:
                dimension = (await session.execute(_COLUMN_DIMENSION)).scalar_one()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        return all(len(vector) == dimension for vector in embeddings)

    async def close(self) -> None:
        await self._engine.dispose()
