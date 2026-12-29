"""Where the real-broker tests get their Kafka: one disposable container per session (RAG-7.4; mirrors tests/utils/neo4j.py).

Never the development broker: a test names its own topic and group, but it also must not depend on what the stack holds.
The image is the one of `docker-compose.yml`; `test_kafka_image.py` fails when the two differ.
"""

import io
import tarfile
import time
from dataclasses import dataclass
from typing import Self

import pytest
from docker.errors import DockerException
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

KAFKA_IMAGE = "apache/kafka:4.3.2"
# The port a client on the host reaches; the broker advertises the host's mapped port for it, which is known only after the start.
CLIENT_PORT = 9092
# The port the broker uses to talk to itself, never published.
BROKER_PORT = 19092
START_SCRIPT = "/tc-start.sh"
START_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class KafkaTarget:
    bootstrap_servers: str


class KafkaBroker(DockerContainer):
    """One KRaft node of the compose image, started in two steps.

    The container waits for a script; once Docker has mapped the client port, the script is written with the broker's
    advertised address (`host:mapped port`) and starts the image's own entrypoint. Without it the broker would tell every
    client to connect to an address that is not reachable from the host (the reason for the same trick in testcontainers'
    own `KafkaContainer`).
    """

    def __init__(self, image: str = KAFKA_IMAGE) -> None:
        super().__init__(image)
        self.with_exposed_ports(CLIENT_PORT)
        for name, value in {
            "KAFKA_NODE_ID": "1",
            "KAFKA_PROCESS_ROLES": "broker,controller",
            "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
            "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
            "KAFKA_LISTENERS": f"PLAINTEXT://:{CLIENT_PORT},BROKER://:{BROKER_PORT},CONTROLLER://:9093",
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT,BROKER:PLAINTEXT",
            "KAFKA_INTER_BROKER_LISTENER_NAME": "BROKER",
            # One node: the internal topics cannot have more than one replica (as in docker-compose.yml).
            "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
            "KAFKA_SHARE_COORDINATOR_STATE_TOPIC_REPLICATION_FACTOR": "1",
            "KAFKA_SHARE_COORDINATOR_STATE_TOPIC_MIN_ISR": "1",
            "KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
            # The compose file's cap, for the same reason (16 GB machine, P4).
            "KAFKA_HEAP_OPTS": "-Xms256m -Xmx512m",
        }.items():
            self.with_env(name, value)

    def bootstrap_servers(self) -> str:
        return f"{self.get_container_host_ip()}:{self.get_exposed_port(CLIENT_PORT)}"

    def start(self) -> Self:
        self.with_command(
            f'sh -c "while [ ! -f {START_SCRIPT} ]; do sleep 0.1; done; sh {START_SCRIPT}"'
        )
        super().start()
        script = (
            f"export KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://{self.bootstrap_servers()},BROKER://localhost:{BROKER_PORT}\n"
            "exec /etc/kafka/docker/run\n"
        ).encode()
        self._put_file(script, START_SCRIPT)
        wait = LogMessageWaitStrategy(r".*Kafka Server started.*")
        wait.with_startup_timeout(START_TIMEOUT_SECONDS)
        wait.wait_until_ready(self)
        return self

    def _put_file(self, content: bytes, path: str) -> None:
        with io.BytesIO() as archive:
            with tarfile.TarFile(fileobj=archive, mode="w") as tar:
                info = tarfile.TarInfo(name=path.lstrip("/"))
                info.size = len(content)
                info.mtime = int(time.time())
                tar.addfile(info, io.BytesIO(content))
            archive.seek(0)
            self.get_wrapped_container().put_archive("/", archive)


def new_kafka() -> KafkaBroker:
    """A Kafka container, not started (the caller registers `stop` first, as with the Postgres one)."""
    return KafkaBroker()


def fail_without_broker(error: BaseException) -> None:
    """A broker that cannot start is a test failure, not a skip: a skipped e2e test would pass without proving anything."""
    pytest.fail(
        f"no Kafka for the e2e tests: the broker did not start ({type(error).__name__}: {error}); "
        "start Docker (see docs/RUNBOOK.md)",
        pytrace=False,
    )


# Docker down or refusing (`DockerException`), a start that times out or loses its port (`OSError`: `TimeoutError`, `ConnectionError`), and a
# container that exits before it is ready (`RuntimeError`: the wait strategy's, and testcontainers' `ContainerStartException`).
KAFKA_START_ERRORS = (DockerException, OSError, RuntimeError)
