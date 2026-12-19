"""ChunkEmbeddingsReader on a real Postgres with pgvector. Task: RAG-6.7."""

import logging

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.models import Chunk, Document
from app.services.retrievals.mmr.embeddings_reader import ChunkEmbeddingsReader

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension


async def add_chunks(factory: Factory) -> list[str]:
    async with factory() as session, session.begin():
        document = Document(source_path="a.md", title="a", content_hash="0" * 64)
        session.add(document)
        await session.flush()
        chunks = [
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content=f"chunk {index}",
                embedding=[float(index)] + [0.5] * (DIMENSION - 1),
                deleted=index == 1,
            )
            for index in range(3)
        ]
        session.add_all(chunks)
        await session.flush()
        return [chunk.id for chunk in chunks]


async def test_the_embeddings_asked_for_come_back_by_id_as_plain_floats(
    unseeded_session_factory: Factory,
) -> None:
    ids = await add_chunks(unseeded_session_factory)

    # The second was soft-deleted: it was in the pool, so it is still read.
    found = await ChunkEmbeddingsReader(unseeded_session_factory).read(ids[:2])

    assert found == {
        ids[0]: [0.0] + [0.5] * (DIMENSION - 1),
        ids[1]: [1.0] + [0.5] * (DIMENSION - 1),
    }
    assert type(found[ids[0]][0]) is float


async def test_an_unreachable_database_is_a_503(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = create_async_engine("postgresql+asyncpg://nobody:x@127.0.0.1:1/none")
    reader = ChunkEmbeddingsReader(async_sessionmaker(engine))

    with caplog.at_level(logging.WARNING), pytest.raises(ServiceUnavailableError):
        await reader.read(["an-id"])

    assert "database is down" in caplog.text
    await engine.dispose()
