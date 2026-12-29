"""`DocumentPublisher`: the event of an admin upload (RAG-7.1, ADR-152). The bus is a fake."""

import pytest
from utils.events import FakeEventPublisher

from app.core.errors import ServiceUnavailableError
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.document_publisher import DocumentPublisher

TOPIC = "document.added"
FILE_ID = "0b5f3a52-6a62-4a3e-9d3c-5c1a0a9a4f10"


def event(name: str = "notes.md") -> DocumentAdded:
    return DocumentAdded(
        source_path=f"uploads/{name}", content_hash="a" * 64, file_id=FILE_ID
    )


async def test_the_event_is_sent_to_the_topic_keyed_by_its_path() -> None:
    # Arrange
    bus = FakeEventPublisher()

    # Act
    await DocumentPublisher(bus, TOPIC).announce(event())

    # Assert
    (sent,) = bus.events
    assert (sent.topic, sent.key, sent.event) == (TOPIC, "uploads/notes.md", event())
    assert bus.topics == [TOPIC]


async def test_the_topic_is_made_once_for_two_events() -> None:
    # Arrange
    bus = FakeEventPublisher()
    publisher = DocumentPublisher(bus, TOPIC)

    # Act
    await publisher.announce(event("a.md"))
    await publisher.announce(event("b.md"))

    # Assert
    assert bus.topics == [TOPIC]
    assert len(bus.events) == 2


async def test_a_bus_that_is_down_is_a_503_and_a_retry_sends_the_event() -> None:
    # Arrange
    bus = FakeEventPublisher(unreachable=True)
    publisher = DocumentPublisher(bus, TOPIC)

    # Act
    with pytest.raises(ServiceUnavailableError):
        await publisher.announce(event())
    bus.recover()
    await publisher.announce(event())

    # Assert
    assert len(bus.events) == 1


async def test_a_bus_that_refuses_is_a_503_too() -> None:
    bus = FakeEventPublisher(fail_after=0, rejection="MessageSizeTooLargeError")

    with pytest.raises(ServiceUnavailableError):
        await DocumentPublisher(bus, TOPIC).announce(event())
