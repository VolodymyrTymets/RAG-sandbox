"""Fakes of the event bus: a publisher that records what a service sends, and a consumer that hands out what a test gave it.

They satisfy the `EventPublisher` (RAG-3.2) and `EventConsumer` (RAG-3.3) protocols of `app.core.events`, whose real
implementations are `KafkaEventPublisher` and `KafkaEventConsumer`. Nothing here opens a connection.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from app.core.events import (
    UNAVAILABLE_MESSAGE,
    ConsumedEvent,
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

    def recover(self) -> None:
        """The broker is back: sends work again."""
        self._unreachable = False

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


class FakeEventConsumer:
    def __init__(
        self,
        events: Sequence[ConsumedEvent] = (),
        *,
        fail_after: int | None = None,
    ) -> None:
        self._pending = list(events)
        self._commits: list[ConsumedEvent] = []
        self._closed = False
        self._delivered = 0
        # Set once every event given here is committed, as a SIGTERM would be after the last one: a test passes it to the
        # code under test as its stop flag and the run ends by itself.
        self.stop = asyncio.Event()
        self._expected = len(events)
        # After this many events the next poll fails as a dead broker does; None means never.
        self._fail_after = fail_after

    async def poll(self, wait_seconds: float) -> ConsumedEvent | None:
        if self._fail_after is not None and self._delivered >= self._fail_after:
            raise EventBusUnavailableError(UNAVAILABLE_MESSAGE)
        if self._pending:
            self._delivered += 1
            return self._pending.pop(0)
        # An idle consumer still gives the event loop back, as the real one does while it waits: a task that sets the
        # stop flag must be able to run.
        await asyncio.sleep(0)
        return None

    async def commit(self, event: ConsumedEvent) -> None:
        self._commits.append(event)
        if len(self._commits) >= self._expected:
            self.stop.set()

    async def close(self) -> None:
        self._closed = True

    @property
    def commits(self) -> list[ConsumedEvent]:
        """Every event committed so far, in order (a copy)."""
        return list(self._commits)

    @property
    def closed(self) -> bool:
        return self._closed
