"""`python -m app.cli --publish-corpus` (RAG-3.2, ADR-115)."""

import asyncio
import logging
import sys
from collections.abc import Callable

from app.config import Settings
from app.core.events import EventBusError, EventPublisher, KafkaEventPublisher
from app.services.embedding.corpus_publisher import (
    CorpusMissingError,
    CorpusPublishError,
    CorpusPublisherService,
)


async def run_corpus_events(settings: Settings, bus: EventPublisher) -> int:
    """Send one `document.added` event per corpus file. Returns the exit status; an error is one line on stderr."""
    service = CorpusPublisherService(bus, settings.kafka_document_added_topic)
    try:
        sent = await service.publish(settings.corpus_dir)
    except (CorpusMissingError, CorpusPublishError, EventBusError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    finally:
        await bus.close()
    sys.stdout.write(
        f"published {sent} events to {settings.kafka_document_added_topic}\n"
    )
    return 0


def publish_corpus(
    settings: Settings,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
) -> int:
    # aiokafka logs each failed connection with the host and a traceback of its own; the error we print already says what
    # to check, and a broker refusal names the library's error class in its text, so the library's lines would only bury it.
    logging.getLogger("aiokafka").setLevel(logging.CRITICAL)
    return asyncio.run(run_corpus_events(settings, bus_factory(settings)))
