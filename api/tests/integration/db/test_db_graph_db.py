"""The Neo4j driver against a real server (RAG-6.11): it answers, a wrong login is one error, and no query text reaches a log."""

import logging

import pytest
from pydantic import SecretStr
from utils.neo4j import GraphTarget

from app.core.graph_db import (
    GraphUnavailableError,
    create_graph_driver,
    guarded,
    ping,
)
from app.core.health import Neo4jProbe

UNKNOWN_LABEL = "NoSuchLabelForTheLogTest"


async def test_a_running_server_answers_the_ping(graph_target: GraphTarget) -> None:
    driver = create_graph_driver(graph_target.settings())
    assert driver is not None
    try:
        await ping(driver)
    finally:
        await driver.close()


async def test_a_wrong_login_is_the_one_graph_error_and_names_no_secret(
    graph_target: GraphTarget,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = graph_target.settings().model_copy(
        update={"neo4j_password": SecretStr("another-wrong-login")}
    )
    driver = create_graph_driver(settings)
    assert driver is not None
    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(GraphUnavailableError):
            await ping(driver)
    finally:
        await driver.close()

    assert "another-wrong-login" not in caplog.text
    assert graph_target.password not in caplog.text


async def test_a_query_on_an_empty_graph_logs_no_query_text(
    graph_target: GraphTarget,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Server notifications ("the label does not exist") are what the driver logs with the Cypher text; they are switched off (AC12).
    driver = create_graph_driver(graph_target.settings())
    assert driver is not None

    async def run() -> None:
        async with driver.session() as session:
            result = await session.run(f"MATCH (n:{UNKNOWN_LABEL}) RETURN n")
            await result.consume()

    try:
        with caplog.at_level(logging.DEBUG):
            await guarded(run)
    finally:
        await driver.close()

    assert UNKNOWN_LABEL not in caplog.text


async def test_the_health_probe_passes_for_a_running_server(
    graph_target: GraphTarget,
) -> None:
    await Neo4jProbe(graph_target.settings(retrieval_graph=True)).check()
