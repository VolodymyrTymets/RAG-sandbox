"""The ingestion flow on a real Kafka broker, a real Postgres and the real clients. Task: RAG-7.4.

Only the embeddings are a fake (`WordEmbeddings`): Ollama is the boundary. The broker is one container for the session
(`kafka_target`); each test names its own topic and group, so no test reads another's events. These tests run the app and the
consumer in this process, as `test_worker_arq.py` does.
"""

import asyncio
import hashlib
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from aiokafka import AIOKafkaProducer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.kafka import KafkaTarget
from utils.word_embeddings import WordEmbeddings

from app.cli.consume_documents import run_document_consumer, sql_store
from app.config import Settings
from app.core.events import ConsumedEvent, KafkaEventConsumer, KafkaEventPublisher
from app.models import Chunk, Document
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.corpus_publisher import CorpusPublisherService

WAIT_SECONDS = 30
BODY = b"# Notes\n\nA phrase only this file holds.\n"


@pytest.fixture
def ingest_settings(
    kafka_target: KafkaTarget, module_database_url: str, tmp_path: Path
) -> Iterator[Settings]:
    """Settings for one test: the session's broker, this module's database, its own topic and group and a corpus folder.

    `kafka_target` comes before the database so that, with Docker down, the failure names Kafka. The corpus always holds one
    Markdown file: the consumer refuses to start on a folder with none, whatever events wait for it.
    """
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    suffix = uuid.uuid4().hex[:8]
    # A name of its own: the module's database keeps what an earlier test stored, and a repeat would be "already stored".
    (corpus / f"start-{suffix}.md").write_text(f"{BODY.decode()}\n{suffix}\n")
    yield Settings(
        database_url=module_database_url,
        kafka_bootstrap_servers=kafka_target.bootstrap_servers,
        kafka_document_added_topic=f"document.added.{suffix}",
        kafka_ingest_group_id=f"ingest.{suffix}",
        kafka_poll_seconds=0.5,
        corpus_dir=corpus,
    )


async def read_one(consumer: KafkaEventConsumer) -> ConsumedEvent:
    """The next event, or a failure after `WAIT_SECONDS`; a consumer that has not joined its group yet polls `None` for a while."""
    seen = 0
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            while True:
                event = await consumer.poll(0.5)
                if event is not None:
                    return event
                seen += 1
    except TimeoutError:
        pytest.fail(f"no event from the broker in {WAIT_SECONDS}s ({seen} empty polls)")


async def test_a_document_added_event_makes_the_round_trip_through_a_real_broker(
    ingest_settings: Settings,
) -> None:
    topic = ingest_settings.kafka_document_added_topic
    added = DocumentAdded(
        source_path="start.md", content_hash=hashlib.sha256(BODY).hexdigest()
    )
    publisher = KafkaEventPublisher(ingest_settings)
    consumer = KafkaEventConsumer(
        ingest_settings, topic=topic, group_id=ingest_settings.kafka_ingest_group_id
    )
    try:
        await publisher.ensure_topic(topic)
        await publisher.publish(topic, added.source_path, added)
        event = await read_one(consumer)
        await consumer.commit(event)
    finally:
        await publisher.close()
        await consumer.close()

    assert (event.topic, event.key, event.value) == (
        topic,
        b"start.md",
        added.model_dump_json().encode(),
    )


class CommitCounter(KafkaEventConsumer):
    """The real consumer that sets `stop` once `expected` events are committed, as a SIGTERM would after the last one."""

    def __init__(
        self, settings: Settings, *, group_id: str, expected: int, stop: asyncio.Event
    ) -> None:
        super().__init__(
            settings, topic=settings.kafka_document_added_topic, group_id=group_id
        )
        self.committed: list[tuple[bytes | None, int]] = []
        self._expected = expected
        self._stop_event = stop

    async def commit(self, event: ConsumedEvent) -> None:
        await super().commit(event)
        self.committed.append((event.key, event.offset))
        if len(self.committed) >= self._expected:
            self._stop_event.set()


async def run_ingest(
    settings: Settings,
    expected: int,
    capsys: pytest.CaptureFixture[str],
    group_id: str | None = None,
) -> str:
    """Runs the real `run_document_consumer` on the real broker until `expected` events are committed; returns its summary line."""
    stop = asyncio.Event()
    consumer = CommitCounter(
        settings,
        group_id=group_id or settings.kafka_ingest_group_id,
        expected=expected,
        stop=stop,
    )
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            status = await run_document_consumer(
                settings, consumer, sql_store(settings), WordEmbeddings(), stop
            )
    except TimeoutError:
        pytest.fail(
            f"{expected} events were not committed in {WAIT_SECONDS}s; committed: {consumer.committed}"
        )
    assert status == 0, capsys.readouterr().err
    return capsys.readouterr().out.strip()


async def publish_corpus(settings: Settings, files: dict[str, str]) -> int:
    """Writes `files` (relative path to text) into the corpus folder and sends one event per file of that folder."""
    for name, text in files.items():
        path = settings.corpus_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    publisher = KafkaEventPublisher(settings)
    try:
        return await CorpusPublisherService(
            publisher, settings.kafka_document_added_topic
        ).publish(settings.corpus_dir)
    finally:
        await publisher.close()


async def live_chunks(db_engine: AsyncEngine, prefix: str) -> dict[str, list[Chunk]]:
    """The live chunks of the live documents whose path starts with `prefix`, by path."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        rows = await session.execute(
            select(Document.source_path, Chunk)
            .join(Chunk, Chunk.document_id == Document.id)
            .where(
                Document.source_path.like(f"{prefix}%"),
                Document.deleted.is_(False),
                Chunk.deleted.is_(False),
            )
            .order_by(Document.source_path, Chunk.chunk_index)
        )
        found: dict[str, list[Chunk]] = {}
        for path, chunk in rows:
            found.setdefault(path, []).append(chunk)
        return found


def corpus_files(settings: Settings) -> dict[str, str]:
    """Two files, the first of them the fixture's own, with names no other test uses."""
    start = next(settings.corpus_dir.glob("start-*.md"))
    return {
        start.name: start.read_text(),
        f"guides/{start.stem}.md": "# Guide\n\nSecond file of the corpus.\n",
    }


async def test_corpus_events_sent_through_a_real_broker_are_stored_with_embeddings(
    ingest_settings: Settings,
    db_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = corpus_files(ingest_settings)

    sent = await publish_corpus(ingest_settings, files)
    summary = await run_ingest(ingest_settings, sent, capsys)

    stored = await live_chunks(db_engine, "")
    mine = {path: chunks for path, chunks in stored.items() if path in files}
    chunk_count = sum(len(chunks) for chunks in mine.values())
    assert (sent, sorted(mine)) == (2, sorted(files))
    assert (
        summary
        == f"consumed 2 events, {chunk_count} chunks, 0 already stored, 0 skipped"
    )
    assert {len(chunk.embedding) for chunks in mine.values() for chunk in chunks} == {
        1024
    }


async def test_a_committed_offset_is_not_read_again_by_its_group(
    ingest_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    topic = ingest_settings.kafka_document_added_topic
    group_id = ingest_settings.kafka_ingest_group_id
    await run_ingest_of_two_files(ingest_settings, capsys)
    third = DocumentAdded(source_path="third.md", content_hash="0" * 64)
    publisher = KafkaEventPublisher(ingest_settings)
    same_group = KafkaEventConsumer(ingest_settings, topic=topic, group_id=group_id)
    new_group = KafkaEventConsumer(
        ingest_settings, topic=topic, group_id=f"{group_id}.again"
    )
    try:
        await publisher.publish(topic, third.source_path, third)
        first_of_same_group = await read_one(same_group)
        first_three = [await read_one(new_group) for _ in range(3)]
    finally:
        await publisher.close()
        await same_group.close()
        await new_group.close()

    assert (first_of_same_group.key, first_of_same_group.offset) == (b"third.md", 2)
    assert [event.offset for event in first_three] == [0, 1, 2]


async def run_ingest_of_two_files(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    sent = await publish_corpus(settings, corpus_files(settings))
    await run_ingest(settings, sent, capsys)


async def test_an_invalid_event_is_skipped_and_the_next_one_is_stored(
    ingest_settings: Settings,
    db_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    topic = ingest_settings.kafka_document_added_topic
    publisher = KafkaEventPublisher(ingest_settings)
    producer = AIOKafkaProducer(
        bootstrap_servers=ingest_settings.kafka_bootstrap_servers
    )
    await producer.start()
    try:
        await publisher.ensure_topic(topic)
        await producer.send_and_wait(topic, value=b"not json", key=b"bad")
    finally:
        await producer.stop()
        await publisher.close()
    start = next(ingest_settings.corpus_dir.glob("start-*.md"))
    files = {start.name: start.read_text()}

    sent = await publish_corpus(ingest_settings, files)
    summary = await run_ingest(ingest_settings, sent + 1, capsys)

    stored = await live_chunks(db_engine, "start-")
    (name,) = files
    assert (sent, summary) == (
        1,
        f"consumed 2 events, {len(stored[name])} chunks, 0 already stored, 1 skipped",
    )
