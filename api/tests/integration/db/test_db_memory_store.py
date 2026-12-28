"""The memory store on a real Postgres with pgvector (RAG-6.13, ADR-151): the tables, a second setup, the exact scan, two namespaces."""

import uuid
from collections.abc import AsyncIterator

import pytest
from langgraph.store.postgres.aio import AsyncPostgresStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.word_embeddings import WordEmbeddings

from app.cli import main
from app.config import Settings
from app.core.checkpointer import create_checkpoint_pool, open_checkpointer
from app.core.memory_store import (
    MEMORY_NAMESPACE,
    STORE_TABLES,
    memory_index,
    setup_memory_store_tables,
)

pytestmark = pytest.mark.db


async def names(engine: AsyncEngine, query: str) -> set[str]:
    async with engine.connect() as connection:
        return set((await connection.execute(text(query))).scalars().all())


@pytest.fixture
async def store(module_database_url: str) -> AsyncIterator[AsyncPostgresStore]:
    settings = Settings(database_url=module_database_url, app_env="test")
    pool = create_checkpoint_pool(settings)
    assert pool is not None
    await open_checkpointer(pool)
    index = memory_index(settings) | {"embed": WordEmbeddings()}
    try:
        yield AsyncPostgresStore(pool, index=index)
    finally:
        await pool.close()


async def test_the_template_database_already_holds_the_four_tables(
    db_engine: AsyncEngine,
) -> None:
    found = await names(
        db_engine,
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'",
    )

    assert STORE_TABLES <= found


async def test_running_the_setup_again_changes_nothing(
    db_engine: AsyncEngine, module_database_url: str
) -> None:
    settings = Settings(database_url=module_database_url, app_env="test")
    query = "SELECT indexname FROM pg_indexes WHERE tablename = 'store_vectors'"
    before = await names(db_engine, query)

    setup_memory_store_tables(settings)
    setup_memory_store_tables(settings)

    assert await names(db_engine, query) == before


async def test_the_scan_is_exact_so_there_is_no_approximate_index(
    db_engine: AsyncEngine,
) -> None:
    indexes = await names(
        db_engine,
        "SELECT indexname FROM pg_indexes WHERE tablename = 'store_vectors'",
    )

    assert "store_vectors_embedding_idx" not in indexes


async def test_the_search_finds_the_nearer_fact(store: AsyncPostgresStore) -> None:
    namespace = (MEMORY_NAMESPACE, str(uuid.uuid4()))
    await store.aput(namespace, "a", {"text": "The user writes tests with Jest"})
    await store.aput(namespace, "b", {"text": "The user deploys to a single VPS"})

    hits = await store.asearch(
        namespace, query="which tests does the user write", limit=1
    )

    assert [hit.key for hit in hits] == ["a"]


async def test_two_accounts_never_see_each_others_memories(
    store: AsyncPostgresStore,
) -> None:
    mine = (MEMORY_NAMESPACE, str(uuid.uuid4()))
    theirs = (MEMORY_NAMESPACE, str(uuid.uuid4()))
    await store.aput(mine, "m", {"text": "The user likes Jest"})
    await store.aput(theirs, "t", {"text": "The user likes Jest"})

    found = await store.asearch(mine, query="The user likes Jest", limit=10)
    listed = await store.asearch(theirs, limit=10)

    assert ([hit.key for hit in found], [hit.key for hit in listed]) == (["m"], ["t"])


async def test_a_deleted_memory_is_gone_for_search_and_for_list(
    store: AsyncPostgresStore,
) -> None:
    namespace = (MEMORY_NAMESPACE, str(uuid.uuid4()))
    await store.aput(namespace, "k", {"text": "The user likes Jest"})

    await store.adelete(namespace, "k")

    assert await store.asearch(namespace, query="The user likes Jest") == []
    assert await store.asearch(namespace, limit=10) == []


def test_the_command_exits_zero_against_the_database_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    module_database_url: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", module_database_url)

    status = main(["--setup-memory-store"])

    assert (status, capsys.readouterr().out) == (0, "memory store tables are ready\n")
