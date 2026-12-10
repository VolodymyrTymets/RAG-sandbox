"""`KafkaEventConsumer`, the Kafka side of `EventConsumer` (RAG-3.3, ADR-118)."""

import asyncio
import logging
import time
from collections.abc import Callable

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.errors import KafkaError

from app.config import Settings
from app.core.events.protocols import (
    KAFKA_TIMEOUT_SECONDS,
    KAFKA_UNAVAILABLE,
    UNAVAILABLE_MESSAGE,
    ConsumedEvent,
    EventBusUnavailableError,
    rejected,
)

logger = logging.getLogger(__name__)


# How long a consumer may read nothing before it asks the broker whether it is still there. aiokafka's fetcher retries
# a lost broker forever and logs each failure, so `getmany` just keeps returning nothing (measured in RAG-3.3): without
# this check an idle consumer of a dead broker would never end.
IDLE_CHECK_AFTER_SECONDS = 10.0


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
                except KAFKA_UNAVAILABLE as error:
                    await self._stop(consumer)
                    raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
                except KafkaError as error:
                    await self._stop(consumer)
                    raise rejected(error) from error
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
        except KAFKA_UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise rejected(error) from error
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
        except KAFKA_UNAVAILABLE as error:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE) from error
        except KafkaError as error:
            raise rejected(error) from error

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
