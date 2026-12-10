"""RetrievalService on a real Postgres with fake embeddings (the Ollama boundary). Task: RAG-4.2.

Each test has its own database (`unseeded_session_factory`), because the service reads what is committed.
"""

import logging

import httpx
import pytest
from langchain_core.embeddings import Embeddings
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.models import Chunk, Document
from app.services.chat.retrieval import RetrievalService

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
QUESTION = "a question that must stay out of the logs"


def one_hot(position: int, weight: float = 1.0) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[position] = weight
    return vector


class FakeEmbeddings(Embeddings):
    """Returns a fixed vector for any question, or raises what Ollama's client would."""

    def __init__(self, vector: list[float], error: Exception | None = None) -> None:
        self._vector = vector
        self._error = error

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError

    async def aembed_query(self, text: str) -> list[float]:
        if self._error is not None:
            raise self._error
        return self._vector


async def add_document(factory: Factory, path: str, *, deleted: bool = False) -> str:
    async with factory() as session, session.begin():
        document = Document(
            source_path=path, title=path, content_hash="0" * 64, deleted=deleted
        )
        session.add(document)
        await session.flush()
        return document.id


async def add_chunk(
    factory: Factory,
    document_id: str,
    index: int,
    embedding: list[float],
    *,
    deleted: bool = False,
    metadata: dict[str, object] | None = None,
) -> str:
    async with factory() as session, session.begin():
        chunk = Chunk(
            document_id=document_id,
            chunk_index=index,
            content=f"chunk {index}",
            embedding=embedding,
            chunk_metadata=metadata if metadata is not None else {},
            deleted=deleted,
        )
        session.add(chunk)
        await session.flush()
        return chunk.id


def service(factory: Factory, vector: list[float]) -> RetrievalService:
    return RetrievalService(factory, FakeEmbeddings(vector), DIMENSION)


async def test_the_nearest_chunks_come_first_and_k_caps_the_result(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    for index in range(3):
        await add_chunk(unseeded_session_factory, document_id, index, one_hot(index))
    # Mostly the second axis, a little of the first: chunk 1 is nearest, chunk 0 next.
    query = one_hot(1)
    query[0] = 0.1

    found = await service(unseeded_session_factory, query).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 1", "chunk 0"]


async def test_each_chunk_carries_its_cosine_distance_nearest_first(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    # Orthogonal to the query first, so the order below comes from the distance and not from the insert order.
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(1))
    await add_chunk(unseeded_session_factory, document_id, 1, one_hot(0))

    found = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 1", "chunk 0"]
    assert [chunk.distance for chunk in found] == pytest.approx([0.0, 1.0])


async def test_a_chunk_carries_its_file_and_heading_path(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "techniques/caching.md")
    await add_chunk(
        unseeded_session_factory,
        document_id,
        0,
        one_hot(0),
        metadata={"headings": ["Caching", "Cache manager"]},
    )

    (found,) = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert (found.source_path, found.headings) == (
        "techniques/caching.md",
        ("Caching", "Cache manager"),
    )


async def test_a_chunk_without_a_heading_path_has_an_empty_one(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(0))

    (found,) = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert found.headings == ()


async def test_a_deleted_chunk_and_a_chunk_of_a_deleted_document_are_never_returned(
    unseeded_session_factory: Factory,
) -> None:
    live = await add_document(unseeded_session_factory, "live.md")
    gone = await add_document(unseeded_session_factory, "gone.md", deleted=True)
    # Both unwanted chunks are the very nearest to the query.
    await add_chunk(unseeded_session_factory, live, 0, one_hot(0), deleted=True)
    await add_chunk(unseeded_session_factory, gone, 1, one_hot(0))
    kept = await add_chunk(unseeded_session_factory, live, 2, one_hot(1))

    found = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert [chunk.chunk_id for chunk in found] == [kept]


async def test_an_empty_corpus_gives_an_empty_list(
    unseeded_session_factory: Factory,
) -> None:
    assert await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5) == []


async def test_ollama_being_down_is_a_503_that_never_logs_the_question(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    embeddings = FakeEmbeddings(one_hot(0), error=httpx.ConnectError("refused"))

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await RetrievalService(unseeded_session_factory, embeddings, DIMENSION).search(
            QUESTION, 5
        )

    assert QUESTION not in caplog.text
    assert "ConnectError" in caplog.text


async def test_postgres_being_down_is_a_503_that_never_logs_the_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Port 1 has no listener, so the connection is refused as it is when Postgres is stopped.
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    down = service(async_sessionmaker(engine), one_hot(0))

    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
            await down.search(QUESTION, 5)
    finally:
        await engine.dispose()

    assert QUESTION not in caplog.text
    assert "database is down" in caplog.text


async def test_an_unexpected_error_is_not_turned_into_a_503(
    unseeded_session_factory: Factory,
) -> None:
    embeddings = FakeEmbeddings(one_hot(0), error=KeyError("bug"))

    with pytest.raises(KeyError):
        await RetrievalService(unseeded_session_factory, embeddings, DIMENSION).search(
            QUESTION, 5
        )


async def test_an_embedding_of_the_wrong_length_is_a_bug_not_a_503(
    unseeded_session_factory: Factory,
) -> None:
    # The embedding model and VECTOR_DIMENSION disagree: a configuration bug that must not read as "Ollama is down".
    short = [0.1] * (DIMENSION - 1)

    with pytest.raises(RuntimeError, match="VECTOR_DIMENSION"):
        await service(unseeded_session_factory, short).search(QUESTION, 5)
