"""`ChildChunkBuilder` on a real Postgres (RAG-6.8).

Each test has its own database (`unseeded_database_url`), because the builder commits.
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.models import Chunk, ChunkChild, Document
from app.services.embedding.child_chunks import (
    BuildSummary,
    ChildChunkBuilder,
    ChildSplitter,
)
from app.services.embedding.document_consumer import EmbeddingUnavailableError

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
VECTOR = [1.0] + [0.0] * (DIMENSION - 1)
LONG = " ".join(f"word{n}" for n in range(30))


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def builder(
    factory: Factory, embeddings: FakeEmbeddings | None = None
) -> ChildChunkBuilder:
    return ChildChunkBuilder(
        factory,
        ChildSplitter(size=40, overlap=0),
        embeddings if embeddings is not None else FakeEmbeddings(VECTOR),
        dimension=DIMENSION,
        batch_size=2,
    )


async def add_chunks(
    factory: Factory, *contents: str, path: str = "a.md", deleted: bool = False
) -> list[str]:
    async with factory() as session, session.begin():
        document = Document(source_path=path, content_hash="h", deleted=deleted)
        session.add(document)
        await session.flush()
        chunks = [
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content=content,
                embedding=VECTOR,
            )
            for index, content in enumerate(contents)
        ]
        session.add_all(chunks)
    return [chunk.id for chunk in chunks]


async def children(factory: Factory) -> list[tuple[str, int, str]]:
    async with factory() as session:
        rows = await session.execute(
            select(
                ChunkChild.parent_id, ChunkChild.chunk_index, ChunkChild.content
            ).order_by(ChunkChild.parent_id, ChunkChild.chunk_index)
        )
        return [(row.parent_id, row.chunk_index, row.content) for row in rows]


async def test_every_live_chunk_gets_children_and_a_short_one_is_its_own(
    factory: Factory,
) -> None:
    short, long = await add_chunks(factory, "short", LONG)

    summary = await builder(factory).build()

    stored = await children(factory)
    assert [row for row in stored if row[0] == short] == [(short, 0, "short")]
    pieces = [row for row in stored if row[0] == long]
    assert [row[1] for row in pieces] == list(range(len(pieces)))
    assert len(pieces) > 1
    assert " ".join(row[2] for row in pieces) == LONG
    assert summary == BuildSummary(parents=2, children=len(stored))


async def test_a_second_run_embeds_and_writes_nothing(factory: Factory) -> None:
    await add_chunks(factory, "short")
    await builder(factory).build()
    before = await children(factory)
    embeddings = FakeEmbeddings(VECTOR, error=AssertionError("must not embed"))

    summary = await builder(factory, embeddings).build()

    assert summary == BuildSummary(parents=0, children=0)
    assert await children(factory) == before


async def test_only_the_new_chunks_of_a_replaced_file_get_children(
    factory: Factory,
) -> None:
    (old,) = await add_chunks(factory, "old text")
    await builder(factory).build()
    async with factory() as session, session.begin():
        await session.execute(update(Chunk).where(Chunk.id == old).values(deleted=True))
    (new,) = await add_chunks(factory, "new text", path="b.md")

    summary = await builder(factory).build()

    assert summary == BuildSummary(parents=1, children=1)
    assert sorted(row[0] for row in await children(factory)) == sorted([old, new])


async def test_chunks_of_a_deleted_document_get_none(factory: Factory) -> None:
    await add_chunks(factory, "gone", deleted=True)

    summary = await builder(factory).build()

    assert summary == BuildSummary(parents=0, children=0)


async def test_a_chunk_replaced_while_it_was_embedded_gets_no_children(
    factory: Factory,
) -> None:
    (chunk_id,) = await add_chunks(factory, "old text")

    class Replacing(FakeEmbeddings):
        async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
            async with factory() as session, session.begin():
                await session.execute(
                    update(Chunk).where(Chunk.id == chunk_id).values(deleted=True)
                )
            return await super().aembed_documents(texts)

    summary = await builder(factory, Replacing(VECTOR)).build()

    assert summary == BuildSummary(parents=0, children=0)
    assert await children(factory) == []


async def test_more_chunks_than_one_transaction_holds_are_all_built(
    factory: Factory,
) -> None:
    await add_chunks(factory, *(f"text {n}" for n in range(130)))

    summary = await builder(factory).build()

    assert summary == BuildSummary(parents=130, children=130)


async def test_a_model_that_is_down_fails_and_leaves_nothing_half_done(
    factory: Factory,
) -> None:
    await add_chunks(factory, "short", LONG)
    embeddings = FakeEmbeddings(VECTOR, error=ConnectionError("refused"))

    with pytest.raises(EmbeddingUnavailableError):
        await builder(factory, embeddings).build()

    assert await children(factory) == []
