"""The Neo4j driver of the knowledge graph. Task: RAG-6.11 (GraphRAG).

Neo4j is a derived index of the chunks, rebuilt from the entity cache by `--build-graph`; Postgres stays the source of truth. The driver
is built once by whoever owns it (the app, the command, the eval fixture), which also closes it. A dependency that does not answer
becomes `GraphUnavailableError`, raised `from None`: the driver's errors can hold the Cypher text or the server's reply, and neither may
reach a log or an error chain (rule D8, AC12). Only the class of the original error is kept.
"""

import logging
from collections.abc import Awaitable, Callable

from neo4j import AsyncDriver, AsyncGraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from app.config import Settings

logger = logging.getLogger(__name__)

# Seconds to open a connection and to take one from the pool: a dead server must be a quick 503, not a minute of waiting.
CONNECT_TIMEOUT_SECONDS = 5.0
# `execute_read` and `execute_write` retry a failed transaction for 30 s by default, so a dead server took 31 s to give its 503: one retry window
# of a second keeps the promise above. A rerun of the build is its own retry.
RETRY_SECONDS = 1.0


class GraphUnavailableError(RuntimeError):
    """Neo4j does not answer, or answers with an error. The message holds the class of the cause, never its text."""


def create_graph_driver(settings: Settings) -> AsyncDriver | None:
    """The driver for `NEO4J_*`, or `None` when no graph is configured. Opens no connection."""
    if settings.neo4j_uri is None or settings.neo4j_password is None:
        return None
    # At DEBUG the driver's `neo4j.io` logger writes every Cypher statement and its parameters (the entities of a question), whatever
    # LOG_LEVEL says elsewhere: pin the library to ERROR, as the commands do for httpx and aiokafka (D8).
    # Pinned to ERROR, not WARNING: at WARNING `neo4j.session` logs "Transaction failed and will be retried (<the error's text>)", and a server error's text is not ours to log.
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password.get_secret_value()),
        # The driver tells the server which APIs it uses; nothing leaves this machine for it, but the switch is off all the same (P1).
        telemetry_disabled=True,
        # No server notifications: the driver logs them at WARNING with the query text (D8).
        notifications_min_severity="OFF",
        connection_timeout=CONNECT_TIMEOUT_SECONDS,
        connection_acquisition_timeout=CONNECT_TIMEOUT_SECONDS,
        max_transaction_retry_time=RETRY_SECONDS,
    )


async def guarded[T](call: Callable[[], Awaitable[T]]) -> T:
    """Runs a call on the graph and turns every failure of the driver or the server into `GraphUnavailableError`.

    Anything that is not a Neo4j or a connection error is a bug and propagates as one (rule D5).
    """
    try:
        return await call()
    except (DriverError, Neo4jError, OSError) as error:
        # The log names the class only: the driver's message can quote the query.
        logger.warning("neo4j call failed: %s", type(error).__name__)
        raise GraphUnavailableError(type(error).__name__) from None


async def ping(driver: AsyncDriver) -> None:
    """Returns when the server answers a trivial query; raises `GraphUnavailableError` when it does not."""

    async def run() -> None:
        await driver.verify_connectivity()
        async with driver.session() as session:
            result = await session.run("RETURN 1 AS ok")
            await result.consume()

    await guarded(run)
