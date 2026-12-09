"""The event seam: `EventPublisher` and `EventConsumer` protocols and their Kafka implementations.

Tasks: RAG-3.2 (the publisher, ADR-115) and RAG-3.3 (the consumer, ADR-118).

It follows `app/core/queue.py`: callers take the protocol, tests inject `FakeEventPublisher` and `FakeEventConsumer`
(tests/utils/events.py), and production uses `KafkaEventPublisher` and `KafkaEventConsumer`, which connect on first use,
so nothing opens a connection at import or at boot.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import (
    KafkaConnectionError,
    KafkaError,
    KafkaTimeoutError,
    TopicAlreadyExistsError,
    for_code,
)
from pydantic import BaseModel

from app.config import Settings

logger = logging.getLogger(__name__)

# How long one Kafka call has to answer. A dead broker fails the command in about this time instead of hanging.
KAFKA_TIMEOUT_SECONDS = 5.0

UNAVAILABLE_MESSAGE = "cannot reach Kafka: check that the broker is running and that KAFKA_BOOTSTRAP_SERVERS points at it"

# What "Kafka is down" looks like. A refused connection and asyncio's timeout are OSError. Every other Kafka error is
# an answer: the broker was reached and refused (`EventBusRejectedError`). Anything that is not a Kafka error is a bug and
# reaches the caller as itself (rule D5).
_UNAVAILABLE = (KafkaConnectionError, KafkaTimeoutError, OSError)


class EventBusError(RuntimeError):
    """Base of the errors of the event bus. The original error, when there is one, is the `__cause__`.

    No text of it names a setting's value or carries any of the event.
    """


class EventBusUnavailableError(EventBusError):
    """Kafka could not be reached or did not acknowledge in time."""


class EventBusRejectedError(EventBusError):
    """Kafka answered and refused: a bad topic name, a missing permission, a message that is too large."""


def _rejected(error: KafkaError) -> EventBusRejectedError:
    # The class name is what tells a reader why: it is the library's name for the broker's error code.
    return EventBusRejectedError(f"Kafka refused the request: {type(error).__name__}")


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
                response = await client.create_topics(
                    [NewTopic(name=topic, num_partitions=1, replication_factor=1)]
                )
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise _rejected(error) from error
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
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise _rejected(error) from error

    async def close(self) -> None:
        async with self._lock:
            producer, self._producer = self._producer, None
        if producer is not None:
            await producer.stop()


# How long a consumer may read nothing before it asks the broker whether it is still there. aiokafka's fetcher retries
# a lost broker forever and logs each failure, so `getmany` just keeps returning nothing (measured in RAG-3.3): without
# this check an idle consumer of a dead broker would never end.
IDLE_CHECK_AFTER_SECONDS = 10.0


@dataclass(frozen=True)
class ConsumedEvent:
    """One record as read from a topic: its place (to commit it) and its bytes (for the caller to parse)."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None


class EventConsumer(Protocol):
    """What a caller needs to read events: wait a while for the next one, say it is done, and let go."""

    async def poll(self, wait_seconds: float) -> ConsumedEvent | None:
        """The next event, or None if none arrived within `wait_seconds`."""
        ...

    async def commit(self, event: ConsumedEvent) -> None:
        """Record that `event` and everything before it on its partition is handled."""
        ...

    async def close(self) -> None: ...


class KafkaEventConsumer:
    """Reads one topic as a member of a consumer group. At-least-once: nothing is committed until the caller says so."""

    def __init__(
        self,
        settings: Settings,
        *,
        topic: str,
        group_id: str,
        timeout: float = KAFKA_TIMEOUT_SECONDS,
        idle_check_after: float = IDLE_CHECK_AFTER_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        consumer_factory: Callable[..., AIOKafkaConsumer] = AIOKafkaConsumer,
    ) -> None:
        self._bootstrap_servers = settings.kafka_bootstrap_servers
        self._topic = topic
        self._group_id = group_id
        self._timeout = timeout
        self._idle_check_after = idle_check_after
        self._clock = clock
        self._consumer_factory = consumer_factory
        # Owned by the event loop that runs the command: one consumer, started by the first `poll`.
        self._consumer: AIOKafkaConsumer | None = None
        self._lock = asyncio.Lock()
        # When the current run of empty polls began; None while events are arriving.
        self._idle_since: float | None = None

    @property
    def _timeout_ms(self) -> int:
        return int(self._timeout * 1000)

    async def _get_consumer(self) -> AIOKafkaConsumer:
        async with self._lock:
            if self._consumer is None:
                consumer = self._consumer_factory(
                    self._topic,
                    bootstrap_servers=self._bootstrap_servers,
                    group_id=self._group_id,
                    # The caller commits, after it has handled the event.
                    enable_auto_commit=False,
                    # A new group reads what the topic retains, so the events of earlier runs are not missed.
                    auto_offset_reset="earliest",
                    request_timeout_ms=self._timeout_ms,
                )
                try:
                    async with asyncio.timeout(self._timeout):
                        await consumer.start()
                except _UNAVAILABLE as error:
                    await self._stop(consumer)
                    raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
                except KafkaError as error:
                    await self._stop(consumer)
                    raise _rejected(error) from error
                except BaseException:
                    # A consumer that did not start still holds its client; a later call starts a new one.
                    await self._stop(consumer)
                    raise
                self._consumer = consumer
            return self._consumer

    async def poll(self, wait_seconds: float) -> ConsumedEvent | None:
        consumer = await self._get_consumer()
        try:
            # `wait_seconds` is how long to wait for a record; the broker gets its own bound on top of it.
            async with asyncio.timeout(wait_seconds + self._timeout):
                batches = await consumer.getmany(
                    timeout_ms=int(wait_seconds * 1000), max_records=1
                )
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise _rejected(error) from error
        for records in batches.values():
            for record in records:
                self._idle_since = None
                return ConsumedEvent(
                    record.topic,
                    record.partition,
                    record.offset,
                    record.key,
                    record.value,
                )
        await self._check_broker_if_idle(consumer)
        return None

    async def _check_broker_if_idle(self, consumer: AIOKafkaConsumer) -> None:
        now = self._clock()
        if self._idle_since is None:
            self._idle_since = now
            return
        if now - self._idle_since < self._idle_check_after:
            return
        try:
            async with asyncio.timeout(self._timeout):
                await consumer.topics()
        except (KafkaError, OSError) as error:
            # With every broker gone aiokafka raises the base `KafkaError`, so here any of them means "not there".
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        self._idle_since = now

    async def commit(self, event: ConsumedEvent) -> None:
        consumer = await self._get_consumer()
        # Kafka wants the offset of the next record to read.
        offsets = {TopicPartition(event.topic, event.partition): event.offset + 1}
        try:
            async with asyncio.timeout(self._timeout):
                await consumer.commit(offsets)
        except _UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise _rejected(error) from error

    async def close(self) -> None:
        async with self._lock:
            consumer, self._consumer = self._consumer, None
        if consumer is not None:
            await self._stop(consumer)

    async def _stop(self, consumer: AIOKafkaConsumer) -> None:
        """Stop `consumer` without letting a dead broker keep the command from ending.

        Leaving the group asks the broker something; with the broker gone aiokafka retries until its own timeout, so the
        wait is bounded and an abandoned consumer is said so in the log. The error that made the caller stop is the one it
        reports, not this one.
        """
        try:
            async with asyncio.timeout(self._timeout):
                await consumer.stop()
        except TimeoutError:
            logger.warning("the Kafka consumer did not stop in time and was abandoned")
        except KafkaError as error:
            logger.warning("the Kafka consumer stopped with %s", type(error).__name__)
        except asyncio.CancelledError:
            # aiokafka cancels its own fetch task while stopping and can hand that cancellation to the caller. It is only
            # ours to pass on when the task running this was itself cancelled.
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise
            logger.warning("the Kafka consumer was cancelled while stopping")
