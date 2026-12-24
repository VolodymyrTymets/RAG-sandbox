"""`GraphBuilder` on a real Postgres and a real Neo4j, with a fake model (RAG-6.11, AC3 to AC5, AC9).

Each test has its own Postgres database (the builder reads committed rows) and a wiped, disposable Neo4j.
"""

import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage
from neo4j import AsyncDriver
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.neo4j import GraphTarget

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.core.graph_db import GraphUnavailableError, create_graph_driver
from app.models import Chunk, Document
from app.schemas.embedding.graph_entities import ChunkGraph
from app.services.embedding.entity_cache import EntityCache
from app.services.embedding.entity_extractor import (
    EntityExtractionUnavailable,
    EntityExtractor,
)
from app.services.embedding.graph_builder import (
    BUILD_COMMAND,
    GraphBuilder,
    GraphBuildError,
    GraphSummary,
)
from app.services.embedding.knowledge_graph import KnowledgeGraph

Factory = async_sessionmaker[AsyncSession]
VECTOR = [1.0] + [0.0] * (get_settings().vector_dimension - 1)


class Structured:
    """The structured model: the entities of a chunk are its words, and the first two words are related.

    A chunk whose text is in `unreadable` gets an unparsable reply; `down` makes every call fail like a dead Ollama.
    """

    def __init__(
        self, *, unreadable: frozenset[str] = frozenset(), down_after: int | None = None
    ) -> None:
        self.texts: list[str] = []
        self._unreadable = unreadable
        self._down_after = down_after

    async def ainvoke(self, prompt: str, /) -> object:
        text = prompt.split("):\n", 1)[1]
        if self._down_after is not None and len(self.texts) >= self._down_after:
            raise OSError("down")
        self.texts.append(text)
        if text in self._unreadable:
            raise OutputParserException("unreadable")
        words = text.split()
        relations = (
            [{"source": words[0], "target": words[1], "label": "next to"}]
            if len(words) > 1
            else []
        )
        return {
            "raw": AIMessage(content="", response_metadata={"done_reason": "stop"}),
            "parsed": {"entities": words, "relations": relations},
            "parsing_error": None,
        }


class Unloader:
    def __init__(self) -> None:
        self.asked_at: list[int] = []
        self.model: Structured | None = None

    async def unload(self) -> None:
        assert self.model is not None
        self.asked_at.append(len(self.model.texts))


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
    await wipe(created)
    try:
        yield created
    finally:
        await wipe(created)
        await created.close()


async def wipe(driver: AsyncDriver) -> None:
    async with driver.session() as session:
        await (await session.run("MATCH (n) DETACH DELETE n")).consume()


async def names(driver: AsyncDriver, statement: str) -> set[str]:
    async with driver.session() as session:
        result = await session.run(statement)
        return {record["n"] async for record in result}


def builder(
    factory: Factory,
    driver: AsyncDriver,
    tmp_path: Path,
    model: Structured | None,
    *,
    unloader: Unloader | None = None,
    unload_every: int = 200,
    skip_failed: bool = False,
    retry_failed: bool = False,
) -> GraphBuilder:
    if unloader is not None:
        unloader.model = model
    return GraphBuilder(
        factory,
        KnowledgeGraph(driver),
        EntityCache(tmp_path / "entities.jsonl"),
        extractor=None if model is None else EntityExtractor(model, model),
        model="m",
        unloader=unloader,
        unload_every=unload_every,
        skip_failed=skip_failed,
        retry_failed=retry_failed,
    )


async def add_file(factory: Factory, *contents: str, path: str = "a.md") -> list[str]:
    async with factory() as session, session.begin():
        document = Document(
            source_path=path,
            content_hash=hashlib.sha256(path.encode()).hexdigest(),
        )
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


async def soft_delete(
    factory: Factory, *, chunk_ids: list[str] | None = None, path: str | None = None
) -> None:
    async with factory() as session, session.begin():
        if chunk_ids is not None:
            await session.execute(
                update(Chunk).where(Chunk.id.in_(chunk_ids)).values(deleted=True)
            )
        if path is not None:
            await session.execute(
                update(Document)
                .where(Document.source_path == path)
                .values(deleted=True)
            )


async def test_a_chunk_is_written_with_its_entities_mentions_and_relation(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    ids = await add_file(factory, "guard controller", "pipe")

    summary = await builder(factory, driver, tmp_path, Structured()).build()

    assert summary == GraphSummary(chunks=2, extracted=2, failed=0, removed=0)
    assert await KnowledgeGraph(driver).counts() == {
        "chunks": 2,
        "entities": 3,
        "mentions": 3,
        "relations": 1,
    }
    assert await names(driver, "MATCH (c:Chunk) RETURN c.id AS n") == set(ids)
    assert await names(driver, "MATCH (e:Entity) RETURN e.name AS n") == {
        "guard",
        "controller",
        "pipe",
    }


async def test_two_chunks_that_share_an_entity_share_its_node(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "guard one", "guard two")

    await builder(factory, driver, tmp_path, Structured()).build()

    assert (await KnowledgeGraph(driver).counts())["entities"] == 3


async def test_a_second_run_asks_nothing_and_leaves_the_graph_equal(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "guard controller", "pipe")
    await builder(factory, driver, tmp_path, Structured()).build()
    before = await KnowledgeGraph(driver).counts()
    again = Structured()

    summary = await builder(factory, driver, tmp_path, again).build()

    assert again.texts == []
    assert summary == GraphSummary(chunks=0, extracted=0, failed=0, removed=0)
    assert await KnowledgeGraph(driver).counts() == before


async def test_a_stopped_build_is_finished_by_the_next_run_without_asking_again(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "one", "two", "three")
    with pytest.raises(EntityExtractionUnavailable):
        await builder(factory, driver, tmp_path, Structured(down_after=1)).build()
    assert (await KnowledgeGraph(driver).counts())["chunks"] == 1
    rest = Structured()

    summary = await builder(factory, driver, tmp_path, rest).build()

    assert rest.texts == ["two", "three"]
    assert summary.chunks == 2
    assert (await KnowledgeGraph(driver).counts())["chunks"] == 3


async def test_an_emptied_graph_is_rebuilt_from_the_cache_alone(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "guard controller", "pipe")
    await builder(factory, driver, tmp_path, Structured()).build()
    before = await KnowledgeGraph(driver).counts()
    await wipe(driver)

    summary = await builder(factory, driver, tmp_path, None).build()

    assert summary == GraphSummary(chunks=2, extracted=0, failed=0, removed=0)
    assert await KnowledgeGraph(driver).counts() == before


async def test_a_cache_only_build_with_a_missing_entry_names_the_command_and_the_chunk_not_its_text(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "secret words", path="guards/a.md")

    with pytest.raises(GraphBuildError) as caught:
        await builder(factory, driver, tmp_path, None).build()

    assert BUILD_COMMAND in str(caught.value)
    assert "guards/a.md, chunk 0" in str(caught.value)
    assert "secret" not in str(caught.value)


async def test_an_unreadable_chunk_stops_the_build_and_names_it(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "fine", "broken", path="a.md")
    model = Structured(unreadable=frozenset({"broken"}))

    with pytest.raises(GraphBuildError) as caught:
        await builder(factory, driver, tmp_path, model).build()

    assert "a.md, chunk 1" in str(caught.value)
    assert "--skip-failed" in str(caught.value)
    assert "broken" not in str(caught.value)
    assert (await KnowledgeGraph(driver).counts())["chunks"] == 1


async def test_skip_failed_leaves_the_chunk_out_and_a_plain_rerun_does_not_ask_again(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "fine", "broken")
    model = Structured(unreadable=frozenset({"broken"}))

    first = await builder(factory, driver, tmp_path, model, skip_failed=True).build()
    again = Structured(unreadable=frozenset({"broken"}))
    second = await builder(factory, driver, tmp_path, again).build()

    assert first == GraphSummary(
        chunks=1, extracted=1, failed=1, removed=0, newly_failed=("a.md, chunk 1",)
    )
    assert second == GraphSummary(chunks=0, extracted=0, failed=1, removed=0)
    assert again.texts == []
    assert (await KnowledgeGraph(driver).counts())["chunks"] == 1


async def test_retry_failed_asks_the_model_again_and_a_success_joins_the_graph(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "fine", "broken")
    await builder(
        factory,
        driver,
        tmp_path,
        Structured(unreadable=frozenset({"broken"})),
        skip_failed=True,
    ).build()
    healthy = Structured()

    summary = await builder(
        factory, driver, tmp_path, healthy, retry_failed=True
    ).build()

    assert healthy.texts == ["broken"]
    assert summary == GraphSummary(chunks=1, extracted=1, failed=0, removed=0)
    assert (await KnowledgeGraph(driver).counts())["chunks"] == 2


async def test_a_cache_only_build_accepts_a_failed_marker_and_counts_it(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "fine", "broken")
    await builder(
        factory,
        driver,
        tmp_path,
        Structured(unreadable=frozenset({"broken"})),
        skip_failed=True,
    ).build()
    await wipe(driver)

    summary = await builder(factory, driver, tmp_path, None).build()

    assert summary == GraphSummary(chunks=1, extracted=0, failed=1, removed=0)


async def test_a_chunk_with_no_entity_is_built_and_not_asked_again(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "   ")
    await builder(factory, driver, tmp_path, Structured()).build()
    again = Structured()

    await builder(factory, driver, tmp_path, again).build()

    assert again.texts == []
    assert await KnowledgeGraph(driver).counts() == {
        "chunks": 1,
        "entities": 0,
        "mentions": 0,
        "relations": 0,
    }


async def test_the_model_is_unloaded_every_n_calls(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "a", "b", "c", "d", "e")
    unloader = Unloader()

    await builder(
        factory, driver, tmp_path, Structured(), unloader=unloader, unload_every=2
    ).build()

    # Before the 2nd and the 4th call, so the model had been asked once and three times.
    assert unloader.asked_at == [1, 3]


async def test_a_write_that_fails_partway_leaves_no_node_so_the_chunk_stays_pending(
    driver: AsyncDriver,
) -> None:
    graph = KnowledgeGraph(driver)
    # An entity named `None` fails its MERGE after the chunk's own node was merged in the same transaction.
    broken = ChunkGraph.model_construct(entities=(None,), relations=())

    with pytest.raises(GraphUnavailableError):
        await graph.write_chunk("c1", broken)

    assert await graph.built_chunk_ids(["c1"]) == set()


async def test_soft_deleted_chunks_and_documents_leave_the_graph_with_their_entities(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    kept, gone = await add_file(factory, "guard controller", "pipe filter", path="a.md")
    await add_file(factory, "interceptor module", path="b.md")
    await builder(factory, driver, tmp_path, Structured()).build()
    await soft_delete(factory, chunk_ids=[gone], path="b.md")

    summary = await builder(factory, driver, tmp_path, Structured()).build()

    assert summary.removed == 2
    assert await names(driver, "MATCH (c:Chunk) RETURN c.id AS n") == {kept}
    assert await names(driver, "MATCH (e:Entity) RETURN e.name AS n") == {
        "guard",
        "controller",
    }
    assert await KnowledgeGraph(driver).counts() == {
        "chunks": 1,
        "entities": 2,
        "mentions": 2,
        "relations": 1,
    }


async def test_a_shared_entity_stays_while_a_live_chunk_mentions_it(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    kept, gone = await add_file(factory, "guard one", "guard two")
    await builder(factory, driver, tmp_path, Structured()).build()
    await soft_delete(factory, chunk_ids=[gone])

    await builder(factory, driver, tmp_path, Structured()).build()

    assert await names(driver, "MATCH (e:Entity) RETURN e.name AS n") == {
        "guard",
        "one",
    }
    assert await names(driver, "MATCH (c:Chunk) RETURN c.id AS n") == {kept}


async def test_a_soft_deleted_document_is_not_built(
    factory: Factory, driver: AsyncDriver, tmp_path: Path
) -> None:
    await add_file(factory, "guard", path="a.md")
    await soft_delete(factory, path="a.md")
    model = Structured()

    summary = await builder(factory, driver, tmp_path, model).build()

    assert model.texts == []
    assert summary.chunks == 0
