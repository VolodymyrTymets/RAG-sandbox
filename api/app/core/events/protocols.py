"""What the publisher and the consumer share: the two protocols, the record read from a topic, the errors of the bus
and how a Kafka error maps to them."""

from dataclasses import dataclass
from typing import Protocol

from aiokafka.errors import KafkaConnectionError, KafkaError, KafkaTimeoutError
from pydantic import BaseModel

# How long one Kafka call has to answer. A dead broker fails the command in about this time instead of hanging.
KAFKA_TIMEOUT_SECONDS = 5.0

UNAVAILABLE_MESSAGE = "cannot reach Kafka: check that the broker is running and that KAFKA_BOOTSTRAP_SERVERS points at it"

# What "Kafka is down" looks like. A refused connection and asyncio's timeout are OSError. Every other Kafka error is
# an answer: the broker was reached and refused (`EventBusRejectedError`). Anything that is not a Kafka error is a bug and
# reaches the caller as itself (rule D5).
KAFKA_UNAVAILABLE = (KafkaConnectionError, KafkaTimeoutError, OSError)


class EventBusError(RuntimeError):
    """Base of the errors of the event bus. The original error, when there is one, is the `__cause__`.

    No text of it names a setting's value or carries any of the event.
    """


class EventBusUnavailableError(EventBusError):
    """Kafka could not be reached or did not acknowledge in time."""


class EventBusRejectedError(EventBusError):
    """Kafka answered and refused: a bad topic name, a missing permission, a message that is too large."""


def rejected(error: KafkaError) -> EventBusRejectedError:
    # The class name is what tells a reader why: it is the library's name for the broker's error code.
    return EventBusRejectedError(f"Kafka refused the request: {type(error).__name__}")


class EventPublisher(Protocol):
    """What a caller needs from the event bus: make sure a topic exists, send keyed events to it, and let go."""

    async def ensure_topic(self, topic: str) -> None: ...

    async def publish(self, topic: str, key: str, event: BaseModel) -> None: ...

    async def close(self) -> None: ...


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
