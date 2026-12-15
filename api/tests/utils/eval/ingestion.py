"""Ingests a corpus folder into a database the way the `ingest` service does, without Kafka. Task: RAG-5.3 (ADR-129).

It runs the real `DocumentConsumerService` and `SqlDocumentStore`; only the event source is a fake (`FakeEventConsumer`), so the
index the eval test scores is built by the code the app runs.
"""

import hashlib
from collections.abc import Callable

from langchain_core.embeddings import Embeddings

from app.config import Settings
from app.core.db import create_engine
from app.core.events import ConsumedEvent
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.embedding.document_consumer import (
    ConsumeSummary,
    DocumentConsumerService,
)
from app.services.embedding.document_store import SqlDocumentStore
from utils.events import FakeEventConsumer


class _CountingConsumer(FakeEventConsumer):
    """A `FakeEventConsumer` that says how many events are committed, so a long ingestion can show its progress."""

    def __init__(
        self, events: list[ConsumedEvent], on_committed: Callable[[int, int], None]
    ) -> None:
        super().__init__(events)
        self._total = len(events)
        self._count = 0
        self._on_committed = on_committed

    async def commit(self, event: ConsumedEvent) -> None:
        await super().commit(event)
        self._count += 1
        self._on_committed(self._count, self._total)


async def ingest_corpus(
    settings: Settings,
    embeddings: Embeddings,
    on_file: Callable[[int, int], None] | None = None,
) -> ConsumeSummary:
    """Stores every Markdown file of `settings.corpus_dir` in the database of `settings.database_url`.

    `on_file(done, total)` is called after each file is stored and committed.
    """
    events = [
        ConsumedEvent(
            "document.added",
            0,
            offset,
            file.source_path.encode(),
            DocumentAdded(
                source_path=file.source_path,
                content_hash=hashlib.sha256(file.path.read_bytes()).hexdigest(),
            )
            .model_dump_json()
            .encode(),
        )
        for offset, file in enumerate(
            CorpusPublisherService.list_corpus(settings.corpus_dir)
        )
    ]
    consumer = _CountingConsumer(events, on_file or (lambda done, total: None))
    engine = create_engine(settings)
    assert engine is not None, "ingest_corpus needs a DATABASE_URL"
    store = SqlDocumentStore(engine)
    try:
        service = DocumentConsumerService(
            consumer,
            MarkdownChunker(size=settings.chunk_size, overlap=settings.chunk_overlap),
            settings.corpus_dir,
            store,
            embeddings,
            dimension=settings.vector_dimension,
            batch_size=settings.embedding_batch_size,
            poll_seconds=settings.kafka_poll_seconds,
        )
        return await service.run(consumer.stop)
    finally:
        await store.close()
