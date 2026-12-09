"""The event seam: an `EventPublisher` protocol and its Kafka implementation. Task: RAG-3.2 (ADR-115).

It follows `app/core/queue.py`: callers take the protocol, tests inject `FakeEventPublisher` (tests/utils/events.py), and
production uses `KafkaEventPublisher`, which connects on first use, so nothing opens a connection at import or at boot.
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Protocol

from aiokafka import AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import KafkaError, TopicAlreadyExistsError
from pydantic import BaseModel

from app.config import Settings

logger = logging.getLogger(__name__)

# How long one Kafka call has to answer. A dead broker fails the command in about this time instead of hanging.
KAFKA_TIMEOUT_SECONDS = 5.0

UNAVAILABLE_MESSAGE = "cannot reach Kafka: check that the broker is running and that KAFKA_BOOTSTRAP_SERVERS points at it"

# What "Kafka is down" looks like. A refused connection and asyncio's timeout are OSError. Any other error is a bug or a
# bad configuration and reaches the caller as itself (rule D5).
_UNAVAILABLE = (KafkaError, OSError)


class EventBusUnavailableError(RuntimeError):
    """Kafka could not be reached or did not acknowledge in time. The original error is the `__cause__`.

    The text names the setting and never its value, and carries nothing of the event.
    """


class EventPublisher(Protocol):
    """What a caller needs from the event bus: make sure a topic exists, send keyed events to it, and let go."""

    async def ensure_topic(self, topic: str) -> None: ...

    async def publish(self, topic: str, key: str, event: BaseModel) -> None: ...

    async def close(self) -> None: ...


class KafkaEventPublisher:
    """Publishes JSON events to Kafka. At-least-once: `acks=all` and an idempotent producer, acknowledged one by one."""

    def __init__(
        self,
        settings: Settings,
        *,
        timeout: float = KAFKA_TIMEOUT_SECONDS,
        producer_factory: Callable[..., AIOKafkaProducer] = AIOKafkaProducer,
        admin_factory: Callable[..., AIOKafkaAdminClient] = AIOKafkaAdminClient,
    ) -> None:
        self._bootstrap_servers = settings.kafka_bootstrap_servers
        self._timeout = timeout
        self._producer_factory = producer_factory
        self._admin_factory = admin_factory
        # Owned by the event loop that runs the command: one producer, started by the first `publish`.
        self._producer: AIOKafkaProducer | None = None
        self._lock = asyncio.Lock()

    @property
    def _timeout_ms(self) -> int:
        return int(self._timeout * 1000)

    async def _get_producer(self) -> AIOKafkaProducer:
        async with self._lock:
            if self._producer is None:
                producer = self._producer_factory(
                    bootstrap_servers=self._bootstrap_servers,
                    acks="all",
                    enable_idempotence=True,
                    request_timeout_ms=self._timeout_ms,
                )
                try:
                    await producer.start()
                except BaseException:
                    # A producer that did not start still holds its client; a later call starts a new one.
                    await producer.stop()
                    raise
                self._producer = producer
            return self._producer

    async def ensure_topic(self, topic: str) -> None:
        """Create `topic` with one partition and one replica (one node, ADR-109); an existing topic is left as it is."""
        client = self._admin_factory(
            bootstrap_servers=self._bootstrap_servers,
            request_timeout_ms=self._timeout_ms,
        )
        try:
            async with asyncio.timeout(self._timeout):
                await client.start()
                await client.create_topics(
                    [NewTopic(name=topic, num_partitions=1, replication_factor=1)]
                )
        except TopicAlreadyExistsError:
            # Its partition count is not ours to change: a second run must work.
            logger.info("topic %s already exists", topic)
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        finally:
            await client.close()

    async def publish(self, topic: str, key: str, event: BaseModel) -> None:
        # The key keeps every event of one file on one partition, in order.
        value = event.model_dump_json().encode()
        try:
            async with asyncio.timeout(self._timeout):
                producer = await self._get_producer()
                await producer.send_and_wait(topic, value=value, key=key.encode())
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error

    async def close(self) -> None:
        async with self._lock:
            producer, self._producer = self._producer, None
        if producer is not None:
            await producer.stop()
