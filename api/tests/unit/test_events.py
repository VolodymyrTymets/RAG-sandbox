"""The Kafka event publisher (RAG-3.2) and consumer (RAG-3.3). The one mocked boundary is aiokafka's client; nothing connects."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from unittest.mock import create_autospec

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient
from aiokafka.errors import (
    KafkaConnectionError,
    KafkaError,
    TopicAlreadyExistsError,
)
from pydantic import BaseModel
from utils.events import FakeEventConsumer, FakeEventPublisher

from app.config import Settings
from app.core.events import (
    ConsumedEvent,
    EventBusRejectedError,
    EventBusUnavailableError,
    EventConsumer,
    EventPublisher,
    KafkaEventConsumer,
    KafkaEventPublisher,
)

# The codes the broker puts in the answer of a topic creation. They come from the library, not from this file.
CREATED = 0
ALREADY_EXISTS = TopicAlreadyExistsError.errno
INVALID_TOPIC = 17

SERVERS = "secret-host.example:19092"
TOPIC = "document.added"


class Sample(BaseModel):
    name: str


def settings(**values: Any) -> Settings:
    return Settings(kafka_bootstrap_servers=SERVERS, **values)


def new_producer() -> Any:
    """An AIOKafkaProducer with the real method signatures (autospec), typed `Any` to read its calls."""
    return create_autospec(AIOKafkaProducer, instance=True)


@dataclass
class Created:
    """The shape of aiokafka's answer to `create_topics`: it does not raise for a refused topic, it reports a code."""

    topic_errors: list[tuple[str, int]]


def new_admin(error_code: int = CREATED) -> Any:
    admin = create_autospec(AIOKafkaAdminClient, instance=True)
    admin.create_topics.return_value = Created([(TOPIC, error_code)])
    return admin


async def never_answers(*_args: object, **_kwargs: object) -> None:
    await asyncio.sleep(30)


def publisher_with(
    producer: Any = None, admin: Any = None, timeout: float = 5.0
) -> KafkaEventPublisher:
    producer = producer if producer is not None else new_producer()
    admin = admin if admin is not None else new_admin()
    return KafkaEventPublisher(
        settings(kafka_request_timeout_seconds=timeout),
        producer_factory=lambda **_kwargs: producer,
        admin_factory=lambda **_kwargs: admin,
    )


async def test_the_first_send_starts_one_producer_with_acks_all_and_idempotence() -> (
    None
):
    # Arrange
    created: list[dict[str, object]] = []
    producer = new_producer()

    def factory(**kwargs: object) -> Any:
        created.append(kwargs)
        return producer

    publisher = KafkaEventPublisher(settings(), producer_factory=factory)

    # Act
    await publisher.publish(TOPIC, "a.md", Sample(name="a"))
    await publisher.publish(TOPIC, "b.md", Sample(name="b"))

    # Assert
    assert created == [
        {
            "bootstrap_servers": SERVERS,
            "acks": "all",
            "enable_idempotence": True,
            "request_timeout_ms": 5000,
        }
    ]
    producer.start.assert_awaited_once()
    assert producer.send_and_wait.await_count == 2


async def test_an_event_goes_out_as_json_bytes_under_its_key() -> None:
    # Arrange
    producer = new_producer()
    publisher = publisher_with(producer)

    # Act
    await publisher.publish(TOPIC, "dir/é a.md", Sample(name="x"))

    # Assert
    producer.send_and_wait.assert_awaited_once_with(
        TOPIC, value=b'{"name":"x"}', key="dir/é a.md".encode()
    )


@pytest.mark.parametrize(
    "failure", [KafkaConnectionError("down"), ConnectionRefusedError("refused")]
)
async def test_an_unreachable_broker_is_an_unavailable_error_naming_the_setting(
    failure: Exception,
) -> None:
    # Arrange
    producer = new_producer()
    producer.send_and_wait.side_effect = failure
    publisher = publisher_with(producer)

    # Act
    with pytest.raises(EventBusUnavailableError) as raised:
        await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Assert
    assert raised.value.__cause__ is failure
    assert "KAFKA_BOOTSTRAP_SERVERS" in str(raised.value)
    assert SERVERS not in str(raised.value)


async def test_a_producer_that_cannot_start_is_stopped_and_a_later_call_starts_again() -> (
    None
):
    # Arrange
    producer = new_producer()
    producer.start.side_effect = [KafkaConnectionError("down"), None]
    publisher = publisher_with(producer)

    # Act
    with pytest.raises(EventBusUnavailableError):
        await publisher.publish(TOPIC, "a.md", Sample(name="a"))
    await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Assert
    producer.stop.assert_awaited_once()
    assert producer.start.await_count == 2
    producer.send_and_wait.assert_awaited_once()


async def test_an_error_that_is_not_about_the_broker_is_not_swallowed() -> None:
    # Arrange
    producer = new_producer()
    producer.send_and_wait.side_effect = ValueError("a bug")
    publisher = publisher_with(producer)

    # Act / Assert
    with pytest.raises(ValueError, match="a bug"):
        await publisher.publish(TOPIC, "a.md", Sample(name="a"))


async def test_a_broker_that_never_answers_fails_within_the_timeout() -> None:
    # Arrange
    producer = new_producer()
    producer.send_and_wait.side_effect = never_answers
    publisher = publisher_with(producer, timeout=0.05)

    # Act
    with pytest.raises(EventBusUnavailableError) as raised:
        async with asyncio.timeout(2):
            await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Assert
    assert isinstance(raised.value.__cause__, TimeoutError)


async def test_close_stops_the_producer_once_and_does_nothing_without_one() -> None:
    # Arrange
    producer = new_producer()
    publisher = publisher_with(producer)
    await publisher.close()
    producer.stop.assert_not_awaited()
    await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Act
    await publisher.close()
    await publisher.close()

    # Assert
    producer.stop.assert_awaited_once()


async def test_ensure_topic_creates_one_partition_with_one_replica_and_closes_the_client() -> (
    None
):
    # Arrange
    admin = new_admin()
    publisher = publisher_with(admin=admin)

    # Act
    await publisher.ensure_topic(TOPIC)

    # Assert
    (topics,) = admin.create_topics.await_args.args
    (topic,) = topics
    assert (topic.name, topic.num_partitions, topic.replication_factor) == (
        TOPIC,
        1,
        1,
    )
    admin.start.assert_awaited_once()
    admin.close.assert_awaited_once()


async def test_an_existing_topic_is_not_an_error() -> None:
    # Arrange: the broker answers with the code for "already exists"; nothing is raised by the library.
    admin = new_admin(ALREADY_EXISTS)
    publisher = publisher_with(admin=admin)

    # Act
    await publisher.ensure_topic(TOPIC)

    # Assert
    admin.create_topics.assert_awaited_once()
    admin.close.assert_awaited_once()


async def test_a_topic_the_broker_refuses_is_a_rejection_naming_the_topic_and_the_reason() -> (
    None
):
    # Arrange
    admin = new_admin(INVALID_TOPIC)
    publisher = publisher_with(admin=admin)

    # Act
    with pytest.raises(EventBusRejectedError) as raised:
        await publisher.ensure_topic(TOPIC)

    # Assert
    assert str(raised.value) == (
        "Kafka could not create topic document.added: InvalidTopicError"
    )
    admin.close.assert_awaited_once()


async def test_a_connection_error_while_creating_the_topic_is_unavailable() -> None:
    # Arrange
    admin = new_admin()
    admin.create_topics.side_effect = KafkaConnectionError("down")
    publisher = publisher_with(admin=admin)

    # Act
    with pytest.raises(EventBusUnavailableError) as raised:
        await publisher.ensure_topic(TOPIC)

    # Assert
    assert "KAFKA_BOOTSTRAP_SERVERS" in str(raised.value)
    assert SERVERS not in str(raised.value)
    admin.close.assert_awaited_once()


async def test_a_kafka_error_that_is_not_about_the_connection_is_a_rejection_not_an_outage() -> (
    None
):
    # Arrange
    admin = new_admin()
    admin.create_topics.side_effect = KafkaError("not authorized")
    publisher = publisher_with(admin=admin)

    # Act
    with pytest.raises(EventBusRejectedError) as raised:
        await publisher.ensure_topic(TOPIC)

    # Assert
    assert str(raised.value) == "Kafka refused the request: KafkaError"
    assert "check that the broker is running" not in str(raised.value)
    admin.close.assert_awaited_once()


async def test_ensure_topic_does_not_swallow_an_error_that_is_not_about_the_broker() -> (
    None
):
    # Arrange
    admin = new_admin()
    admin.create_topics.side_effect = ValueError("a bug")
    publisher = publisher_with(admin=admin)

    # Act / Assert
    with pytest.raises(ValueError, match="a bug"):
        await publisher.ensure_topic(TOPIC)
    admin.close.assert_awaited_once()


async def test_ensure_topic_on_a_dead_broker_fails_within_the_timeout() -> None:
    # Arrange
    admin = new_admin()
    admin.start.side_effect = never_answers
    publisher = publisher_with(admin=admin, timeout=0.05)

    # Act
    with pytest.raises(EventBusUnavailableError) as raised:
        async with asyncio.timeout(2):
            await publisher.ensure_topic(TOPIC)

    # Assert
    assert isinstance(raised.value.__cause__, TimeoutError)
    admin.close.assert_awaited_once()


async def test_a_broker_that_refuses_an_event_is_a_rejection_that_names_the_reason() -> (
    None
):
    # Arrange
    producer = new_producer()
    producer.send_and_wait.side_effect = KafkaError("too large")
    publisher = publisher_with(producer)

    # Act
    with pytest.raises(EventBusRejectedError) as raised:
        await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Assert
    assert str(raised.value) == "Kafka refused the request: KafkaError"
    assert isinstance(raised.value.__cause__, KafkaError)


async def test_the_kafka_publisher_can_stand_where_the_protocol_is_expected() -> None:
    # The assignment is the check: mypy compares the class with `EventPublisher`. The run shows it is still usable.
    bus: EventPublisher = publisher_with()

    await bus.ensure_topic(TOPIC)

    await bus.close()


async def test_the_fake_records_events_in_order_and_fails_after_k() -> None:
    # Arrange
    fake = FakeEventPublisher(fail_after=1)

    # Act
    await fake.ensure_topic(TOPIC)
    await fake.publish(TOPIC, "a.md", Sample(name="a"))
    with pytest.raises(EventBusUnavailableError):
        await fake.publish(TOPIC, "b.md", Sample(name="b"))

    # Assert
    assert fake.topics == [TOPIC]
    assert [(e.topic, e.key) for e in fake.events] == [(TOPIC, "a.md")]


# --- the consumer (RAG-3.3) -------------------------------------------------------------------------------------------

GROUP = "document-ingestion"


@dataclass
class Record:
    """The fields of aiokafka's ConsumerRecord that the consumer reads."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None


def new_consumer(*records: Record) -> Any:
    """An AIOKafkaConsumer with the real method signatures; each `getmany` hands out the next record, then nothing."""
    consumer = create_autospec(AIOKafkaConsumer, instance=True)
    pending = list(records)

    async def getmany(*_partitions: object, **_kwargs: object) -> dict[Any, list[Any]]:
        if not pending:
            return {}
        record = pending.pop(0)
        return {TopicPartition(record.topic, record.partition): [record]}

    consumer.getmany.side_effect = getmany
    consumer.topics.return_value = {TOPIC}
    return consumer


class Clock:
    """A clock the test moves by hand, so idle time needs no sleep."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def consumer_with(
    consumer: Any = None,
    *,
    timeout: float = 5.0,
    clock: Clock | None = None,
) -> KafkaEventConsumer:
    consumer = consumer if consumer is not None else new_consumer()
    return KafkaEventConsumer(
        settings(kafka_request_timeout_seconds=timeout),
        topic=TOPIC,
        group_id=GROUP,
        clock=clock or Clock(),
        consumer_factory=lambda *_topics, **_kwargs: consumer,
    )


async def test_the_first_poll_starts_one_consumer_in_its_group_without_auto_commit() -> (
    None
):
    # Arrange
    created: list[tuple[tuple[object, ...], dict[str, object]]] = []
    consumer = new_consumer()

    def factory(*topics: object, **kwargs: object) -> Any:
        created.append((topics, kwargs))
        return consumer

    events = KafkaEventConsumer(
        settings(),
        topic=TOPIC,
        group_id=GROUP,
        clock=Clock(),
        consumer_factory=factory,
    )

    # Act
    await events.poll(0.01)
    await events.poll(0.01)

    # Assert
    assert created == [
        (
            (TOPIC,),
            {
                "bootstrap_servers": SERVERS,
                "group_id": GROUP,
                "enable_auto_commit": False,
                "auto_offset_reset": "earliest",
                "request_timeout_ms": 5000,
            },
        )
    ]
    consumer.start.assert_awaited_once()


async def test_a_poll_hands_out_one_event_with_its_place_in_the_topic() -> None:
    # Arrange
    consumer = new_consumer(
        Record(TOPIC, 0, 7, b"a.md", b"{}"), Record(TOPIC, 0, 8, b"b.md", b"{}")
    )
    events = consumer_with(consumer)

    # Act
    first = await events.poll(1.0)
    second = await events.poll(1.0)

    # Assert
    assert [first, second] == [
        ConsumedEvent(TOPIC, 0, 7, b"a.md", b"{}"),
        ConsumedEvent(TOPIC, 0, 8, b"b.md", b"{}"),
    ]
    consumer.getmany.assert_awaited_with(timeout_ms=1000, max_records=1)


async def test_a_poll_with_nothing_to_read_gives_none() -> None:
    # Arrange
    events = consumer_with()

    # Act
    event = await events.poll(0.01)

    # Assert
    assert event is None


async def test_a_commit_names_the_offset_after_the_event_on_its_partition() -> None:
    # Arrange
    consumer = new_consumer()
    events = consumer_with(consumer)
    event = ConsumedEvent(TOPIC, 2, 41, b"a.md", b"{}")

    # Act
    await events.commit(event)

    # Assert
    consumer.commit.assert_awaited_once_with({TopicPartition(TOPIC, 2): 42})


async def test_an_unreachable_broker_while_polling_is_an_unavailable_error_naming_the_setting() -> (
    None
):
    # Arrange
    consumer = new_consumer()
    consumer.getmany.side_effect = KafkaConnectionError(SERVERS)
    events = consumer_with(consumer)

    # Act
    with pytest.raises(EventBusUnavailableError) as raised:
        await events.poll(0.01)

    # Assert
    assert "KAFKA_BOOTSTRAP_SERVERS" in str(raised.value)
    assert SERVERS not in str(raised.value)
    assert isinstance(raised.value.__cause__, KafkaConnectionError)


async def test_a_kafka_error_of_a_poll_that_is_not_about_the_connection_is_a_rejection() -> (
    None
):
    # Arrange
    consumer = new_consumer()
    consumer.getmany.side_effect = KafkaError()
    events = consumer_with(consumer)

    # Act / Assert
    with pytest.raises(EventBusRejectedError, match="KafkaError"):
        await events.poll(0.01)


async def test_a_commit_to_an_unreachable_broker_is_unavailable() -> None:
    # Arrange
    consumer = new_consumer()
    consumer.commit.side_effect = KafkaConnectionError(SERVERS)
    events = consumer_with(consumer)

    # Act / Assert
    with pytest.raises(EventBusUnavailableError):
        await events.commit(ConsumedEvent(TOPIC, 0, 1, b"a.md", b"{}"))


async def test_an_error_that_is_not_about_the_broker_is_not_swallowed_by_the_consumer() -> (
    None
):
    # Arrange
    consumer = new_consumer()
    consumer.getmany.side_effect = ValueError("a bug")
    events = consumer_with(consumer)

    # Act / Assert
    with pytest.raises(ValueError, match="a bug"):
        await events.poll(0.01)


async def test_a_consumer_that_cannot_start_is_stopped_and_a_later_poll_starts_again() -> (
    None
):
    # Arrange
    broken = new_consumer()
    broken.start.side_effect = KafkaConnectionError(SERVERS)
    healthy = new_consumer()
    made = [broken, healthy]
    events = KafkaEventConsumer(
        settings(),
        topic=TOPIC,
        group_id=GROUP,
        clock=Clock(),
        consumer_factory=lambda *_topics, **_kwargs: made.pop(0),
    )

    # Act
    with pytest.raises(EventBusUnavailableError):
        await events.poll(0.01)
    await events.poll(0.01)

    # Assert
    broken.stop.assert_awaited_once()
    healthy.start.assert_awaited_once()


async def test_a_broker_that_never_answers_a_poll_fails_within_the_timeout() -> None:
    # Arrange
    consumer = new_consumer()
    consumer.getmany.side_effect = never_answers
    events = consumer_with(consumer, timeout=0.05)

    # Act
    async with asyncio.timeout(2):
        with pytest.raises(EventBusUnavailableError):
            await events.poll(0.01)


async def test_a_consumer_that_has_read_nothing_for_a_while_asks_the_broker_whether_it_is_there() -> (
    None
):
    # Arrange
    clock = Clock()
    consumer = new_consumer()
    events = consumer_with(consumer, clock=clock)
    await events.poll(0.01)

    # Act
    clock.now += 9.0
    await events.poll(0.01)
    asked_early = consumer.topics.await_count
    clock.now += 2.0
    await events.poll(0.01)

    # Assert
    assert (asked_early, consumer.topics.await_count) == (0, 1)


async def test_an_idle_consumer_whose_broker_is_gone_raises_instead_of_polling_forever() -> (
    None
):
    # Arrange
    clock = Clock()
    consumer = new_consumer()
    # aiokafka's own answer when no broker is left: the base class, not a connection error.
    consumer.topics.side_effect = KafkaError("Unable to get cluster metadata")
    events = consumer_with(consumer, clock=clock)
    await events.poll(0.01)
    clock.now += 11.0

    # Act / Assert
    with pytest.raises(EventBusUnavailableError, match="KAFKA_BOOTSTRAP_SERVERS"):
        await events.poll(0.01)


async def test_a_broker_that_does_not_answer_the_idle_check_is_unavailable() -> None:
    # Arrange
    clock = Clock()
    consumer = new_consumer()
    consumer.topics.side_effect = never_answers
    events = consumer_with(consumer, clock=clock, timeout=0.05)
    await events.poll(0.01)
    clock.now += 11.0

    # Act
    async with asyncio.timeout(2):
        with pytest.raises(EventBusUnavailableError):
            await events.poll(0.01)


async def test_a_good_idle_check_starts_the_wait_again() -> None:
    # Arrange
    clock = Clock()
    consumer = new_consumer()
    events = consumer_with(consumer, clock=clock)
    await events.poll(0.01)
    clock.now += 11.0
    await events.poll(0.01)

    # Act
    clock.now += 5.0
    await events.poll(0.01)

    # Assert
    assert consumer.topics.await_count == 1


async def test_an_event_starts_the_idle_wait_again() -> None:
    # Arrange
    clock = Clock()
    consumer = new_consumer()
    partition = TopicPartition(TOPIC, 0)
    consumer.getmany.side_effect = [
        {},
        {partition: [Record(TOPIC, 0, 1, b"a.md", b"{}")]},
        {},
    ]
    events = consumer_with(consumer, clock=clock)
    await events.poll(0.01)
    clock.now += 11.0
    await events.poll(0.01)

    # Act
    await events.poll(0.01)

    # Assert
    assert consumer.topics.await_count == 0


async def test_close_stops_the_consumer_once_and_does_nothing_without_one() -> None:
    # Arrange
    consumer = new_consumer()
    events = consumer_with(consumer)
    await events.close()
    await events.poll(0.01)

    # Act
    await events.close()
    await events.close()

    # Assert
    consumer.stop.assert_awaited_once()


async def test_close_with_a_dead_broker_gives_up_within_the_timeout_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Arrange
    consumer = new_consumer()
    consumer.stop.side_effect = never_answers
    events = consumer_with(consumer, timeout=0.05)
    await events.poll(0.01)

    # Act
    with caplog.at_level(logging.WARNING, logger="app.core.events"):
        async with asyncio.timeout(2):
            await events.close()

    # Assert
    assert [record.getMessage() for record in caplog.records] == [
        "the Kafka consumer did not stop in time and was abandoned"
    ]


async def test_close_reports_a_kafka_error_of_the_stop_and_does_not_raise_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Arrange
    consumer = new_consumer()
    consumer.stop.side_effect = KafkaError()
    events = consumer_with(consumer)
    await events.poll(0.01)

    # Act
    with caplog.at_level(logging.WARNING, logger="app.core.events"):
        await events.close()

    # Assert
    assert [record.getMessage() for record in caplog.records] == [
        "the Kafka consumer stopped with KafkaError"
    ]


async def test_the_kafka_consumer_and_the_fake_can_stand_where_the_protocol_is_expected() -> (
    None
):
    # Arrange
    consumers: list[EventConsumer] = [consumer_with(), FakeEventConsumer()]

    # Act / Assert
    assert [await each.poll(0.01) for each in consumers] == [None, None]


async def test_the_producer_and_the_new_topic_take_their_values_from_the_settings() -> (
    None
):
    # Arrange
    created: list[dict[str, object]] = []
    admin = new_admin()

    def factory(**kwargs: object) -> Any:
        created.append(kwargs)
        return new_producer()

    publisher = KafkaEventPublisher(
        settings(
            kafka_acks="1",
            kafka_enable_idempotence=False,
            kafka_request_timeout_seconds=2.0,
            kafka_topic_partitions=3,
            kafka_topic_replication_factor=2,
        ),
        producer_factory=factory,
        admin_factory=lambda **_kwargs: admin,
    )

    # Act
    await publisher.ensure_topic(TOPIC)
    await publisher.publish(TOPIC, "a.md", Sample(name="a"))

    # Assert: aiokafka takes `acks` 0 and 1 as numbers.
    assert (
        created[0]["acks"],
        created[0]["enable_idempotence"],
        created[0]["request_timeout_ms"],
    ) == (1, False, 2000)
    [new_topic] = admin.create_topics.await_args.args[0]
    assert (new_topic.num_partitions, new_topic.replication_factor) == (3, 2)


async def test_the_consumer_takes_its_offset_reset_and_timeout_from_the_settings() -> (
    None
):
    # Arrange
    created: list[dict[str, object]] = []

    def factory(*_topics: object, **kwargs: object) -> Any:
        created.append(kwargs)
        return new_consumer()

    events = KafkaEventConsumer(
        settings(kafka_auto_offset_reset="latest", kafka_request_timeout_seconds=2.0),
        topic=TOPIC,
        group_id=GROUP,
        clock=Clock(),
        consumer_factory=factory,
    )

    # Act
    await events.poll(0.01)

    # Assert
    assert (created[0]["auto_offset_reset"], created[0]["request_timeout_ms"]) == (
        "latest",
        2000,
    )
