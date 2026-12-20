"""Contextual retrieval through `RetrievalService` on a real Postgres (RAG-6.9, AC1 and AC6 to AC8).

The vectors are chosen by hand: `at(x)` is closer to the question the larger `x` is, so every expected order is known.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings

from app.config import RetrievalMode, Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import ServiceUnavailableError
from app.models import Chunk, ChunkContext, Document
from app.services.retrievals.contextual_retrieval.search import (
    ContextualVectorSearch,
)
from app.services.retrievals.service import RetrievalService

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension


def at(closeness: float) -> list[float]:
    """A unit vector whose cosine similarity to the question is `closeness`."""
    return [closeness, (1 - closeness**2) ** 0.5] + [0.0] * (DIMENSION - 2)


class QueryEmbeddings(FakeEmbeddings):
    async def aembed_query(self, text: str) -> list[float]:
        return at(1.0)


@dataclass
class Stored:
    id: str
    own: float
    contextual: float | None
    context: str = "nothing"
    content: str = "text"
    section: str = "a"
    deleted: bool = False
    deleted_context: bool = False


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def store(factory: Factory, *chunks: Stored) -> None:
    async with factory() as session, session.begin():
        for chunk in chunks:
            document = Document(
                source_path=f"{chunk.section}/{chunk.id}.md", content_hash="h"
            )
            session.add(document)
            await session.flush()
            session.add(
                Chunk(
                    id=chunk.id,
                    document_id=document.id,
                    chunk_index=0,
                    content=chunk.content,
                    embedding=at(chunk.own),
                    deleted=chunk.deleted,
                )
            )
            await session.flush()
            if chunk.contextual is not None:
                session.add(
                    ChunkContext(
                        chunk_id=chunk.id,
                        context=chunk.context,
                        content=f"{chunk.context}\n\n{chunk.content}",
                        embedding=at(chunk.contextual),
                        deleted=chunk.deleted_context,
                    )
                )


def service(
    factory: Factory, *, contextual: bool = True, mode: RetrievalMode = "vector"
) -> RetrievalService:
    return RetrievalService(
        factory,
        QueryEmbeddings(at(1.0)),
        DIMENSION,
        mode=mode,
        contextual=contextual,
    )


async def test_the_order_is_the_contextual_one_and_the_distance_and_text_the_chunks(
    factory: Factory,
) -> None:
    await store(factory, Stored("x", 0.9, 0.2), Stored("y", 0.5, 0.8))

    found = await service(factory).search("q", 5)

    assert [chunk.chunk_id for chunk in found] == ["y", "x"]
    assert [chunk.content for chunk in found] == ["text", "text"]
    assert [round(chunk.distance, 4) for chunk in found] == [0.5, 0.1]


async def test_with_the_setting_off_the_contexts_are_not_read(
    factory: Factory,
) -> None:
    await store(factory, Stored("x", 0.9, 0.2), Stored("y", 0.5, 0.8))

    found = await service(factory, contextual=False).search("q", 5)

    assert [chunk.chunk_id for chunk in found] == ["x", "y"]


async def test_the_keyword_ranking_reads_the_context_in_hybrid_mode(
    factory: Factory,
) -> None:
    # Only the context of `y` holds the word asked for; by the vectors `x` is first.
    await store(
        factory,
        Stored("x", 0.9, 0.9),
        Stored("y", 0.5, 0.5, context="About interceptors."),
    )

    found = await service(factory, mode="hybrid").search("interceptor", 5)
    off = await service(factory, mode="hybrid", contextual=False).search(
        "interceptor", 5
    )

    assert [chunk.chunk_id for chunk in found] == ["y", "x"]
    assert [chunk.chunk_id for chunk in off] == ["x", "y"]


async def test_dead_chunks_are_left_out_and_equal_distances_come_by_id(
    factory: Factory,
) -> None:
    await store(
        factory,
        Stored("b", 0.5, 0.5),
        Stored("a", 0.5, 0.5),
        Stored("dead", 0.9, 0.9, deleted=True),
    )

    found = await service(factory).search("q", 5)

    assert [chunk.chunk_id for chunk in found] == ["a", "b"]


async def test_the_section_filter_applies(factory: Factory) -> None:
    await store(
        factory,
        Stored("x", 0.9, 0.9, section="graphql"),
        Stored("y", 0.5, 0.5, section="cli"),
    )

    async with factory() as session:
        rows = await ContextualVectorSearch().rank(session, "q", at(1.0), 5, "cli")

    assert [row.id for row in rows] == ["y"]


@pytest.mark.parametrize(
    "uncovered",
    [Stored("y", 0.5, None), Stored("y", 0.5, 0.5, deleted_context=True)],
    ids=["no row", "deleted row"],
)
async def test_a_live_chunk_without_a_context_is_a_503_that_names_the_command(
    factory: Factory, uncovered: Stored, caplog: pytest.LogCaptureFixture
) -> None:
    await store(factory, Stored("x", 0.9, 0.9), uncovered)

    with caplog.at_level(logging.WARNING), pytest.raises(ServiceUnavailableError):
        await service(factory).search("q", 5)

    assert "--build-contextual-chunks" in caplog.text
