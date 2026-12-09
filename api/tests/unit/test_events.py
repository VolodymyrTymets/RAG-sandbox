"""The Kafka event publisher (RAG-3.2). The one mocked boundary is aiokafka's client; nothing connects."""

import asyncio
from dataclasses import dataclass
from typing import Any
from unittest.mock import create_autospec

import pytest
from aiokafka import AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient
from aiokafka.errors import (
    KafkaConnectionError,
    KafkaError,
    TopicAlreadyExistsError,
)
from pydantic import BaseModel
from utils.events import FakeEventPublisher

from app.config import Settings
from app.core.events import (
    EventBusRejectedError,
    EventBusUnavailableError,
    EventPublisher,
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


def settings() -> Settings:
    return Settings(kafka_bootstrap_servers=SERVERS)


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
        settings(),
        timeout=timeout,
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
