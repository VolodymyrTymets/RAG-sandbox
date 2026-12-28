"""`--setup-checkpointer` on a real Postgres (RAG-6.12, ADR-150): the four tables, a second run, and a saver that round-trips state."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver, empty_checkpoint
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cli import main
from app.config import Settings
from app.core.checkpointer import (
    CHECKPOINT_TABLES,
    create_checkpoint_pool,
    open_checkpointer,
    setup_checkpoint_tables,
)

pytestmark = pytest.mark.db


async def tables_of(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name LIKE 'checkpoint%'"
            )
        )
        return set(rows.scalars().all())


async def test_the_template_database_already_holds_the_four_tables(
    db_engine: AsyncEngine,
) -> None:
    assert await tables_of(db_engine) == CHECKPOINT_TABLES


async def test_running_the_setup_again_changes_nothing(
    db_engine: AsyncEngine, module_database_url: str
) -> None:
    settings = Settings(database_url=module_database_url, app_env="test")

    await setup_checkpoint_tables(settings)
    await setup_checkpoint_tables(settings)

    assert await tables_of(db_engine) == CHECKPOINT_TABLES


@pytest.fixture
async def saver(module_database_url: str) -> AsyncIterator[BaseCheckpointSaver[str]]:
    pool = create_checkpoint_pool(
        Settings(database_url=module_database_url, app_env="test")
    )
    assert pool is not None
    opened = await open_checkpointer(pool)
    try:
        yield opened
    finally:
        await pool.close()


async def test_a_checkpoint_written_through_the_saver_is_read_back(
    saver: BaseCheckpointSaver[str],
) -> None:
    config: RunnableConfig = {"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}
    checkpoint = empty_checkpoint()
    saved = await saver.aput(config, checkpoint, {"source": "input", "step": 0}, {})

    found = await saver.aget_tuple(saved)

    assert found is not None
    assert found.checkpoint["id"] == checkpoint["id"]


def test_the_command_exits_zero_against_the_database_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    module_database_url: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", module_database_url)

    status = main(["--setup-checkpointer"])

    assert (status, capsys.readouterr().out) == (0, "checkpoint tables are ready\n")


async def test_a_pool_whose_connections_were_killed_serves_the_next_read(
    db_engine: AsyncEngine, module_database_url: str
) -> None:
    pool = create_checkpoint_pool(
        Settings(database_url=module_database_url, app_env="test")
    )
    assert pool is not None
    saver = await open_checkpointer(pool)
    config: RunnableConfig = {"configurable": {"thread_id": "t", "checkpoint_ns": ""}}
    try:
        await saver.aget_tuple(config)
        async with db_engine.connect() as admin:
            await admin.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE pid <> pg_backend_pid() AND datname = current_database() "
                    "AND application_name = ''"
                )
            )
        await asyncio.wait_for(saver.aget_tuple(config), 10)
    finally:
        await pool.close()
