"""Each probe against a real server where the suite has one, and against nothing. Task: RAG-1.5.

Ollama is a third-party service, so a small local HTTP server stands in for it. No test starts a Kafka broker: the
Kafka probe is only seen failing here, and is checked against the compose stack by hand.
"""

import asyncio
import json
import socket
from collections.abc import AsyncIterator

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from utils.client import client_for

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.health import (
    KafkaProbe,
    ModelNotPulledError,
    OllamaProbe,
    PostgresProbe,
    RedisProbe,
    build_probes,
)
from app.main import create_app
from app.services.health import HealthService


def closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
async def ollama_url() -> AsyncIterator[str]:
    """A server that answers `/api/tags` as Ollama does, with `bge-m3` pulled."""
    body = json.dumps({"models": [{"model": "bge-m3:latest"}]}).encode()

    async def answer(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(
            b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\n"
            + f"content-length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    async with server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


async def test_postgres_that_answers_is_up(database_url: str) -> None:
    engine = create_async_engine(database_url)
    try:
        await PostgresProbe(engine).check()
    finally:
        await engine.dispose()


async def test_postgres_that_is_not_listening_fails() -> None:
    engine = create_async_engine(
        f"postgresql+asyncpg://u:p@127.0.0.1:{closed_port()}/none"
    )
    try:
        with pytest.raises(OSError):
            await PostgresProbe(engine).check()
    finally:
        await engine.dispose()


async def test_postgres_that_refuses_the_database_is_reported_down(
    database_url: str,
) -> None:
    engine = create_async_engine(
        make_url(database_url).set(database="no_such_database")
    )
    try:
        with pytest.raises(ServiceUnavailableError) as raised:
            await HealthService([PostgresProbe(engine)]).check()
    finally:
        await engine.dispose()

    assert raised.value.details == [{"check": "postgres", "status": "down"}]


async def test_redis_that_answers_is_up(redis_settings: Settings) -> None:
    await RedisProbe(redis_settings).check()


async def test_redis_that_is_not_listening_fails() -> None:
    settings = Settings(redis_host="127.0.0.1", redis_port=closed_port())

    with pytest.raises(RedisConnectionError):
        await RedisProbe(settings).check()


async def test_kafka_that_is_not_listening_is_reported_down() -> None:
    probe = KafkaProbe(f"127.0.0.1:{closed_port()}")

    with pytest.raises(ServiceUnavailableError) as raised:
        await HealthService([probe]).check()

    assert raised.value.details == [{"check": "kafka", "status": "down"}]


async def test_ollama_with_the_model_pulled_is_up(ollama_url: str) -> None:
    await OllamaProbe([(ollama_url, "bge-m3")]).check()


async def test_ollama_without_the_model_fails(ollama_url: str) -> None:
    with pytest.raises(ModelNotPulledError):
        await OllamaProbe([(ollama_url, "qwen3:8b")]).check()


async def test_ollama_that_is_not_listening_fails() -> None:
    probe = OllamaProbe([(f"http://127.0.0.1:{closed_port()}", "bge-m3")])

    with pytest.raises(ConnectionError):
        await probe.check()


def test_the_app_checks_all_four_dependencies() -> None:
    probes = build_probes(None, Settings())

    assert [probe.name for probe in probes] == ["postgres", "redis", "kafka", "ollama"]


async def test_a_model_from_a_registry_with_a_port_is_found_untagged() -> None:
    async def list_models(base_url: str) -> set[str]:
        return {"registry:5000/qwen:latest"}

    await OllamaProbe(
        [("http://llm.test", "registry:5000/qwen")], list_models=list_models
    ).check()


async def test_the_route_probes_what_the_app_was_built_with(database_url: str) -> None:
    # No override: the real provider, the app's engine and its settings. Only Postgres is there to answer.
    nowhere = f"127.0.0.1:{closed_port()}"
    app = create_app(
        Settings(
            database_url=database_url,
            redis_host="127.0.0.1",
            redis_port=closed_port(),
            kafka_bootstrap_servers=nowhere,
            ollama_llm=f"http://{nowhere}",
            ollama_emb=f"http://{nowhere}",
        )
    )

    async with client_for(app) as client:
        response = await client.get("/api/v1/health")
    await app.state.engine.dispose()

    assert response.status_code == 503
    assert [detail["check"] for detail in response.json()["error"]["details"]] == [
        "redis",
        "kafka",
        "ollama",
    ]
