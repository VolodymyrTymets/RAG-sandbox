"""GraphRAG through `RetrievalService` on a real Postgres and a real Neo4j (RAG-6.11, AC1, AC6 to AC9, AC12).

The vectors are chosen by hand: `at(x)` is closer to the question the larger `x` is, so every expected order is known. The graph is written
directly with `KnowledgeGraph.write_chunk`, so a test says which chunk mentions which entity.
"""

import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings
from utils.neo4j import GraphTarget

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import ServiceUnavailableError
from app.core.graph_db import create_graph_driver
from app.models import Chunk, Document
from app.schemas.embedding.graph_entities import ChunkGraph, Relation
from app.services.embedding.knowledge_graph import KnowledgeGraph
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.graph_rag.reader import GraphReader
from app.services.retrievals.service import RetrievalService

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
QUESTION = "how do I protect a route with a hidden-question-text"


def at(closeness: float) -> list[float]:
    """A unit vector whose cosine similarity to the question is `closeness`."""
    return [closeness, (1 - closeness**2) ** 0.5] + [0.0] * (DIMENSION - 2)


class QueryEmbeddings(FakeEmbeddings):
    async def aembed_query(self, text: str) -> list[float]:
        return at(1.0)


@dataclass
class Entities:
    """The extractor of the question's entities: always the same names."""

    names: list[str]
    asked: list[str] = field(default_factory=list)

    async def extract(self, question: str) -> list[str]:
        self.asked.append(question)
        return self.names


@dataclass
class Stored:
    id: str
    closeness: float
    path: str
    content: str = "text"
    index: int = 0
    deleted: bool = False
    document_deleted: bool = False


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def driver(graph_target: GraphTarget) -> AsyncIterator[AsyncDriver]:
    created = create_graph_driver(graph_target.settings())
    assert created is not None
    async with created.session() as session:
        await (await session.run("MATCH (n) DETACH DELETE n")).consume()
    try:
        yield created
    finally:
        async with created.session() as session:
            await (await session.run("MATCH (n) DETACH DELETE n")).consume()
        await created.close()


async def store(factory: Factory, *chunks: Stored) -> None:
    async with factory() as session, session.begin():
        documents: dict[str, Document] = {}
        for chunk in chunks:
            document = documents.get(chunk.path)
            if document is None:
                document = Document(
                    source_path=chunk.path,
                    content_hash="h",
                    deleted=chunk.document_deleted,
                )
                session.add(document)
                await session.flush()
                documents[chunk.path] = document
            session.add(
                Chunk(
                    id=chunk.id,
                    document_id=document.id,
                    chunk_index=chunk.index,
                    content=chunk.content,
                    embedding=at(chunk.closeness),
                    deleted=chunk.deleted,
                )
            )


async def mention(driver: AsyncDriver, chunk_id: str, *entities: str) -> None:
    await KnowledgeGraph(driver).write_chunk(
        chunk_id, ChunkGraph(entities=entities, relations=())
    )


def service(
    factory: Factory,
    driver: AsyncDriver | None,
    entities: Entities,
    *,
    mode: str = "vector",
) -> RetrievalService:
    graph = None if driver is None else GraphRag(entities, GraphReader(driver))
    return RetrievalService(
        factory,
        QueryEmbeddings(at(1.0)),
        DIMENSION,
        mode="hybrid" if mode == "hybrid" else "vector",
        graph_rag=graph,
    )


async def test_a_chunk_only_the_graph_reaches_is_returned_with_its_distance_to_the_question(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("a", 0.9, "x/a.md", "near a"),
        Stored("b", 0.8, "x/b.md", "near b"),
        Stored("g", 0.1, "x/g.md", "far but linked"),
    )
    await mention(driver, "g", "guard")

    found = await service(factory, driver, Entities(["guard"])).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["near a", "far but linked"]
    assert found[1].distance == pytest.approx(0.9)


async def test_a_question_with_no_entity_in_the_graph_is_searched_as_without_the_graph(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("a", 0.9, "x/a.md"),
        Stored("b", 0.8, "x/b.md"),
        Stored("g", 0.1, "x/g.md"),
    )
    await mention(driver, "g", "guard")
    plain = await service(factory, None, Entities([])).search(QUESTION, 2)

    for names in ([], ["unknown thing"]):
        found = await service(factory, driver, Entities(names)).search(QUESTION, 2)

        assert [chunk.chunk_id for chunk in found] == [
            chunk.chunk_id for chunk in plain
        ]


@pytest.mark.parametrize(
    "ids",
    [["a", "b", "c", "d", "e", "f"], ["f", "e", "d", "c", "b", "a"]],
    ids=["ascending ids", "descending ids"],
)
async def test_more_tied_chunks_than_the_pool_give_the_same_chunks_whatever_their_ids(
    factory: Factory, driver: AsyncDriver, ids: list[str]
) -> None:
    # Six chunks the graph reaches with one tier and distinct distances (the first stage breaks a tie by id, so end-to-end determinism needs
    # them); the pool is 2, so four of them are cut, and the same two must survive whatever the ids are.
    await store(
        factory,
        *(
            Stored(
                chunk_id, 0.5 - 0.01 * number, f"x/page-{number}.md", f"page {number}"
            )
            for number, chunk_id in enumerate(ids)
        ),
        Stored("z", 0.9, "y/z.md", "the nearest"),
    )
    for chunk_id in ids:
        await mention(driver, chunk_id, "guard")

    found = await service(factory, driver, Entities(["guard"])).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["page 0", "the nearest"]


async def test_chunks_that_mention_more_matched_entities_come_first(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("n", 0.9, "x/n.md", "nearest"),
        Stored("m", 0.8, "x/m.md", "next nearest"),
        Stored("one", 0.5, "x/one.md", "one entity"),
        Stored("two", 0.1, "x/two.md", "two entities"),
    )
    await mention(driver, "one", "guard")
    await mention(driver, "two", "guard", "controller")

    found = await service(factory, driver, Entities(["guard", "controller"])).search(
        QUESTION, 2
    )

    # Question ranking: n, m. Graph ranking: two, one (two matched entities beat one). Fused scores: n 1/61, two 1/61, m 1/62, one 1/62; the tie
    # between n and two goes to the question's ranking.
    assert [chunk.content for chunk in found] == ["nearest", "two entities"]


async def test_soft_deleted_chunks_and_documents_never_crowd_out_live_ones(
    factory: Factory, driver: AsyncDriver
) -> None:
    pool = 2
    dead = [
        Stored(f"d{number}", 0.99, f"dead/{number}.md", deleted=True)
        for number in range(3 * pool + 1)
    ]
    gone = Stored(
        "gone", 0.98, "gone/page.md", "of a deleted document", document_deleted=True
    )
    live = Stored("live", 0.2, "x/live.md", "the live one")
    await store(factory, Stored("n", 0.9, "x/n.md", "nearest"), live, gone, *dead)
    for chunk in (*dead, gone):
        await mention(driver, chunk.id, "guard", "controller")
    await mention(driver, "live", "guard")

    found = await service(factory, driver, Entities(["guard", "controller"])).search(
        QUESTION, pool
    )

    # Both live chunks come back, whatever crowded the graph's side: the live one is in both rankings, so it leads.
    assert [chunk.content for chunk in found] == ["the live one", "nearest"]


async def test_a_relation_written_from_a_deleted_chunk_does_not_steer_the_search(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("n", 0.9, "x/n.md", "nearest"),
        Stored("m", 0.8, "x/m.md", "next nearest"),
        Stored("src", 0.2, "x/src.md", "source of the relation", deleted=True),
        Stored("tail", 0.1, "x/tail.md", "reached through it"),
    )
    await KnowledgeGraph(driver).write_chunk(
        "src",
        ChunkGraph(
            entities=("guard", "controller"),
            relations=(
                Relation(source="guard", target="controller", label="protects"),
            ),
        ),
    )
    await mention(driver, "tail", "controller")

    found = await service(factory, driver, Entities(["guard"])).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["nearest", "next nearest"]


async def test_a_relation_written_from_a_live_chunk_reaches_a_neighbour_after_the_direct_chunks(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("n", 0.9, "x/n.md", "nearest"),
        Stored("src", 0.8, "x/src.md", "source of the relation"),
        Stored("m", 0.7, "x/m.md", "filler"),
        Stored("tail", 0.1, "x/tail.md", "reached through it"),
    )
    await KnowledgeGraph(driver).write_chunk(
        "src",
        ChunkGraph(
            entities=("guard", "controller"),
            relations=(
                Relation(source="guard", target="controller", label="protects"),
            ),
        ),
    )
    await mention(driver, "tail", "controller")

    found = await service(factory, driver, Entities(["guard"])).search(QUESTION, 3)

    # Question ranking: n, src, m. Graph ranking: src (direct), tail (neighbour). Fused: src in both leads; n, then tail, then m.
    assert [chunk.content for chunk in found] == [
        "source of the relation",
        "nearest",
        "reached through it",
    ]


async def test_a_neighbour_reached_from_two_entities_through_two_source_chunks_ranks_above_one_entity_chunks(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("n", 0.9, "x/n.md", "nearest"),
        Stored("m", 0.8, "x/m.md", "next nearest"),
        Stored("s1", 0.35, "x/s1.md", "guard and alpha"),
        Stored("s2", 0.34, "x/s2.md", "pipe and beta"),
        Stored("u", 0.33, "x/u.md", "guard only"),
        Stored("t", 0.1, "x/t.md", "reached from both"),
    )
    for chunk_id, source, target in (("s1", "guard", "alpha"), ("s2", "pipe", "beta")):
        await KnowledgeGraph(driver).write_chunk(
            chunk_id,
            ChunkGraph(
                entities=(source, target),
                relations=(Relation(source=source, target=target, label="uses"),),
            ),
        )
    await mention(driver, "u", "guard")
    await mention(driver, "t", "alpha", "beta")

    found = await service(factory, driver, Entities(["guard", "pipe"])).search(
        QUESTION, 2
    )

    # `t` is reached by two entities, one through each source chunk; every other graph chunk by one, and each is closer. Counting per source
    # chunk would tie them all at one and cut `t` for its distance.
    assert [chunk.content for chunk in found] == ["nearest", "reached from both"]


async def test_ids_in_the_graph_that_postgres_no_longer_has_are_ignored(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(factory, Stored("n", 0.9, "x/n.md", "nearest"))
    await mention(driver, "reset-away", "guard")

    found = await service(factory, driver, Entities(["guard"])).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["nearest"]


async def test_hybrid_mode_still_carries_the_distance_of_a_graph_only_chunk(
    factory: Factory, driver: AsyncDriver
) -> None:
    await store(
        factory,
        Stored("a", 0.9, "x/a.md", "near a"),
        Stored("g", 0.1, "x/g.md", "far but linked"),
    )
    await mention(driver, "g", "guard")

    found = await service(factory, driver, Entities(["guard"]), mode="hybrid").search(
        QUESTION, 2
    )

    assert {chunk.content: round(chunk.distance, 6) for chunk in found} == {
        "near a": pytest.approx(0.1),
        "far but linked": pytest.approx(0.9),
    }


async def test_a_graph_that_does_not_answer_is_a_503_that_logs_no_question(
    factory: Factory, graph_target: GraphTarget, caplog: pytest.LogCaptureFixture
) -> None:
    await store(factory, Stored("a", 0.9, "x/a.md"))
    dead = create_graph_driver(
        Settings(
            neo4j_uri="bolt://localhost:1",
            neo4j_user=graph_target.user,
            neo4j_password=graph_target.settings().neo4j_password,
        )
    )
    assert dead is not None
    started = time.monotonic()
    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
            await service(factory, dead, Entities(["guard"])).search(QUESTION, 2)
    finally:
        await dead.close()
    # A dead Neo4j is a quick 503: the driver's default retry window alone is 30 s.
    assert time.monotonic() - started < 10

    assert "hidden-question-text" not in caplog.text
    assert "guard" not in caplog.text
    # The driver's own logger says nothing at all: its retry line quotes the server's error text.
    assert [r.name for r in caplog.records if r.name.startswith("neo4j")] == []
