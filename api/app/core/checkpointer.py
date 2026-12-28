"""The Postgres checkpointer of the chat's conversation graph. Task: RAG-6.12 (ADR-150).

LangGraph keeps one thread of state per chat session in four tables of its own (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
`checkpoint_migrations`). They are created only by `python -m app.cli --setup-checkpointer`, which the compose `migrate` service runs: the app
never migrates (ADR-147). The saver talks psycopg, not asyncpg, so it has a pool of its own on the same database; the pool and the saver are built
in the app's lifespan because the saver needs a running event loop. Alembic leaves the four tables alone (`migrations/env.py`).
"""

import logging

import psycopg
from alembic.runtime.environment import NameFilterParentNames, NameFilterType
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from sqlalchemy.engine import make_url

from app.config import Settings

logger = logging.getLogger(__name__)

# The tables `AsyncPostgresSaver.setup()` creates; the Alembic filter and the test database name them from here.
CHECKPOINT_TABLES = frozenset(
    {"checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"}
)

# Seconds a request waits for a connection of the pool: a dead database is a quick 503, not a hang.
POOL_TIMEOUT_SECONDS = 5.0


def alembic_include_name(
    name: str | None, type_: NameFilterType, parent_names: NameFilterParentNames
) -> bool:
    """Alembic's `include_name` hook: leaves the four tables alone, LangGraph creates them and no revision does."""
    return not (type_ == "table" and name in CHECKPOINT_TABLES)


class CheckpointerUnavailableError(RuntimeError):
    """The checkpoint store does not answer. The message holds the class of the cause, never its text (D8)."""


def connection_params(database_url: str) -> dict[str, str | int]:
    """The database of `DATABASE_URL` as libpq's parameters, one by one, for psycopg to quote when it connects.

    Never as a URL string: it leaves a space in the password bare, and libpq then quotes the password in the error the pool logs (D8).
    """
    url = make_url(database_url)
    params = url.translate_connect_args(database="dbname", username="user")
    # A query key given twice keeps its last value, as libpq does with a URL.
    query = {
        name: value if isinstance(value, str) else value[-1]
        for name, value in url.query.items()
    }
    return params | query


def create_checkpoint_pool(
    settings: Settings,
) -> AsyncConnectionPool[AsyncConnection[DictRow]] | None:
    """A closed pool for the database of `DATABASE_URL`, or `None` when none is set. Opens no connection.

    autocommit and `prepare_threshold=0` are what the saver needs; `dict_row` is what it reads its rows as.
    """
    if settings.database_url is None:
        return None
    return AsyncConnectionPool[AsyncConnection[DictRow]](
        kwargs={
            **connection_params(settings.database_url),
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
        timeout=POOL_TIMEOUT_SECONDS,
        # A restarted Postgres leaves dead connections in the pool: check on checkout, as the engine's `pool_pre_ping` does.
        # `min_size=1` keeps few of them to replace, or the retry backoff outlasts the timeout above.
        check=AsyncConnectionPool.check_connection,
        min_size=1,
        max_size=4,
        open=False,
    )


async def open_checkpointer(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]] | None,
) -> BaseCheckpointSaver[str]:
    """The saver over `pool`, opened without waiting for a connection, so the app boots with Postgres down.

    With no database (no `DATABASE_URL`) the state lives in memory: a test or a contract export has no Postgres, and nothing there survives a restart.
    """
    if pool is None:
        return InMemorySaver()
    await pool.open(wait=False)
    # The library's default imports and calls whatever a stored row names, so a writer of these tables could run code here. `None` allows only its
    # built-in safe types, which hold everything `ConversationState` keeps: strings, numbers, booleans and LangChain messages.
    return AsyncPostgresSaver(
        pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None)
    )


async def setup_checkpoint_tables(settings: Settings) -> None:
    """Create the four tables when they are missing and bring them to the library's version; running it twice changes nothing."""
    pool = create_checkpoint_pool(settings)
    if pool is None:
        raise CheckpointerUnavailableError("DATABASE_URL is not set")
    await pool.open(wait=False)
    try:
        await AsyncPostgresSaver(pool).setup()
    except (psycopg.Error, PoolTimeout, OSError) as error:
        # psycopg's errors can carry the server's text and the connection string; only the class is kept (D8).
        raise CheckpointerUnavailableError(type(error).__name__) from None
    finally:
        await pool.close()
