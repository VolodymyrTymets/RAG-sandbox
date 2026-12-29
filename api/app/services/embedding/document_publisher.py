"""Sends the `document.added` event of an admin upload. Task: RAG-7.1 (ADR-152).

App-scoped like `TurnPublisher`, because it remembers that the topic exists. Unlike it, a bus that is down is an error:
the upload answers 503, and sending the same file again repeats the event (the consumer skips an unchanged one, ADR-121).
"""

import logging

from app.core.errors import ServiceUnavailableError
from app.core.events import EventBusError, EventPublisher
from app.schemas.embedding.document_events import DocumentAdded

logger = logging.getLogger(__name__)


class DocumentPublisher:
    def __init__(self, event_publisher: EventPublisher, topic: str) -> None:
        self._event_publisher = event_publisher
        self._topic = topic
        self._topic_ready = False

    async def announce(self, event: DocumentAdded) -> None:
        """Make the topic once, then send `event` keyed by its path, as `CorpusPublisherService` does."""
        try:
            if not self._topic_ready:
                await self._event_publisher.ensure_topic(self._topic)
                self._topic_ready = True
            await self._event_publisher.publish(self._topic, event.source_path, event)
        except EventBusError as error:
            # Only the class is kept: the bus' own text names no event, but the log needs no more (D8).
            logger.warning("the document event was not sent: %s", type(error).__name__)
            raise ServiceUnavailableError(
                "The file is stored but could not be queued for ingestion; upload it again"
            ) from error

    async def close(self) -> None:
        await self._event_publisher.close()
