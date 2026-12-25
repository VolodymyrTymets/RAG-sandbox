"""Where the graph tests get their Neo4j: one disposable container per session (RAG-6.11; mirrors tests/utils/redis.py).

Never the development graph: the build deletes nodes whose chunk is not live, so a test pointed at the development volume could wipe it.
The image is the one of `docker-compose.yml`; `test_neo4j_image.py` fails when the two differ.
"""

from dataclasses import dataclass

import pytest
from docker.errors import DockerException
from pydantic import SecretStr
from testcontainers.community.neo4j import Neo4jContainer

from app.config import Settings

NEO4J_IMAGE = "neo4j:5.26-community"
# Neo4j refuses a password under eight characters.
TEST_USER = "neo4j"
TEST_LOGIN = "test-graph-login"


@dataclass(frozen=True)
class GraphTarget:
    uri: str
    user: str
    password: str

    def settings(self, *, retrieval_graph: bool = False) -> Settings:
        """Settings that point at this container."""
        return Settings(
            neo4j_uri=self.uri,
            neo4j_user=self.user,
            neo4j_password=SecretStr(self.password),
            retrieval_graph=retrieval_graph,
        )


def new_neo4j() -> Neo4jContainer:
    """A Neo4j container, not started (the caller registers `stop` first, as with the Postgres one)."""
    return Neo4jContainer(NEO4J_IMAGE, username=TEST_USER, password=TEST_LOGIN)


def fail_without_docker(error: DockerException) -> None:
    """A Docker failure is a test failure, not a skip: a skipped graph test would pass without proving anything."""
    pytest.fail(
        f"no Neo4j for the graph tests: Docker is not available ({error}); start Docker (see docs/RUNBOOK.md)",
        pytrace=False,
    )
