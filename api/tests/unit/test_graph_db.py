"""The Neo4j driver factory, the error guard and the health probe of the graph (RAG-6.11). No server is needed: a closed port is the dead one."""

import logging
import socket
from typing import Any, cast

import neo4j
import pytest
from neo4j import AsyncDriver
from neo4j.exceptions import ClientError, ServiceUnavailable
from pydantic import SecretStr

from app.config import Settings
from app.core.graph_db import GraphUnavailableError, create_graph_driver, guarded, ping
from app.core.health import Neo4jProbe, ProbeError, build_probes

GRAPH_LOGIN = "a-neo4j-secret-value"
QUERY_TEXT = "MATCH (c:Chunk {secret_name: 'hunter2'}) RETURN c"


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def graph_settings(port: int | None = None, **extra: Any) -> Settings:
    return Settings(
        neo4j_uri=f"bolt://127.0.0.1:{port or closed_port()}",
        neo4j_user="neo4j",
        neo4j_password=SecretStr(GRAPH_LOGIN),
        **extra,
    )


def test_without_an_address_there_is_no_driver() -> None:
    assert create_graph_driver(Settings()) is None


async def test_the_driver_is_built_with_telemetry_and_notifications_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    sentinel = cast(AsyncDriver, object())

    def fake_driver(uri: str, **kwargs: Any) -> AsyncDriver:
        captured.update(kwargs, uri=uri)
        return sentinel

    monkeypatch.setattr(neo4j.AsyncGraphDatabase, "driver", fake_driver)

    driver = create_graph_driver(graph_settings(7687))

    assert driver is sentinel
    assert captured["uri"] == "bolt://127.0.0.1:7687"
    assert captured["auth"] == ("neo4j", GRAPH_LOGIN)
    assert captured["telemetry_disabled"] is True
    assert captured["notifications_min_severity"] == "OFF"


@pytest.mark.parametrize(
    "error",
    [
        ServiceUnavailable(QUERY_TEXT),
        ClientError(QUERY_TEXT),
        ConnectionRefusedError(QUERY_TEXT),
    ],
    ids=["unavailable", "server error", "refused"],
)
async def test_a_driver_error_becomes_one_error_without_its_text(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing() -> None:
        raise error

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(GraphUnavailableError) as caught,
    ):
        await guarded(failing)

    assert str(caught.value) == type(error).__name__
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    assert "hunter2" not in caplog.text
    assert type(error).__name__ in caplog.text


async def test_an_error_that_is_not_a_graph_error_is_not_hidden() -> None:
    async def bug() -> None:
        raise KeyError("a bug")

    with pytest.raises(KeyError):
        await guarded(bug)


async def test_a_server_that_is_not_listening_fails_the_ping() -> None:
    driver = create_graph_driver(graph_settings())
    assert driver is not None
    try:
        with pytest.raises(GraphUnavailableError):
            await ping(driver)
    finally:
        await driver.close()


def test_the_health_check_asks_the_graph_only_while_the_search_is_on() -> None:
    off = [probe.name for probe in build_probes(None, graph_settings())]
    on = [
        probe.name for probe in build_probes(None, graph_settings(retrieval_graph=True))
    ]

    assert off == ["postgres", "redis", "kafka", "ollama"]
    assert on == ["postgres", "redis", "kafka", "ollama", "neo4j"]


async def test_a_graph_that_is_down_fails_the_health_probe_as_a_dependency() -> None:
    probe = Neo4jProbe(graph_settings(retrieval_graph=True))

    with pytest.raises(ProbeError) as caught:
        await probe.check()

    assert caught.value.__cause__ is None
