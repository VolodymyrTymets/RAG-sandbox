"""The checkpointer's pool and saver, and the Alembic filter that leaves its tables alone. No database. Task: RAG-6.12 (ADR-150)."""

from dataclasses import dataclass

import pytest
from alembic.runtime.environment import NameFilterType
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from sqlalchemy.engine import make_url

from app.config import Settings
from app.core.checkpointer import (
    CHECKPOINT_TABLES,
    alembic_include_name,
    connection_params,
    create_checkpoint_pool,
    open_checkpointer,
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


def test_the_parts_of_the_url_are_given_to_psycopg_one_by_one() -> None:
    url = "postgresql+asyncpg://user:p%40ss@db:5432/rag?sslmode=disable"

    assert connection_params(url) == {
        "host": "db",
        "port": 5432,
        "user": "user",
        "password": "p@ss",
        "dbname": "rag",
        "sslmode": "disable",
    }


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("two words", id="a space"),
        pytest.param("it's", id="a quote"),
        pytest.param("back\\slash", id="a backslash"),
    ],
)
def test_a_password_that_needs_quoting_reaches_libpq_whole(password: str) -> None:
    # A URL string would leave a space bare, and libpq quotes the password in the error the pool then logs (D8).
    url = make_url("postgresql+asyncpg://user@db/rag").set(password=password)
    pool = create_checkpoint_pool(
        Settings(database_url=url.render_as_string(hide_password=False))
    )
    assert pool is not None
    assert isinstance(pool.kwargs, dict)

    # What `connect` does with the pool's arguments, less the three that are not libpq's.
    own = ("autocommit", "prepare_threshold", "row_factory")
    params = {name: value for name, value in pool.kwargs.items() if name not in own}
    conninfo = make_conninfo(str(pool.conninfo), **params)

    assert conninfo_to_dict(conninfo)["password"] == password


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


@dataclass
class NotASafeType:
    """A type a stored row could name; reading it back would import and call it."""

    value: str


async def test_the_postgres_saver_reads_back_messages_and_no_other_type() -> None:
    pool = create_checkpoint_pool(
        Settings(database_url="postgresql+asyncpg://u:p@nowhere.invalid/db")
    )
    assert pool is not None
    saver = await open_checkpointer(pool)
    try:
        serde = saver.serde
        messages = [HumanMessage("q"), AIMessage("a"), RemoveMessage(id="1")]

        assert serde.loads_typed(serde.dumps_typed(messages)) == messages
        read = serde.loads_typed(serde.dumps_typed(NotASafeType("x")))
        assert not isinstance(read, NotASafeType)
    finally:
        await pool.close()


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
