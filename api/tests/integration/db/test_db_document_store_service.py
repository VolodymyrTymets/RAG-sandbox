"""SqlDocumentStore on a real Postgres. Task: RAG-3.4.

Each test has its own database (`unseeded_database_url`), because the store commits.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings
from utils.events import FakeEventConsumer

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.core.events import ConsumedEvent
from app.models import Chunk, Document
from app.services.embedding.chunking import ChunkDraft, MarkdownChunker
from app.services.embedding.document_consumer import DocumentConsumerService
from app.services.embedding.document_store import (
    DocumentRejectedError,
    SqlDocumentStore,
    StoreUnavailableError,
)

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
HASH = "a" * 64
PATH = "techniques/caching.md"


def vector(first: float) -> list[float]:
    return [first] + [0.0] * (DIMENSION - 1)


def draft(index: int, *headings: str) -> ChunkDraft:
    return ChunkDraft(PATH, index, headings, f"text {index}")


@pytest.fixture
async def store(unseeded_database_url: str) -> AsyncIterator[SqlDocumentStore]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    store = SqlDocumentStore(engine)
    try:
        yield store
    finally:
        await store.close()


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    # A second engine on the same database: what a test reads here is what the store committed.
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def rows(factory: Factory) -> tuple[list[Document], list[Chunk]]:
    async with factory() as session:
        documents = (await session.execute(select(Document))).scalars().all()
        chunks = (
            (await session.execute(select(Chunk).order_by(Chunk.chunk_index)))
            .scalars()
            .all()
        )
    return list(documents), list(chunks)


async def test_a_file_is_stored_with_its_chunks_and_embeddings(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Act
    await store.save(
        PATH,
        HASH,
        [draft(0, "Caching"), draft(1, "Caching", "Setup")],
        [vector(1.0), vector(0.5)],
    )

    # Assert
    (document,), chunks = await rows(factory)
    assert (document.source_path, document.content_hash, document.title) == (
        PATH,
        HASH,
        "Caching",
    )
    assert document.deleted is False
    assert [
        (c.document_id, c.chunk_index, c.content, c.chunk_metadata, c.parent_id)
        for c in chunks
    ] == [
        (document.id, 0, "text 0", {"headings": ["Caching"]}, None),
        (document.id, 1, "text 1", {"headings": ["Caching", "Setup"]}, None),
    ]
    assert [list(c.embedding) for c in chunks] == [vector(1.0), vector(0.5)]


async def test_the_title_is_the_first_heading_there_is_and_null_without_one(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Act
    await store.save("a.md", HASH, [draft(0), draft(1, "Later")], [vector(1.0)] * 2)
    await store.save("b.md", HASH, [draft(0)], [vector(1.0)])

    # Assert
    documents, _chunks = await rows(factory)
    assert {d.source_path: d.title for d in documents} == {
        "a.md": "Later",
        "b.md": None,
    }


async def test_a_file_with_no_chunk_is_stored_as_a_document_alone(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Act
    await store.save(PATH, HASH, [], [])

    # Assert
    documents, chunks = await rows(factory)
    assert ([d.source_path for d in documents], chunks) == ([PATH], [])


async def test_a_chunk_that_cannot_be_written_leaves_no_document(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: the second vector is too short for the column, so the insert fails.
    embeddings = [vector(1.0), [1.0]]

    # Act: a bug is not reported as an unreachable database.
    with pytest.raises(DBAPIError):
        await store.save(PATH, HASH, [draft(0), draft(1)], embeddings)

    # Assert
    assert await rows(factory) == ([], [])


async def test_the_stored_hash_is_none_until_the_file_is_stored(
    store: SqlDocumentStore,
) -> None:
    # Act
    before = await store.stored_hash(PATH)
    await store.save(PATH, HASH, [], [])

    # Assert
    assert (before, await store.stored_hash(PATH)) == (None, HASH)


async def test_a_soft_deleted_file_still_counts_as_stored(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: its row still holds the unique `source_path` (ADR-112).
    async with factory() as session, session.begin():
        session.add(Document(source_path=PATH, content_hash=HASH, deleted=True))

    # Act / Assert
    assert await store.stored_hash(PATH) == HASH


async def test_an_unreachable_database_is_named_by_its_setting_and_never_its_url() -> (
    None
):
    # Arrange: port 1 has nothing listening.
    engine = create_engine(
        Settings(database_url="postgresql+asyncpg://user:SECRET@127.0.0.1:1/db")
    )
    assert engine is not None
    store = SqlDocumentStore(engine)

    # Act
    with pytest.raises(StoreUnavailableError) as read:
        await store.stored_hash(PATH)
    with pytest.raises(StoreUnavailableError) as write:
        await store.save(PATH, HASH, [], [])
    await store.close()

    # Assert
    for raised in (read, write):
        message = str(raised.value)
        assert "DATABASE_URL" in message
        assert "SECRET" not in message
        assert "127.0.0.1" not in message


async def test_an_event_whose_path_postgres_cannot_take_is_skipped_and_committed(
    store: SqlDocumentStore, factory: Factory, tmp_path: Path
) -> None:
    # Arrange: the real store, because only Postgres refuses a NUL byte in a query parameter. Uncaught, the run would
    # end before the commit and every restart would read the same event again.
    value = f'{{"source_path":"a\\u0000b.md","content_hash":"{HASH}"}}'.encode()
    event = ConsumedEvent("document.added", 0, 0, b"a.md", value)
    consumer = FakeEventConsumer([event])
    service = DocumentConsumerService(
        consumer,
        MarkdownChunker(size=1000, overlap=200),
        tmp_path,
        store,
        FakeEmbeddings(vector(1.0)),
        dimension=DIMENSION,
        batch_size=32,
        poll_seconds=1.0,
    )

    # Act
    async with asyncio.timeout(10):
        summary = await service.run(consumer.stop)

    # Assert
    assert (summary.skipped, consumer.commits) == (1, [event])
    assert await rows(factory) == ([], [])


async def test_data_postgres_refuses_rejects_the_document_and_stores_nothing(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: pgvector refuses a NaN, and would refuse it again on every retry.
    embeddings = [vector(1.0), vector(float("nan"))]

    # Act
    with pytest.raises(DocumentRejectedError, match="SQLSTATE 22"):
        await store.save(PATH, HASH, [draft(0), draft(1)], embeddings)

    # Assert
    assert await rows(factory) == ([], [])
