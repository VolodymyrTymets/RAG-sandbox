"""Sends the event of a finished turn to Kafka, in the background. Task: RAG-6.13 (ADR-151).

The turn is already answered and stored when this runs, so a bus that is down loses a memory and nothing else: the failure is logged by class and the
turn goes on. The topic is made on the first send and not at boot, so the app starts with Kafka down.
"""

import logging

from app.core.events import EventBusError, EventPublisher
from app.schemas.chat.turn_events import ChatTurnCompleted

logger = logging.getLogger(__name__)


class TurnPublisher:
    def __init__(self, event_publisher: EventPublisher, topic: str) -> None:
        self._event_publisher = event_publisher
        self._topic = topic
        self._topic_ready = False

    async def publish(self, event: ChatTurnCompleted) -> None:
        """Send `event`, keyed by chat so one chat's turns stay in order on a partition. Never raises for a bus that is down or refuses."""
        try:
            if not self._topic_ready:
                await self._event_publisher.ensure_topic(self._topic)
                self._topic_ready = True
            await self._event_publisher.publish(self._topic, event.session_id, event)
        except EventBusError as error:
            # The bus' own messages name no event and no setting's value, but only the class is kept (D8).
            logger.warning("the turn event was not sent: %s", type(error).__name__)

    async def close(self) -> None:
        await self._event_publisher.close()
