"""One probe per dependency of the service. Task: RAG-1.5 (ADR-110).

A probe returns when its dependency answers and raises when it does not. Each opens what it needs for the one
check and closes it, so nothing connects at boot. The time limit is the caller's (`app/services/health.py`).
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

import httpx
from aiokafka.admin import AIOKafkaAdminClient
from aiokafka.errors import KafkaError
from ollama import AsyncClient, ResponseError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.core.graph_db import GraphUnavailableError, create_graph_driver, ping

# How long one dependency has to answer.
CHECK_TIMEOUT_SECONDS = 2.0


class Probe(Protocol):
    name: str

    async def check(self) -> None: ...


class ProbeError(RuntimeError):
    """A dependency answered, or is configured, in a way that does not let the service use it."""


class DatabaseNotConfiguredError(ProbeError):
    """`DATABASE_URL` is not set, so there is no database to reach."""


class ModelNotPulledError(ProbeError):
    """Ollama answers but does not have a model the settings name."""


# What "the dependency is down" looks like, per client library. Anything else is a bug and must surface as one
# (rule D5). A refused connection and a timeout are OSError; ValueError is an answer that does not parse.
DEPENDENCY_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    ValueError,
    ProbeError,
    SQLAlchemyError,
    RedisError,
    KafkaError,
    ResponseError,
    httpx.HTTPError,
)


class PostgresProbe:
    name = "postgres"

    def __init__(self, engine: AsyncEngine | None) -> None:
        self._engine = engine

    async def check(self) -> None:
        if self._engine is None:
            raise DatabaseNotConfiguredError
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))


class RedisProbe:
    name = "redis"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def check(self) -> None:
        password = self._settings.redis_password
        async with Redis(
            host=self._settings.redis_host,
            port=self._settings.redis_port,
            db=self._settings.redis_database,
            password=password.get_secret_value() if password else None,
        ) as client:
            await client.ping()


class KafkaProbe:
    name = "kafka"

    def __init__(self, bootstrap_servers: str) -> None:
        self._bootstrap_servers = bootstrap_servers

    async def check(self) -> None:
        client = AIOKafkaAdminClient(
            bootstrap_servers=self._bootstrap_servers,
            request_timeout_ms=int(CHECK_TIMEOUT_SECONDS * 1000),
        )
        try:
            await client.start()
            await client.describe_cluster()
        finally:
            await client.close()


async def list_ollama_models(base_url: str) -> set[str]:
    """The names of the models pulled on the Ollama server at `base_url`."""
    async with AsyncClient(host=base_url) as client:
        response = await client.list()
    return {model.model for model in response.models if model.model}


class OllamaProbe:
    name = "ollama"

    def __init__(
        self,
        targets: Sequence[tuple[str, str]],
        *,
        list_models: Callable[[str], Awaitable[set[str]]] = list_ollama_models,
    ) -> None:
        # (base URL, model) pairs: the LLM and the embeddings may live on different servers.
        self._targets = tuple(targets)
        self._list_models = list_models

    async def check(self) -> None:
        for base_url, model in self._targets:
            # Ollama lists a model pulled without a tag as `name:latest`.
            # Only the last path segment can hold the tag: a registry host may have a port.
            tagged = ":" in model.rsplit("/", 1)[-1]
            wanted = model if tagged else f"{model}:latest"
            if wanted not in await self._list_models(base_url):
                raise ModelNotPulledError


class Neo4jProbe:
    """The knowledge graph (RAG-6.11). Built only while `RETRIEVAL_GRAPH` is on: a stack without the `graph` profile stays healthy."""

    name = "neo4j"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def check(self) -> None:
        driver = create_graph_driver(self._settings)
        if driver is None:
            raise ProbeError
        try:
            await ping(driver)
        except GraphUnavailableError:
            # `ProbeError` is what the service counts as "down"; the cause was logged by class in `graph_db`.
            raise ProbeError from None
        finally:
            await driver.close()


def build_probes(engine: AsyncEngine | None, settings: Settings) -> list[Probe]:
    probes: list[Probe] = [
        PostgresProbe(engine),
        RedisProbe(settings),
        KafkaProbe(settings.kafka_bootstrap_servers),
        OllamaProbe(
            [
                (settings.ollama_llm, settings.ollama_llm_model),
                (settings.ollama_emb, settings.ollama_emb_model),
            ]
        ),
    ]
    if settings.retrieval_graph:
        probes.append(Neo4jProbe(settings))
    return probes
