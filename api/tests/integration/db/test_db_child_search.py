"""Small-to-big retrieval through `RetrievalService` on a real Postgres (RAG-6.8, AC1 and AC4 to AC8).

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
from app.models import Chunk, ChunkChild, Document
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
class Parent:
    id: str
    own: float
    children: tuple[float, ...]
    path: str = "a/page.md"
    content: str = "text"
    deleted: bool = False
    deleted_document: bool = False
    deleted_children: tuple[float, ...] = ()


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def store(factory: Factory, *parents: Parent) -> None:
    async with factory() as session, session.begin():
        for parent in parents:
            document = Document(
                source_path=f"{parent.path.removesuffix('.md')}-{parent.id}.md",
                content_hash="h",
                deleted=parent.deleted_document,
            )
            session.add(document)
            await session.flush()
            session.add(
                Chunk(
                    id=parent.id,
                    document_id=document.id,
                    chunk_index=0,
                    content=parent.content,
                    embedding=at(parent.own),
                    deleted=parent.deleted,
                )
            )
            await session.flush()
            pieces = [(value, False) for value in parent.children]
            pieces += [(value, True) for value in parent.deleted_children]
            session.add_all(
                ChunkChild(
                    parent_id=parent.id,
                    chunk_index=index,
                    content="piece",
                    embedding=at(value),
                    deleted=deleted,
                )
                for index, (value, deleted) in enumerate(pieces)
            )


def service(
    factory: Factory, *, small_to_big: bool = True, mode: RetrievalMode = "vector"
) -> RetrievalService:
    return RetrievalService(
        factory,
        QueryEmbeddings(at(1.0)),
        DIMENSION,
        mode=mode,
        small_to_big=small_to_big,
    )


async def found(search: RetrievalService, k: int = 5, question: str = "q") -> list[str]:
    return [chunk.chunk_id for chunk in await search.search(question, k)]


async def test_a_parent_is_ranked_by_its_best_child_and_returned_once(
    factory: Factory,
) -> None:
    await store(
        factory,
        Parent("far-with-near-child", own=0.2, children=(0.95, 0.94)),
        Parent("near-with-far-child", own=0.9, children=(0.5,)),
    )

    assert await found(service(factory)) == [
        "far-with-near-child",
        "near-with-far-child",
    ]


async def test_each_parent_carries_its_own_text_and_distance(factory: Factory) -> None:
    await store(factory, Parent("p", own=0.6, children=(0.99,), content="whole"))

    (chunk,) = await service(factory).search("q", 5)

    assert chunk.content == "whole"
    assert chunk.distance == pytest.approx(0.4, abs=1e-6)


async def test_off_the_children_change_nothing(factory: Factory) -> None:
    await store(
        factory,
        Parent("far", own=0.2, children=(0.95,)),
        Parent("near", own=0.9, children=(0.5,)),
    )

    assert await found(service(factory, small_to_big=False)) == ["near", "far"]


async def test_k_cuts_parents_and_not_children(factory: Factory) -> None:
    await store(
        factory,
        Parent("a", own=0.5, children=(0.9, 0.89, 0.88)),
        Parent("b", own=0.5, children=(0.8,)),
        Parent("c", own=0.5, children=(0.7,)),
    )

    assert await found(service(factory), k=2) == ["a", "b"]


async def test_dead_parents_documents_and_children_bring_nothing_back(
    factory: Factory,
) -> None:
    await store(
        factory,
        Parent("dead", own=0.9, children=(0.99,), deleted=True),
        Parent("dead-file", own=0.9, children=(0.98,), deleted_document=True),
        Parent("live", own=0.5, children=(0.4,), deleted_children=(0.97,)),
        Parent("other", own=0.5, children=(0.6,)),
    )

    assert await found(service(factory)) == ["other", "live"]


async def test_equal_children_come_back_in_id_order(factory: Factory) -> None:
    await store(
        factory,
        Parent("b", own=0.5, children=(0.8,)),
        Parent("a", own=0.5, children=(0.8,)),
    )

    assert await found(service(factory)) == ["a", "b"]


async def test_a_chunk_without_children_is_a_503_that_names_the_command(
    factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    await store(
        factory,
        Parent("built", own=0.5, children=(0.8,)),
        Parent("not-built", own=0.9, children=()),
    )

    with caplog.at_level(logging.WARNING), pytest.raises(ServiceUnavailableError):
        await service(factory).search("a secret question", 5)

    assert "--build-child-chunks" in caplog.text
    assert "a secret question" not in caplog.text


async def test_in_hybrid_mode_the_keyword_ranking_still_reads_the_chunks(
    factory: Factory,
) -> None:
    await store(
        factory,
        Parent("child-match", own=0.5, children=(0.9,)),
        Parent("word-match", own=0.5, children=(0.1,), content="about interceptors"),
    )

    ids = await found(service(factory, mode="hybrid"), question="interceptors")

    # `word-match` is second of the children and first of the keywords; `child-match` is only first of the children.
    assert ids == ["word-match", "child-match"]


async def test_a_section_filter_applies_before_the_cut(factory: Factory) -> None:
    await store(
        factory,
        Parent("elsewhere", own=0.5, children=(0.9,), path="cli/page.md"),
        Parent("wanted", own=0.5, children=(0.6,), path="graphql/page.md"),
    )
    search = service(factory)

    async with factory() as session:
        rows = await search.first_stage.rank(session, "q", at(1.0), 1, "graphql")

    assert [row.id for row in rows] == ["wanted"]
