"""The event seam: `EventPublisher` and `EventConsumer` protocols and their Kafka implementations.

Tasks: RAG-3.2 (the publisher, ADR-115) and RAG-3.3 (the consumer, ADR-118).

It follows `app/core/queue.py`: callers take the protocol, tests inject `FakeEventPublisher` and `FakeEventConsumer`
(tests/utils/events.py), and production uses `KafkaEventPublisher` and `KafkaEventConsumer`, which connect on first use,
so nothing opens a connection at import or at boot.
"""

from app.core.events.consumer import IDLE_CHECK_AFTER_SECONDS, KafkaEventConsumer
from app.core.events.protocols import (
    KAFKA_TIMEOUT_SECONDS,
    UNAVAILABLE_MESSAGE,
    ConsumedEvent,
    EventBusError,
    EventBusRejectedError,
    EventBusUnavailableError,
    EventConsumer,
    EventPublisher,
)
from app.core.events.publisher import KafkaEventPublisher

__all__ = [
    "IDLE_CHECK_AFTER_SECONDS",
    "KAFKA_TIMEOUT_SECONDS",
    "UNAVAILABLE_MESSAGE",
    "ConsumedEvent",
    "EventBusError",
    "EventBusRejectedError",
    "EventBusUnavailableError",
    "EventConsumer",
    "EventPublisher",
    "KafkaEventConsumer",
    "KafkaEventPublisher",
]
