"""The long-term memory store: what the chat remembers of a user across chats. Task: RAG-6.13 (ADR-151).

LangGraph's `AsyncPostgresStore` keeps one row per memory in four tables of its own (`store`, `store_vectors`, `store_migrations`,
`vector_migrations`), with the memory's text embedded by bge-m3. They are created only by `python -m app.cli --setup-memory-store`, which the compose
`migrate` service runs: the app never migrates (ADR-147), and Alembic leaves the tables alone. At runtime the store shares the checkpointer's psycopg
pool, which has the settings the store needs (autocommit, no prepared statements, `dict_row`).

The index is an exact scan (`flat`), not the library's HNSW default: HNSW filters by namespace after its scan, so one account could get fewer hits
than it has memories, and a user holds at most `MEMORY_MAX_PER_USER` of them. The installed async `setup()` rejects `flat`, so the tables are made by
the sync store on its own connection; the async store works with the same config at runtime.
"""

import logging

import psycopg
from alembic.runtime.environment import NameFilterParentNames, NameFilterType
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from langgraph.store.postgres import PostgresStore
from langgraph.store.postgres.aio import AsyncPostgresStore
from langgraph.store.postgres.base import PostgresIndexConfig
from psycopg import AsyncConnection
from psycopg.conninfo import make_conninfo
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from app.config import Settings
from app.core.checkpointer import alembic_include_name as checkpoint_include_name
from app.core.checkpointer import connection_params
from app.core.llm import create_embeddings

logger = logging.getLogger(__name__)

# The tables the store's `setup()` creates; the Alembic filter and the test database name them from here.
STORE_TABLES = frozenset(
    {"store", "store_vectors", "store_migrations", "vector_migrations"}
)

# bge-m3's size, the one of `chunks.embedding` (`models/embedding/chunk.py`).
EMBEDDING_DIMENSIONS = 1024

# The first part of every namespace: a memory lives under `(MEMORY_NAMESPACE, account_id)`, so no query can reach another account's.
MEMORY_NAMESPACE = "memories"


def alembic_include_name(
    name: str | None, type_: NameFilterType, parent_names: NameFilterParentNames
) -> bool:
    """Alembic's `include_name` hook: leaves the checkpoint tables and the four store tables alone, no revision creates them."""
    if type_ == "table" and name in STORE_TABLES:
        return False
    return checkpoint_include_name(name, type_, parent_names)


class MemoryStoreUnavailableError(RuntimeError):
    """The memory store does not answer. The message holds the class of the cause, never its text (D8).

    `model_refused` is set when the cause is the embedding model answering with an error (HTTP 4xx or 5xx): that can be this one text, and a caller that
    reads events may retry once and probe, as the ingest consumer does, before it decides the store is down.
    """

    def __init__(self, message: str, *, model_refused: bool = False) -> None:
        super().__init__(message)
        self.model_refused = model_refused


def memory_index(settings: Settings) -> PostgresIndexConfig:
    """The index of the store: the `text` of each memory embedded by bge-m3, searched by an exact scan."""
    return {
        "dims": EMBEDDING_DIMENSIONS,
        "embed": create_embeddings(settings),
        "fields": ["text"],
        "ann_index_config": {"kind": "flat"},
    }


def open_memory_store(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]] | None, settings: Settings
) -> BaseStore:
    """The store over the checkpointer's `pool` (already opened), or one in memory when there is no database.

    A test or a contract export has no Postgres; nothing in the in-memory store survives a restart. Building either opens no connection.
    """
    index = memory_index(settings)
    if pool is None:
        return InMemoryStore(
            index={
                "dims": index["dims"],
                "embed": index["embed"],
                "fields": index["fields"],
            }
        )
    return AsyncPostgresStore(pool, index=index)


def setup_memory_store_tables(settings: Settings) -> None:
    """Create the four tables when they are missing; running it twice changes nothing.

    Synchronous on purpose: the sync store's `setup()` is the one that accepts the `flat` index.
    """
    if settings.database_url is None:
        raise MemoryStoreUnavailableError("DATABASE_URL is not set")
    # `make_conninfo` quotes each part, so a space in the password cannot break the string; only the class of an error is kept below (D8).
    conninfo = make_conninfo("", **connection_params(settings.database_url))
    try:
        with psycopg.connect(
            conninfo, autocommit=True, row_factory=dict_row
        ) as connection:
            PostgresStore(connection, index=memory_index(settings)).setup()
    except (psycopg.Error, OSError) as error:
        raise MemoryStoreUnavailableError(type(error).__name__) from None
