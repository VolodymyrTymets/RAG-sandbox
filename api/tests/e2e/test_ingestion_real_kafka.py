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

import httpx
import pytest
from aiokafka import AIOKafkaProducer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.auth import sign_in
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY
from utils.kafka import KafkaTarget
from utils.word_embeddings import WordEmbeddings

from app.cli.consume_documents import run_document_consumer, sql_store
from app.config import Settings
from app.core.events import ConsumedEvent, KafkaEventConsumer, KafkaEventPublisher
from app.main import create_app
from app.models import Chunk, Document
from app.schemas.embedding.document_events import DocumentAdded
from app.seeds.items.init_admin import ADMINS, DEV_SEED_PASSWORD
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
        app_env="test",
        jwt_secret=ACCESS_KEY,
        jwt_refresh_token_secret=REFRESH_KEY,
    )


async def read_one(kafka_event_consumer: KafkaEventConsumer) -> ConsumedEvent:
    """The next event, or a failure after `WAIT_SECONDS`; a consumer that has not joined its group yet polls `None` for a while."""
    seen = 0
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            while True:
                event = await kafka_event_consumer.poll(0.5)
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
    kafka_event_publisher = KafkaEventPublisher(ingest_settings)
    kafka_event_consumer = KafkaEventConsumer(
        ingest_settings, topic=topic, group_id=ingest_settings.kafka_ingest_group_id
    )
    try:
        await kafka_event_publisher.ensure_topic(topic)
        await kafka_event_publisher.publish(topic, added.source_path, added)
        event = await read_one(kafka_event_consumer)
        await kafka_event_consumer.commit(event)
    finally:
        await kafka_event_publisher.close()
        await kafka_event_consumer.close()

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
    commit_counter = CommitCounter(
        settings,
        group_id=group_id or settings.kafka_ingest_group_id,
        expected=expected,
        stop=stop,
    )
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            status = await run_document_consumer(
                settings, commit_counter, sql_store(settings), WordEmbeddings(), stop
            )
    except TimeoutError:
        pytest.fail(
            f"{expected} events were not committed in {WAIT_SECONDS}s; committed: {commit_counter.committed}"
        )
    assert status == 0, capsys.readouterr().err
    return capsys.readouterr().out.strip()


async def publish_corpus(settings: Settings, files: dict[str, str]) -> int:
    """Writes `files` (relative path to text) into the corpus folder and sends one event per file of that folder."""
    for name, text in files.items():
        path = settings.corpus_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    kafka_event_publisher = KafkaEventPublisher(settings)
    try:
        return await CorpusPublisherService(
            kafka_event_publisher, settings.kafka_document_added_topic
        ).publish(settings.corpus_dir)
    finally:
        await kafka_event_publisher.close()


async def live_chunks(
    db_engine: AsyncEngine, paths: list[str]
) -> dict[str, list[Chunk]]:
    """The live chunks of the live documents at `paths`, by path."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        rows = await session.execute(
            select(Document.source_path, Chunk)
            .join(Chunk, Chunk.document_id == Document.id)
            .where(
                Document.source_path.in_(paths),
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

    mine = await live_chunks(db_engine, list(files))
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
    kafka_event_publisher = KafkaEventPublisher(ingest_settings)
    same_group_kafka_event_consumer = KafkaEventConsumer(
        ingest_settings, topic=topic, group_id=group_id
    )
    new_group_kafka_event_consumer = KafkaEventConsumer(
        ingest_settings, topic=topic, group_id=f"{group_id}.again"
    )
    try:
        await kafka_event_publisher.publish(topic, third.source_path, third)
        first_of_same_group = await read_one(same_group_kafka_event_consumer)
        first_three = [await read_one(new_group_kafka_event_consumer) for _ in range(3)]
    finally:
        await kafka_event_publisher.close()
        await same_group_kafka_event_consumer.close()
        await new_group_kafka_event_consumer.close()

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
    kafka_event_publisher = KafkaEventPublisher(ingest_settings)
    aiokafka_producer = AIOKafkaProducer(
        bootstrap_servers=ingest_settings.kafka_bootstrap_servers
    )
    await aiokafka_producer.start()
    try:
        await kafka_event_publisher.ensure_topic(topic)
        await aiokafka_producer.send_and_wait(topic, value=b"not json", key=b"bad")
    finally:
        await aiokafka_producer.stop()
        await kafka_event_publisher.close()
    start = next(ingest_settings.corpus_dir.glob("start-*.md"))
    files = {start.name: start.read_text()}

    sent = await publish_corpus(ingest_settings, files)
    summary = await run_ingest(ingest_settings, sent + 1, capsys)

    stored = await live_chunks(db_engine, list(files))
    (name,) = files
    assert (sent, summary) == (
        1,
        f"consumed 2 events, {len(stored[name])} chunks, 0 already stored, 1 skipped",
    )


UPLOAD_PATH = "/api/v1/documents"


async def admin_uploads(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, name: str, *bodies: str
) -> list[httpx.Response]:
    """Signs in as the seeded admin and uploads `name` once for each body, through an app wired to the real publisher."""
    # The autouse `offline_turn_events` fixture puts a fake bus in `app.main`; this flow is about the real one.
    monkeypatch.setattr("app.main.KafkaEventPublisher", KafkaEventPublisher)
    answers: list[httpx.Response] = []
    async with running_client(create_app(settings)) as client:
        tokens = await sign_in(client, ADMINS[0]["email"], DEV_SEED_PASSWORD)
        for body in bodies:
            answers.append(
                await client.post(
                    UPLOAD_PATH,
                    headers=tokens.headers,
                    files={"file": (name, body.encode(), "application/octet-stream")},
                )
            )
    return answers


async def chunks_of(
    db_engine: AsyncEngine, source_path: str
) -> list[tuple[str, bool, str]]:
    """(id, deleted, content) of every chunk of the document, deleted ones included, in reading order."""
    async with AsyncSession(db_engine) as session:
        rows = await session.execute(
            select(Chunk.id, Chunk.deleted, Chunk.content)
            .join(Document, Chunk.document_id == Document.id)
            .where(Document.source_path == source_path)
            .order_by(Chunk.created_at, Chunk.chunk_index)
        )
        return [(row.id, row.deleted, row.content) for row in rows]


def upload_names(settings: Settings) -> tuple[str, str]:
    """The file name an upload of this test uses, and a word that only its text holds."""
    suffix = settings.kafka_ingest_group_id.removeprefix("ingest.")
    return f"notes-{suffix}.md", suffix


async def test_an_admin_upload_is_stored_by_the_consumer_from_a_real_broker(
    ingest_settings: Settings,
    db_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name, word = upload_names(ingest_settings)

    (answer,) = await admin_uploads(
        ingest_settings,
        monkeypatch,
        name,
        f"# Notes\n\nThe word {word} is only here.\n",
    )
    summary = await run_ingest(ingest_settings, 1, capsys)

    stored = await chunks_of(db_engine, f"uploads/{name}")
    assert (answer.status_code, answer.json()["sourcePath"]) == (202, f"uploads/{name}")
    assert [(deleted, word in content) for _, deleted, content in stored] == [
        (False, True)
    ]
    assert summary == "consumed 1 events, 1 chunks, 0 already stored, 0 skipped"


async def test_a_second_upload_of_a_name_replaces_the_chunks_and_an_old_event_cannot_bring_them_back(
    ingest_settings: Settings,
    db_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name, word = upload_names(ingest_settings)
    path = f"uploads/{name}"
    first = f"# Notes\n\nThe word {word}-old is only here.\n"
    second = f"# Notes\n\nThe word {word}-new is only here.\n"

    (first_answer,) = await admin_uploads(ingest_settings, monkeypatch, name, first)
    await run_ingest(ingest_settings, 1, capsys)
    (second_answer,) = await admin_uploads(ingest_settings, monkeypatch, name, second)
    replaced = await run_ingest(ingest_settings, 1, capsys)
    after_replace = await chunks_of(db_engine, path)
    # The first event is still on the topic and its hash is no longer the stored file's: a new group reads both again.
    replayed = await run_ingest(
        ingest_settings,
        2,
        capsys,
        group_id=f"{ingest_settings.kafka_ingest_group_id}.replay",
    )
    after_replay = await chunks_of(db_engine, path)

    assert (first_answer.status_code, second_answer.status_code) == (202, 202)
    assert replaced == "consumed 1 events, 1 chunks, 0 already stored, 0 skipped"
    assert [(deleted, f"{word}-old" in text) for _, deleted, text in after_replace] == [
        (True, True),
        (False, False),
    ]
    assert replayed == "consumed 2 events, 0 chunks, 1 already stored, 1 skipped"
    assert after_replay == after_replace
