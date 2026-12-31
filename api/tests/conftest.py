import os
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from pathlib import Path

import httpx
import pytest
from docker.errors import DockerException
from fastapi import FastAPI
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from time_machine import TimeMachineFixture
from utils.client import running_client
from utils.clock import FROZEN_NOW
from utils.db import (
    build_template,
    create_database,
    database_url_for,
    drop_database,
    new_database_name,
    new_postgres,
    resolve_server_url,
)
from utils.events import FakeEventPublisher
from utils.kafka import (
    KAFKA_START_ERRORS,
    KafkaTarget,
    fail_without_broker,
    new_kafka,
)
from utils.markers import (
    UnplacedTestError,
    eval_requested,
    file_requested,
    markers_for,
)
from utils.neo4j import (
    TEST_LOGIN,
    TEST_USER,
    GraphTarget,
    fail_without_docker,
    new_neo4j,
)
from utils.queue import FakeQueue
from utils.redis import (
    TEST_REDIS_DATABASE,
    RedisTarget,
    new_redis,
    resolve_redis_target,
)
from utils.word_embeddings import WordEmbeddings

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_ROOT = REPO_ROOT / "tests"
EVAL_ROOT = TESTS_ROOT / "eval"
# Collected only when its own file is named, never by the folder (RAG-6.4.a, ADR-140): a full run is the two modules of ADR-131.
BY_FILE_ONLY = (
    EVAL_ROOT / "test_eval_multi_turn.py",
    EVAL_ROOT / "test_eval_graph_search.py",
)


def pytest_configure() -> None:
    # Ragas posts anonymous usage data to its own server unless this is "true" (P1: nothing leaves the machine). Set before any
    # test module imports it, for the whole suite and not only the eval level; assigned, never defaulted, so an environment
    # that says "false" cannot turn it on.
    os.environ["RAGAS_DO_NOT_TRACK"] = "true"


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    # The eval tests (ADR-129) start a database and ingest the corpus with a real model: only a path into tests/eval collects them.
    path = collection_path.resolve()
    if path == EVAL_ROOT or EVAL_ROOT in path.parents:
        params = config.invocation_params
        if not eval_requested(params.args, params.dir, EVAL_ROOT):
            return True
        if path in BY_FILE_ONLY and not file_requested(params.args, params.dir, path):
            return True
    return None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # Level and area come from the folder, so no file can forget a marker; the markers are registered in pyproject.toml.
    for item in items:
        fixtures = item.fixturenames if isinstance(item, pytest.Function) else []
        try:
            names = markers_for(item.path.relative_to(TESTS_ROOT).parts, fixtures)
        except UnplacedTestError as error:
            raise pytest.UsageError(str(error)) from error
        for name in names:
            item.add_marker(name)


class DatabaseEnv(BaseSettings):
    # The environment wins over the file, as in app.config.Settings. The path is absolute
    # because the autouse fixture below runs every test from an empty temp directory.
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env.test", extra="ignore")

    test_database_url: str | None = None
    test_redis_url: str | None = None


@pytest.fixture(scope="session")
def redis_target() -> Iterator[RedisTarget]:
    """The Redis server the queue tests run against: `TEST_REDIS_URL`, else one container for the session."""
    stack = ExitStack()

    def start() -> RedisTarget:
        container = new_redis()
        stack.callback(container.stop)
        container.start()
        return RedisTarget(
            container.get_container_host_ip(),
            int(container.get_exposed_port(container.port)),
        )

    try:
        yield resolve_redis_target(DatabaseEnv().test_redis_url, start)
    finally:
        stack.close()


@pytest.fixture(scope="session")
def graph_target() -> Iterator[GraphTarget]:
    """A disposable Neo4j for the graph tests, one container for the whole session (RAG-6.11); never the development graph."""
    stack = ExitStack()
    container = new_neo4j()
    stack.callback(container.stop)
    try:
        container.start()
    except DockerException as error:
        stack.close()
        fail_without_docker(error)
    try:
        yield GraphTarget(container.get_connection_url(), TEST_USER, TEST_LOGIN)
    finally:
        stack.close()


@pytest.fixture(scope="session")
def kafka_target() -> Iterator[KafkaTarget]:
    """A disposable Kafka broker for the real-broker tests, one container for the whole session (RAG-7.4); never the development broker."""
    stack = ExitStack()
    try:
        try:
            # Built inside the guard: with Docker down the container's own constructor raises. `stop` is registered before
            # `start`, so a broker that times out or exits while starting is still stopped by the `finally` below.
            kafka_broker = new_kafka()
            stack.callback(kafka_broker.stop)
            kafka_broker.start()
        except KAFKA_START_ERRORS as error:
            fail_without_broker(error)
        yield KafkaTarget(kafka_broker.bootstrap_servers())
    finally:
        stack.close()


@pytest.fixture
async def redis_settings(redis_target: RedisTarget) -> AsyncIterator[Settings]:
    """Settings that point at the test Redis, index 15; that index is emptied before and after the test."""
    settings = Settings(
        redis_host=redis_target.host,
        redis_port=redis_target.port,
        redis_database=TEST_REDIS_DATABASE,
        redis_password=(
            SecretStr(redis_target.password) if redis_target.password else None
        ),
    )
    client = Redis(
        host=redis_target.host,
        port=redis_target.port,
        db=TEST_REDIS_DATABASE,
        password=redis_target.password,
    )
    try:
        await client.flushdb()
        yield settings
        await client.flushdb()
    finally:
        await client.aclose()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """The URL of the real Postgres server the database tests run against (rule P8).

    `TEST_DATABASE_URL` wins; without it one pgvector container lives for the whole session (ADR-0006).
    """
    stack = ExitStack()

    def start() -> str:
        container = new_postgres()
        stack.callback(container.stop)
        container.start()
        return container.get_connection_url()

    try:
        yield resolve_server_url(DatabaseEnv().test_database_url, start)
    finally:
        stack.close()


@pytest.fixture(scope="session")
def template_database(
    database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    """The name of a database migrated with `alembic upgrade head` and seeded, built once per session (ADR-0006).

    It is only ever copied, never written to by a test.
    """
    name = build_template(database_url, tmp_path_factory.mktemp("alembic"))
    try:
        yield name
    finally:
        drop_database(database_url, name)


@pytest.fixture(scope="session")
def unseeded_template_database(
    database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    """Like `template_database` but with no seed run: the starting point of the seed tests (task 5.1)."""
    name = build_template(
        database_url, tmp_path_factory.mktemp("alembic-unseeded"), seed=False
    )
    try:
        yield name
    finally:
        drop_database(database_url, name)


@pytest.fixture(scope="module")
def module_database_url(database_url: str, template_database: str) -> Iterator[str]:
    """The URL of a database of this test module's own: a copy of the template, dropped after the module."""
    name = new_database_name("module")
    create_database(database_url, name, template=template_database)
    try:
        yield database_url_for(database_url, name)
    finally:
        drop_database(database_url, name)


@pytest.fixture
def unseeded_database_url(
    database_url: str, unseeded_template_database: str
) -> Iterator[str]:
    """A migrated database that no seed has touched, one per test (the seed tests commit and may not delete rows, rule P6)."""
    name = new_database_name("unseeded")
    create_database(database_url, name, template=unseeded_template_database)
    try:
        yield database_url_for(database_url, name)
    finally:
        drop_database(database_url, name)


@pytest.fixture
async def unseeded_session_factory(
    unseeded_database_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def db_engine(module_database_url: str) -> AsyncIterator[AsyncEngine]:
    """The app's engine on the module's database. What a test commits through it stays for the module."""
    engine = create_engine(Settings(database_url=module_database_url))
    assert engine is not None
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session whose work is rolled back when the test ends, commits included.

    The outer transaction belongs to the connection; the session's own commit only releases a SAVEPOINT.
    """
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


@pytest.fixture
def frozen_clock(time_machine: TimeMachineFixture) -> TimeMachineFixture:
    """The process clock stopped at FROZEN_NOW; `frozen_clock.shift(timedelta(...))` moves it, nothing else does.

    For expiry tests: shift past the limit instead of sleeping. It moves this process only, so a database default such as
    CURRENT_TIMESTAMP still reads the server's clock; services pass `utc_now()` themselves. It does not touch
    `time.monotonic`, so the event loop and the database drivers keep real time.
    """
    time_machine.move_to(FROZEN_NOW, tick=False)
    return time_machine


@pytest.fixture
def queue() -> FakeQueue:
    """A fresh queue that records enqueued jobs; pass it to the code under test where the real queue goes."""
    return FakeQueue()


@pytest.fixture
def asgi_app(module_database_url: str) -> FastAPI:
    """The real app from `create_app`, on this module's database. Routes a test adds to it live for that test only."""
    return create_app(Settings(database_url=module_database_url))


@pytest.fixture
async def client(asgi_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client on `asgi_app`, with the lifespan started before the test and stopped after it.

    It needs a database (Docker or TEST_DATABASE_URL). A test without one uses
    `running_client(create_app(Settings()))` directly.
    """
    async with running_client(asgi_app) as http_client:
        yield http_client


@pytest.fixture(autouse=True)
def offline_turn_events(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's sender of finished-turn events talks to a fake bus in every test (RAG-6.13): a chat test must never reach Kafka."""
    monkeypatch.setattr(
        "app.main.KafkaEventPublisher", lambda _settings: FakeEventPublisher()
    )


@pytest.fixture(autouse=True)
def offline_memory_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The memory store embeds with a fake in every test (RAG-6.13): the network boundary is Ollama, and a chat test must never reach it for a recall."""
    monkeypatch.setattr(
        "app.core.memory_store.create_embeddings", lambda _settings: WordEmbeddings()
    )


@pytest.fixture(autouse=True)
def isolated_settings_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[None]:
    # Settings read variables from the process and a .env in the working directory; an
    # empty directory and cleared variables keep a developer's own setup out of every test.
    monkeypatch.chdir(tmp_path)
    for name in (
        "APP_ENV",
        "PORT",
        "CORS_ORIGINS",
        "LOG_LEVEL",
        "MAX_REQUEST_BODY_BYTES",
        "SHUTDOWN_TIMEOUT_SECONDS",
        "DATABASE_URL",
        "REDIS_HOST",
        "REDIS_PORT",
        "REDIS_DATABASE",
        "REDIS_PASSWORD",
        "LANGFUSE_BASE_URL",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "JWT_SECRET",
        "JWT_REFRESH_TOKEN_SECRET",
        "JWT_ACCESS_TOKEN_EXPIRES_IN",
        "JWT_REFRESH_TOKEN_EXPIRES_IN",
        "OLLAMA_LLM",
        "OLLAMA_EMB",
        "OLLAMA_LLM_MODEL",
        "OLLAMA_EMB_MODEL",
        "VECTOR_DIMENSION",
        "KAFKA_BOOTSTRAP_SERVERS",
        "KAFKA_DOCUMENT_ADDED_TOPIC",
        "CORPUS_DIR",
        "KAFKA_INGEST_GROUP_ID",
        "KAFKA_REQUEST_TIMEOUT_SECONDS",
        "KAFKA_ACKS",
        "KAFKA_ENABLE_IDEMPOTENCE",
        "KAFKA_TOPIC_PARTITIONS",
        "KAFKA_TOPIC_REPLICATION_FACTOR",
        "KAFKA_AUTO_OFFSET_RESET",
        "KAFKA_POLL_SECONDS",
        "KAFKA_IDLE_CHECK_SECONDS",
        "LLM_PROVIDER",
        "EVENTS_BACKEND",
        "CORPUS_STORE",
        "AWS_REGION",
        "AWS_S3_BUCKET",
        "AWS_SQS_QUEUE_URL",
        "BEDROCK_LLM_MODEL_ID",
        "BEDROCK_EMBEDDING_MODEL_ID",
        "CHUNK_SIZE",
        "CHUNK_OVERLAP",
        "EMBEDDING_BATCH_SIZE",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
