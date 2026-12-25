"""The checkpointer's pool and saver, and the Alembic filter that leaves its tables alone. No database. Task: RAG-6.12 (ADR-150)."""

import pytest
from alembic.runtime.environment import NameFilterType
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.config import Settings
from app.core.checkpointer import (
    CHECKPOINT_TABLES,
    alembic_include_name,
    create_checkpoint_pool,
    open_checkpointer,
    psycopg_url,
)


def test_the_four_tables_are_the_ones_langgraph_creates() -> None:
    assert CHECKPOINT_TABLES == {
        "checkpoint_migrations",
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
    }


@pytest.mark.parametrize("name", sorted(CHECKPOINT_TABLES))
def test_alembic_ignores_a_checkpoint_table(name: str) -> None:
    assert alembic_include_name(name, "table", {}) is False


@pytest.mark.parametrize(
    ("name", "type_"),
    [
        pytest.param("chunks", "table", id="a table of the app"),
        pytest.param("Account", "table", id="a mixed-case table of the app"),
        pytest.param("checkpoints_extra", "table", id="a name that only starts alike"),
        pytest.param("checkpoints", "index", id="an index named like a table"),
        pytest.param(None, "schema", id="a schema"),
    ],
)
def test_alembic_keeps_everything_else(name: str | None, type_: NameFilterType) -> None:
    assert alembic_include_name(name, type_, {}) is True


def test_the_asyncpg_suffix_is_dropped_and_the_rest_of_the_url_kept() -> None:
    url = "postgresql+asyncpg://user:p%40ss@db:5432/rag"

    assert psycopg_url(url) == "postgresql://user:p%40ss@db:5432/rag"


def test_without_a_database_url_there_is_no_pool() -> None:
    assert create_checkpoint_pool(Settings(database_url=None)) is None


def test_the_pool_is_built_closed_so_nothing_connects_at_startup() -> None:
    pool = create_checkpoint_pool(
        Settings(database_url="postgresql+asyncpg://u:p@nowhere.invalid/db")
    )

    assert pool is not None
    assert pool.closed is True


async def test_with_no_pool_the_state_is_kept_in_memory() -> None:
    assert isinstance(await open_checkpointer(None), InMemorySaver)


async def test_a_pool_to_a_dead_host_opens_without_waiting_and_gives_a_postgres_saver() -> (
    None
):
    pool = create_checkpoint_pool(
        Settings(database_url="postgresql+asyncpg://u:p@nowhere.invalid/db")
    )
    assert pool is not None

    saver = await open_checkpointer(pool)
    try:
        assert isinstance(saver, AsyncPostgresSaver)
        assert pool.closed is False
    finally:
        await pool.close()
