"""The memory store's namespace, filter, index and settings. No database. Task: RAG-6.13 (ADR-151)."""

import pytest
from alembic.runtime.environment import NameFilterType
from langgraph.store.memory import InMemoryStore
from pydantic import ValidationError

from app.config import Settings
from app.core.checkpointer import CHECKPOINT_TABLES
from app.core.memory_store import (
    EMBEDDING_DIMENSIONS,
    STORE_TABLES,
    MemoryStoreUnavailableError,
    alembic_include_name,
    memory_index,
    open_memory_store,
    setup_memory_store_tables,
)


def test_the_four_tables_are_the_ones_langgraph_creates() -> None:
    assert STORE_TABLES == {
        "store",
        "store_vectors",
        "store_migrations",
        "vector_migrations",
    }


@pytest.mark.parametrize("name", sorted(STORE_TABLES | CHECKPOINT_TABLES))
def test_alembic_ignores_a_table_langgraph_makes(name: str) -> None:
    assert alembic_include_name(name, "table", {}) is False


@pytest.mark.parametrize(
    ("name", "type_"),
    [
        pytest.param("chunks", "table", id="a table of the app"),
        pytest.param("store_extra", "table", id="a name that only starts alike"),
        pytest.param("store", "index", id="an index named like a table"),
        pytest.param(None, "schema", id="a schema"),
    ],
)
def test_alembic_keeps_everything_else(name: str | None, type_: NameFilterType) -> None:
    assert alembic_include_name(name, type_, {}) is True


def test_the_index_embeds_the_text_with_bge_m3_and_scans_exactly() -> None:
    index = memory_index(Settings())

    assert (index["dims"], index["fields"], index["ann_index_config"]) == (
        EMBEDDING_DIMENSIONS,
        ["text"],
        {"kind": "flat"},
    )


def test_the_embedding_size_is_the_one_of_the_chunks() -> None:
    assert EMBEDDING_DIMENSIONS == 1024


def test_with_no_database_the_memories_are_kept_in_memory() -> None:
    assert isinstance(open_memory_store(None, Settings()), InMemoryStore)


def test_the_setup_without_a_database_url_says_so() -> None:
    with pytest.raises(MemoryStoreUnavailableError, match="DATABASE_URL is not set"):
        setup_memory_store_tables(Settings(database_url=None))


def test_a_database_that_is_down_is_the_class_of_the_error_and_never_its_text() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://user:s3cret@nowhere.invalid:5432/db"
    )

    with pytest.raises(MemoryStoreUnavailableError) as raised:
        setup_memory_store_tables(settings)

    assert "s3cret" not in str(raised.value)
    assert "nowhere.invalid" not in str(raised.value)


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"memory_recall_limit": 0}, id="no recall"),
        pytest.param({"memory_text_limit": 5}, id="a text too short to hold a fact"),
        pytest.param({"memory_max_per_user": 0}, id="a cap of none"),
        pytest.param(
            {"memory_recall_limit": 20, "memory_max_per_user": 10},
            id="a recall above the cap",
        ),
    ],
)
def test_a_setting_out_of_range_is_refused(overrides: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(overrides)


def test_a_blank_extract_model_is_the_chat_model() -> None:
    assert Settings(memory_extract_model="").memory_extract_model is None
