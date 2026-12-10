"""`KafkaEventPublisher`, the Kafka side of `EventPublisher` (RAG-3.2, ADR-115)."""

import asyncio
import logging
from collections.abc import Callable

from aiokafka import AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import KafkaError, TopicAlreadyExistsError, for_code
from pydantic import BaseModel

from app.config import Settings
from app.core.events.protocols import (
    KAFKA_UNAVAILABLE,
    UNAVAILABLE_MESSAGE,
    EventBusRejectedError,
    EventBusUnavailableError,
    rejected,
)

logger = logging.getLogger(__name__)


class KafkaEventPublisher:
    """Publishes JSON events to Kafka, acknowledged one by one. At-least-once with the default `kafka_acks` of `all`."""

    def __init__(
        self,
        settings: Settings,
        *,
        producer_factory: Callable[..., AIOKafkaProducer] = AIOKafkaProducer,
        admin_factory: Callable[..., AIOKafkaAdminClient] = AIOKafkaAdminClient,
    ) -> None:
        self._bootstrap_servers = settings.kafka_bootstrap_servers
        self._timeout = settings.kafka_request_timeout_seconds
        # aiokafka takes 0 and 1 as numbers.
        self._acks: int | str = (
            "all" if settings.kafka_acks == "all" else int(settings.kafka_acks)
        )
        self._enable_idempotence = settings.kafka_enable_idempotence
        self._partitions = settings.kafka_topic_partitions
        self._replication_factor = settings.kafka_topic_replication_factor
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
                    acks=self._acks,
                    enable_idempotence=self._enable_idempotence,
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
        """Create `topic` with the configured partitions and replicas; an existing topic is left as it is."""
        client = self._admin_factory(
            bootstrap_servers=self._bootstrap_servers,
            request_timeout_ms=self._timeout_ms,
        )
        try:
            async with asyncio.timeout(self._timeout):
                await client.start()
                response = await client.create_topics(
                    [
                        NewTopic(
                            name=topic,
                            num_partitions=self._partitions,
                            replication_factor=self._replication_factor,
                        )
                    ]
                )
        except KAFKA_UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise rejected(error) from error
        finally:
            await client.close()
        # The library does not raise for a topic the broker refused: the answer carries an error code per topic.
        for _name, error_code, *_details in response.topic_errors:
            if error_code == 0:
                continue
            refused = for_code(error_code)
            if refused is TopicAlreadyExistsError:
                # Its partition count is not ours to change: a second run must work.
                logger.info("topic %s already exists", topic)
                continue
            raise EventBusRejectedError(
                f"Kafka could not create topic {topic}: {refused.__name__}"
            )

    async def publish(self, topic: str, key: str, event: BaseModel) -> None:
        # The key keeps every event of one file on one partition, in order.
        value = event.model_dump_json().encode()
        try:
            async with asyncio.timeout(self._timeout):
                producer = await self._get_producer()
                await producer.send_and_wait(topic, value=value, key=key.encode())
        except KAFKA_UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise rejected(error) from error

    async def close(self) -> None:
        async with self._lock:
            producer, self._producer = self._producer, None
        if producer is not None:
            await producer.stop()
