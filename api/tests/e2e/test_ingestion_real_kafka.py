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
from utils.kafka import KafkaTarget

from app.config import Settings
from app.core.events import ConsumedEvent, KafkaEventConsumer, KafkaEventPublisher
from app.schemas.embedding.document_events import DocumentAdded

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
    (corpus / "start.md").write_text(BODY.decode())
    suffix = uuid.uuid4().hex[:8]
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
