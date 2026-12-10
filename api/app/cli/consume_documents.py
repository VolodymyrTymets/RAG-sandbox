"""`python -m app.cli --consume-documents` (RAG-3.3, ADR-118; storing: RAG-3.4, ADR-120)."""

import asyncio
import logging
import os
import signal
import sys
from collections.abc import Callable
from pathlib import Path

from langchain_core.embeddings import Embeddings

from app.config import Settings
from app.core.db import create_engine
from app.core.events import EventBusError, EventConsumer, KafkaEventConsumer
from app.core.llm import CloudTracingError, create_embeddings, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import FETCH_HINT, CorpusMissingError
from app.services.embedding.document_consumer import (
    DocumentConsumerService,
    EmbeddingUnavailableError,
)
from app.services.embedding.document_store import (
    DocumentStore,
    SqlDocumentStore,
    StoreUnavailableError,
)


class MissingDatabaseError(Exception):
    """The command stores what it reads, so it cannot run without a database."""


def kafka_consumer(settings: Settings) -> EventConsumer:
    return KafkaEventConsumer(
        settings,
        topic=settings.kafka_document_added_topic,
        group_id=settings.kafka_ingest_group_id,
    )


def sql_store(settings: Settings) -> DocumentStore:
    engine = create_engine(settings)
    if engine is None:
        raise MissingDatabaseError("DATABASE_URL is not set")
    return SqlDocumentStore(engine)


def has_markdown(folder: Path) -> bool:
    return folder.is_dir() and any(folder.rglob("*.md"))


async def run_document_consumer(
    settings: Settings,
    events: EventConsumer,
    store: DocumentStore,
    embeddings: Embeddings,
    stop: asyncio.Event,
) -> int:
    """Store the file of each `document.added` event until `stop` is set. Returns the exit status; an error is one line."""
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
            store,
            embeddings,
            dimension=settings.vector_dimension,
            batch_size=settings.embedding_batch_size,
            poll_seconds=settings.kafka_poll_seconds,
        )
        summary = await service.run(stop)
    except (
        CorpusMissingError,
        EventBusError,
        EmbeddingUnavailableError,
        StoreUnavailableError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    finally:
        try:
            await events.close()
        finally:
            await store.close()
    sys.stdout.write(
        f"consumed {summary.events} events, {summary.chunks} chunks, "
        f"{summary.already_stored} already stored, {summary.skipped} skipped\n"
    )
    return 0


async def consume_until_stopped(
    settings: Settings,
    events: EventConsumer,
    store: DocumentStore,
    embeddings: Embeddings,
) -> int:
    """`run_document_consumer` until SIGTERM or SIGINT, which is what `docker compose stop` and Ctrl-C send."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    try:
        return await run_document_consumer(settings, events, store, embeddings, stop)
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)


def consume_documents(
    settings: Settings,
    consumer_factory: Callable[[Settings], EventConsumer] = kafka_consumer,
    store_factory: Callable[[Settings], DocumentStore] = sql_store,
    embeddings_factory: Callable[[Settings], Embeddings] = create_embeddings,
) -> int:
    # The log is the running output of this command (one line per file), so it needs the same JSON, redacted format the
    # API and the worker use.
    configure_logging(settings.log_level)
    # Same reason as in `publish_corpus`: aiokafka logs every failed fetch with a traceback of its own, which would bury
    # the one line this command prints.
    logging.getLogger("aiokafka").setLevel(logging.CRITICAL)
    try:
        # Before any LangChain client exists: this command hands it the text of every document (rule P1).
        forbid_cloud_tracing(os.environ)
        store = store_factory(settings)
    except (CloudTracingError, MissingDatabaseError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return asyncio.run(
        consume_until_stopped(
            settings,
            consumer_factory(settings),
            store,
            embeddings_factory(settings),
        )
    )
