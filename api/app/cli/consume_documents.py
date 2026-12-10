"""`python -m app.cli --consume-documents` (RAG-3.3, ADR-118)."""

import asyncio
import logging
import signal
import sys
from collections.abc import Callable
from pathlib import Path

from app.config import Settings
from app.core.events import EventBusError, EventConsumer, KafkaEventConsumer
from app.core.logging import configure_logging
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import FETCH_HINT, CorpusMissingError
from app.services.embedding.document_consumer import DocumentConsumerService


def kafka_consumer(settings: Settings) -> EventConsumer:
    return KafkaEventConsumer(
        settings,
        topic=settings.kafka_document_added_topic,
        group_id=settings.kafka_ingest_group_id,
    )


def has_markdown(folder: Path) -> bool:
    return folder.is_dir() and any(folder.rglob("*.md"))


async def run_document_consumer(
    settings: Settings, events: EventConsumer, stop: asyncio.Event
) -> int:
    """Chunk the file of each `document.added` event until `stop` is set. Returns the exit status; an error is one line."""
    try:
        # Checked before the first event: a bind mount of a folder that is missing on the host is an empty folder here, and
        # every event would then be skipped as an unreadable file.
        if not await asyncio.to_thread(has_markdown, settings.corpus_dir):
            raise CorpusMissingError(
                f"no Markdown file in {settings.corpus_dir}: {FETCH_HINT}"
            )
        service = DocumentConsumerService(
            events,
            MarkdownChunker(size=settings.chunk_size, overlap=settings.chunk_overlap),
            settings.corpus_dir,
            poll_seconds=settings.kafka_poll_seconds,
        )
        summary = await service.run(stop)
    except (CorpusMissingError, EventBusError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    finally:
        await events.close()
    sys.stdout.write(
        f"consumed {summary.events} events, {summary.chunks} chunks, {summary.skipped} skipped\n"
    )
    return 0


async def consume_until_stopped(settings: Settings, events: EventConsumer) -> int:
    """`run_document_consumer` until SIGTERM or SIGINT, which is what `docker compose stop` and Ctrl-C send."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    try:
        return await run_document_consumer(settings, events, stop)
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)


def consume_documents(
    settings: Settings,
    consumer_factory: Callable[[Settings], EventConsumer] = kafka_consumer,
) -> int:
    # Until 3.4 stores the chunks, the log is the output of this command (one line per file), so it needs the same JSON,
    # redacted format the API and the worker use.
    configure_logging(settings.log_level)
    # Same reason as in `publish_corpus`: aiokafka logs every failed fetch with a traceback of its own, which would bury
    # the one line this command prints.
    logging.getLogger("aiokafka").setLevel(logging.CRITICAL)
    return asyncio.run(consume_until_stopped(settings, consumer_factory(settings)))
