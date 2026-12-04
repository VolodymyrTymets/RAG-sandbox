from collections.abc import AsyncIterator
from typing import Annotated
from unittest.mock import create_autospec

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import QueuePool
from utils.client import client_for

from app.config import Settings
from app.core.db import get_session
from app.main import create_app
from app.seeds.runner import run_seeds

Session = Annotated[AsyncSession, Depends(get_session)]


def connections_checked_out(app: FastAPI) -> int:
    """Connections the app's pool has handed out and not got back: 0 once every session is closed."""
    engine: AsyncEngine = app.state.engine
    assert isinstance(engine.pool, QueuePool)
    return engine.pool.checkedout()


def add_session_routes(
    app: FastAPI, seen: list[tuple[AsyncSession, bool]] | None = None
) -> None:
    # The app has no database route yet, so the test adds its own to this instance.
    @app.get("/api/v1/_select_one")
    async def select_one(session: Session) -> dict[str, int]:
        value = (await session.execute(text("SELECT 1"))).scalar_one()
        if seen is not None:
            seen.append((session, session.in_transaction()))
        return {"value": value}

    @app.post("/api/v1/_write_then_fail")
    async def write_then_fail(session: Session) -> None:
        await session.execute(
            text("INSERT INTO poc_session_rollback_probe (id) VALUES (1)")
        )
        raise RuntimeError("boom")


@pytest.fixture
async def app(module_database_url: str) -> AsyncIterator[FastAPI]:
    """The real app on the real database, with its lifespan running.

    The module's database, not the server's default one: the lifespan seeds (task 5.1), which needs the migrated schema.
    """
    app = create_app(Settings(database_url=module_database_url))
    seen: list[tuple[AsyncSession, bool]] = []
    app.state.seen = seen
    add_session_routes(app, seen)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def probe_table(module_database_url: str) -> AsyncIterator[AsyncEngine]:
    """A real table, made and dropped through a second engine, so the test reads what was committed."""
    engine = create_async_engine(module_database_url)
    async with engine.begin() as connection:
        await connection.execute(
            text("DROP TABLE IF EXISTS poc_session_rollback_probe")
        )
        await connection.execute(
            text("CREATE TABLE poc_session_rollback_probe (id integer)")
        )
    yield engine
    async with engine.begin() as connection:
        await connection.execute(text("DROP TABLE poc_session_rollback_probe"))
    await engine.dispose()


async def test_a_session_runs_select_one(app: FastAPI) -> None:
    async with client_for(app) as client:
        response = await client.get("/api/v1/_select_one")

    assert (response.status_code, response.json()) == (200, {"value": 1})


async def test_each_request_gets_its_own_session_and_it_is_closed_after(
    app: FastAPI,
) -> None:
    async with client_for(app) as client:
        await client.get("/api/v1/_select_one")
        await client.get("/api/v1/_select_one")

    (first, first_open), (second, second_open) = app.state.seen
    assert first is not second
    assert (first_open, second_open) == (True, True)
    assert (first.in_transaction(), second.in_transaction()) == (False, False)
    assert connections_checked_out(app) == 0


async def test_a_failing_request_leaves_nothing_committed(
    app: FastAPI, probe_table: AsyncEngine
) -> None:
    async with client_for(app) as client:
        with pytest.raises(RuntimeError, match="boom"):
            await client.post("/api/v1/_write_then_fail")

    async with probe_table.connect() as connection:
        rows = (
            await connection.execute(
                text("SELECT count(*) FROM poc_session_rollback_probe")
            )
        ).scalar_one()
    assert rows == 0
    # The connection is back in the pool, so the session was closed and rolled back, not leaked.
    assert connections_checked_out(app) == 0


async def test_without_a_database_url_the_app_boots_and_health_answers() -> None:
    app = create_app(Settings())

    async with app.router.lifespan_context(app), client_for(app) as client:
        # WHY: /health is about the dependencies from RAG-1.5 on; this asks only whether the process is up (RAG-1.5).
        response = await client.get("/api/v1/health/live")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


async def test_without_a_database_url_a_session_route_names_the_setting_in_the_error() -> (
    None
):
    app = create_app(Settings())
    add_session_routes(app)

    async with client_for(app) as client:
        with pytest.raises(RuntimeError, match="DATABASE_URL"):
            await client.get("/api/v1/_select_one")


async def test_without_a_database_url_the_client_gets_a_500_that_does_not_name_it() -> (
    None
):
    # `Settings()` defaults to `local`, the one environment whose 500 body carries the traceback (contract of task 4.2),
    # so this test names a non-local one: the contract is "no stack outside local" (issue I.10).
    app = create_app(Settings(app_env="test"))
    add_session_routes(app)

    async with client_for(app, raise_app_exceptions=False) as client:
        response = await client.get("/api/v1/_select_one")

    assert response.status_code == 500
    assert "DATABASE_URL" not in response.text


async def test_the_lifespan_disposes_the_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_autospec(AsyncEngine, instance=True)
    # Patched where app.main looks the name up; nothing connects to a database.
    monkeypatch.setattr("app.main.create_engine", lambda _settings: engine)
    # WHY: this test is about disposing the engine, and the mock engine cannot run SQL; seeding is tested in
    # test_db_seed_entrypoints.py (POC-5.1).
    monkeypatch.setattr("app.main.run_seeds", create_autospec(run_seeds))
    app = create_app(Settings(database_url="postgresql+asyncpg://u:p@localhost/db"))

    async with app.router.lifespan_context(app):
        engine.dispose.assert_not_awaited()

    engine.dispose.assert_awaited_once()
