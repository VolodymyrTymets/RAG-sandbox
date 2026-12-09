"""A publisher that records the events a service sends instead of sending them to Kafka.

It satisfies the `EventPublisher` protocol of `app.core.events` (RAG-3.2), whose real implementation is
`KafkaEventPublisher`. Nothing here opens a connection.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from app.core.events import (
    UNAVAILABLE_MESSAGE,
    EventBusRejectedError,
    EventBusUnavailableError,
)


@dataclass(frozen=True)
class PublishedEvent:
    topic: str
    key: str
    event: BaseModel


class FakeEventPublisher:
    def __init__(
        self,
        *,
        fail_after: int | None = None,
        unreachable: bool = False,
        rejection: str | None = None,
    ) -> None:
        # With `rejection`, a failing send is the broker refusing (that text) and not the broker being down.
        self._rejection = rejection
        self._events: list[PublishedEvent] = []
        self._topics: list[str] = []
        self._closed = False
        # After this many events the next send fails as a dead broker does; None means never.
        self._fail_after = fail_after
        # The broker is down from the start: `ensure_topic` fails first, as it does in the command.
        self._unreachable = unreachable

    async def ensure_topic(self, topic: str) -> None:
        if self._unreachable:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE)
        self._topics.append(topic)

    async def publish(self, topic: str, key: str, event: BaseModel) -> None:
        if self._unreachable or (
            self._fail_after is not None and len(self._events) >= self._fail_after
        ):
            if self._rejection is not None:
                raise EventBusRejectedError(self._rejection)
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE)
        self._events.append(PublishedEvent(topic, key, event))

    async def close(self) -> None:
        self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def events(self) -> list[PublishedEvent]:
        """Every event so far, in the order it was sent (a copy)."""
        return list(self._events)

    @property
    def topics(self) -> list[str]:
        """Every topic `ensure_topic` was called for (a copy)."""
        return list(self._topics)
