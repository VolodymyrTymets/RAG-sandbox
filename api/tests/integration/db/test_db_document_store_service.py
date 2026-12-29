"""SqlDocumentStore on a real Postgres. Tasks: RAG-3.4, RAG-3.5.

Each test has its own database (`unseeded_database_url`), because the store commits.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings
from utils.events import FakeEventConsumer

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory, utc_now
from app.core.events import ConsumedEvent
from app.models import (
    Account,
    ChatMessage,
    ChatMessageSource,
    ChatSession,
    Chunk,
    Document,
    File,
)
from app.schemas.embedding.document_events import UPLOAD_MIME_TYPE
from app.services.embedding.chunking import ChunkDraft, MarkdownChunker
from app.services.embedding.document_consumer import DocumentConsumerService
from app.services.embedding.document_store import (
    DocumentRejectedError,
    SqlDocumentStore,
    StoredFile,
    StoreUnavailableError,
)
from app.services.retrievals.service import RetrievalService

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
HASH = "a" * 64
PATH = "techniques/caching.md"


def vector(first: float) -> list[float]:
    return [first] + [0.0] * (DIMENSION - 1)


def draft(index: int, *headings: str) -> ChunkDraft:
    return ChunkDraft(PATH, index, headings, f"text {index}")


class FakeQueryEmbeddings(FakeEmbeddings):
    """The search side of the fake: the same fixed vector for any question."""

    async def aembed_query(self, text: str) -> list[float]:
        return self._vector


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


async def test_nothing_is_found_until_the_file_is_stored(
    store: SqlDocumentStore,
) -> None:
    # Act
    before = await store.find(PATH)
    await store.save(PATH, HASH, [], [])

    # Assert
    assert (before, await store.find(PATH)) == (None, StoredFile(HASH, deleted=False))


async def test_a_soft_deleted_file_still_counts_as_stored(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: its row still holds the unique `source_path` (ADR-112).
    async with factory() as session, session.begin():
        session.add(Document(source_path=PATH, content_hash=HASH, deleted=True))

    # Act / Assert
    assert await store.find(PATH) == StoredFile(HASH, deleted=True)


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
        await store.find(PATH)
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


NEW_HASH = "b" * 64


async def store_old_version(store: SqlDocumentStore) -> None:
    await store.save(
        PATH, HASH, [draft(0, "Old"), draft(1, "Old")], [vector(1.0), vector(0.5)]
    )


def new_draft(index: int, *headings: str) -> ChunkDraft:
    return ChunkDraft(PATH, index, headings, f"new text {index}")


def live_and_deleted(chunks: list[Chunk]) -> tuple[list[str], list[str]]:
    return (
        sorted(c.content for c in chunks if not c.deleted),
        sorted(c.content for c in chunks if c.deleted),
    )


async def test_a_changed_file_keeps_its_row_and_gets_new_chunks(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    await store_old_version(store)
    long_ago = datetime(2000, 1, 1)
    async with factory() as session, session.begin():
        await session.execute(update(Document).values(updated_at=long_ago))
    (before,), _chunks = await rows(factory)

    # Act
    await store.save(PATH, NEW_HASH, [new_draft(0, "New")], [vector(0.25)])

    # Assert
    (after,), chunks = await rows(factory)
    assert (after.id, after.content_hash, after.title) == (before.id, NEW_HASH, "New")
    assert after.updated_at is not None and after.updated_at > long_ago
    assert live_and_deleted(chunks) == (["new text 0"], ["text 0", "text 1"])
    (live,) = [c for c in chunks if not c.deleted]
    assert (live.document_id, live.chunk_index, live.chunk_metadata) == (
        after.id,
        0,
        {"headings": ["New"]},
    )


async def test_a_new_version_without_chunks_leaves_no_live_chunk(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    await store_old_version(store)

    # Act
    await store.save(PATH, NEW_HASH, [], [])

    # Assert
    (document,), chunks = await rows(factory)
    assert (document.content_hash, document.title) == (NEW_HASH, None)
    assert live_and_deleted(chunks) == ([], ["text 0", "text 1"])


async def test_a_replacement_that_cannot_be_written_keeps_the_old_version(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    await store_old_version(store)

    # Act: the second vector is too short for the column.
    with pytest.raises(DBAPIError):
        await store.save(
            PATH, NEW_HASH, [new_draft(0), new_draft(1)], [vector(1.0), [1.0]]
        )

    # Assert
    (document,), chunks = await rows(factory)
    assert (document.content_hash, document.title) == (HASH, "Old")
    assert live_and_deleted(chunks) == (["text 0", "text 1"], [])


async def test_a_replacement_the_database_rejects_keeps_the_old_version(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    await store_old_version(store)

    # Act
    with pytest.raises(DocumentRejectedError):
        await store.save(PATH, NEW_HASH, [new_draft(0)], [vector(float("nan"))])

    # Assert
    (document,), chunks = await rows(factory)
    assert document.content_hash == HASH
    assert live_and_deleted(chunks) == (["text 0", "text 1"], [])


async def test_replacing_one_file_leaves_the_others_alone(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    await store_old_version(store)
    await store.save("other.md", HASH, [draft(7)], [vector(1.0)])

    # Act
    await store.save(PATH, NEW_HASH, [new_draft(0)], [vector(1.0)])

    # Assert
    _documents, chunks = await rows(factory)
    assert live_and_deleted(chunks) == (["new text 0", "text 7"], ["text 0", "text 1"])


async def test_a_cited_chunk_is_replaced_and_its_citation_stays(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: an answer built from the first chunk of the old version.
    await store_old_version(store)
    _documents, old_chunks = await rows(factory)
    async with factory() as session, session.begin():
        account = Account(last_login_at=utc_now())
        session.add(account)
        await session.flush()
        chat = ChatSession(account_id=account.id)
        session.add(chat)
        await session.flush()
        message = ChatMessage(session_id=chat.id, role="assistant", content="answer")
        session.add(message)
        await session.flush()
        session.add(
            ChatMessageSource(message_id=message.id, chunk_id=old_chunks[0].id, rank=1)
        )

    # Act
    await store.save(PATH, NEW_HASH, [new_draft(0)], [vector(1.0)])

    # Assert
    async with factory() as session:
        source = (await session.execute(select(ChatMessageSource))).scalar_one()
        cited = await session.get_one(Chunk, source.chunk_id)
    assert (cited.id, cited.deleted, source.deleted) == (old_chunks[0].id, True, False)


async def test_a_search_after_a_replacement_finds_only_the_new_chunks(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: the old chunk is the nearer one to the question.
    await store.save(PATH, HASH, [draft(0)], [vector(1.0)])
    await store.save(PATH, NEW_HASH, [new_draft(0)], [vector(0.5)])
    search = RetrievalService(factory, FakeQueryEmbeddings(vector(1.0)), DIMENSION)

    # Act
    found = await search.search("question", 5)

    # Assert
    assert [chunk.content for chunk in found] == ["new text 0"]


async def test_saving_over_a_soft_deleted_file_raises_and_changes_nothing(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange
    async with factory() as session, session.begin():
        session.add(Document(source_path=PATH, content_hash=HASH, deleted=True))

    # Act: a bug in the caller, so it is not mapped to a skip.
    with pytest.raises(IntegrityError):
        await store.save(PATH, NEW_HASH, [new_draft(0)], [vector(1.0)])

    # Assert
    (document,), chunks = await rows(factory)
    assert (document.content_hash, document.deleted, chunks) == (HASH, True, [])


async def wait_until_a_query_is_blocked(factory: Factory) -> None:
    statement = text(
        "select count(*) from pg_stat_activity "
        "where datname = current_database() and wait_event_type = 'Lock'"
    )
    async with asyncio.timeout(5):
        while True:
            # A new session each time: one transaction would keep showing its first view of the statistics.
            async with factory() as session:
                if (await session.execute(statement)).scalar_one():
                    return
            await asyncio.sleep(0.01)


async def test_two_replacements_of_one_file_never_leave_two_live_versions(
    store: SqlDocumentStore, factory: Factory
) -> None:
    # Arrange: another writer is part way through replacing the file, as a second consumer would be.
    await store_old_version(store)
    async with factory() as other, other.begin():
        document = (
            await other.execute(
                select(Document).where(Document.source_path == PATH).with_for_update()
            )
        ).scalar_one()
        document.content_hash = "c" * 64
        await other.execute(
            update(Chunk).where(Chunk.document_id == document.id).values(deleted=True)
        )
        other.add(
            Chunk(
                document_id=document.id,
                chunk_index=0,
                content="their text 0",
                embedding=vector(1.0),
                chunk_metadata={},
            )
        )
        await other.flush()

        # Act: ours starts before theirs commits.
        ours = asyncio.create_task(
            store.save(PATH, NEW_HASH, [new_draft(0)], [vector(1.0)])
        )
        await wait_until_a_query_is_blocked(factory)
    await ours

    # Assert
    (after,), chunks = await rows(factory)
    assert after.content_hash == NEW_HASH
    assert live_and_deleted(chunks)[0] == ["new text 0"]


UPLOAD_PATH = "uploads/notes.md"


async def add_file(
    factory: Factory,
    *,
    name: str = UPLOAD_PATH,
    mime_type: str = UPLOAD_MIME_TYPE,
    deleted: bool = False,
    content: bytes = b"# Notes\n",
) -> str:
    async with factory() as session, session.begin():
        account = Account(last_login_at=utc_now())
        session.add(account)
        await session.flush()
        file = File(
            name=name,
            mime_type=mime_type,
            size=len(content),
            created_by_id=account.id,
            content=content,
            deleted=deleted,
        )
        session.add(file)
        await session.flush()
        return file.id


async def test_read_upload_returns_the_bytes_of_a_live_upload(
    store: SqlDocumentStore, factory: Factory
) -> None:
    file_id = await add_file(factory)

    assert await store.read_upload(file_id, UPLOAD_PATH) == b"# Notes\n"


@pytest.mark.parametrize(
    ("name", "mime_type", "deleted"),
    [
        ("uploads/other.md", UPLOAD_MIME_TYPE, False),
        (UPLOAD_PATH, "image/png", False),
        (UPLOAD_PATH, UPLOAD_MIME_TYPE, True),
    ],
    ids=["another name", "an image", "soft-deleted"],
)
async def test_read_upload_ignores_a_row_that_is_not_that_upload(
    store: SqlDocumentStore,
    factory: Factory,
    name: str,
    mime_type: str,
    deleted: bool,
) -> None:
    file_id = await add_file(factory, name=name, mime_type=mime_type, deleted=deleted)

    assert await store.read_upload(file_id, UPLOAD_PATH) is None


async def test_read_upload_of_an_unknown_id_is_none(store: SqlDocumentStore) -> None:
    assert (
        await store.read_upload("0b5f3a52-6a62-4a3e-9d3c-5c1a0a9a4f10", UPLOAD_PATH)
        is None
    )
