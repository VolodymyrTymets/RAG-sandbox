"""The ingestion consumer (RAG-3.3). The boundary is the event bus (`FakeEventConsumer`); the corpus is a real folder."""

import asyncio
import hashlib
import json
import logging
from pathlib import Path

import pytest
from utils.events import FakeEventConsumer

from app.core.events import ConsumedEvent, EventBusUnavailableError
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.document_consumer import (
    ConsumeSummary,
    DocumentConsumerService,
)

TOPIC = "document.added"
BODY = "# Title\n\nSECRET-BODY text.\n\n## Part\n\nmore text\n"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def added(source_path: str, content_hash: str, offset: int = 0) -> ConsumedEvent:
    value = json.dumps({"source_path": source_path, "content_hash": content_hash})
    return ConsumedEvent(TOPIC, 0, offset, source_path.encode(), value.encode())


def write(corpus: Path, source_path: str, text: str = BODY) -> str:
    """Put a file in the corpus and return the hash its event carries."""
    path = corpus / source_path
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode()
    path.write_bytes(data)
    return sha256(data)


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    folder = tmp_path / "corpus"
    folder.mkdir()
    return folder


def service_for(consumer: FakeEventConsumer, corpus: Path) -> DocumentConsumerService:
    return DocumentConsumerService(
        consumer,
        MarkdownChunker(size=1000, overlap=200),
        corpus,
        poll_seconds=1.0,
    )


async def run_through(
    service: DocumentConsumerService, consumer: FakeEventConsumer
) -> ConsumeSummary:
    async with asyncio.timeout(5):
        return await service.run(consumer.stop)


async def test_each_event_of_a_file_is_chunked_logged_and_committed(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    one = added("a.md", write(corpus, "a.md"), offset=0)
    two = added("sub/b.md", write(corpus, "sub/b.md", "# Only\n\ntext\n"), offset=1)
    consumer = FakeEventConsumer([one, two])

    # Act
    with caplog.at_level(
        logging.INFO, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.chunks, summary.skipped) == (2, 3, 0)
    assert consumer.commits == [one, two]
    assert [record.getMessage() for record in caplog.records] == [
        "chunked a.md: chunks=2",
        "chunked sub/b.md: chunks=1",
    ]


async def test_the_log_names_the_file_and_never_its_text(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md"))])

    # Act
    with caplog.at_level(logging.DEBUG):
        await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert "SECRET-BODY" not in caplog.text


async def test_a_file_with_no_text_is_consumed_with_zero_chunks(corpus: Path) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md", ""))])

    # Act
    summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.chunks, summary.skipped) == (1, 0, 0)


@pytest.mark.parametrize(
    "value",
    [
        b"not json at all",
        None,
        b'{"source_path":"a.md"}',
        b'{"source_path":"../a.md","content_hash":"' + b"0" * 64 + b'"}',
        b'{"source_path":"a.md","content_hash":"' + b"0" * 64 + b'","extra":1}',
    ],
    ids=["not json", "no value", "no hash", "path leaves the corpus", "unknown field"],
)
async def test_an_event_that_is_not_a_document_added_is_skipped_committed_and_the_next_one_runs(
    corpus: Path, value: bytes | None, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    bad = ConsumedEvent(TOPIC, 0, 0, b"a.md", value)
    good = added("good.md", write(corpus, "good.md"), offset=1)
    consumer = FakeEventConsumer([bad, good])

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (1, 1)
    assert consumer.commits == [bad, good]
    assert [record.getMessage() for record in caplog.records] == [
        "skipped an invalid event at offset 0 (key a.md)"
    ]


async def test_the_log_of_an_invalid_event_never_holds_its_value(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    bad = ConsumedEvent(TOPIC, 0, 3, b"a.md", b"RAW-VALUE-THAT-MUST-NOT-BE-LOGGED")
    consumer = FakeEventConsumer([bad])

    # Act
    with caplog.at_level(logging.DEBUG):
        await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert "RAW-VALUE" not in caplog.text


async def test_a_file_that_changed_after_its_event_is_skipped(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    stale = added("a.md", sha256(b"what it was"))
    write(corpus, "a.md")
    consumer = FakeEventConsumer([stale])

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)
    assert [record.getMessage() for record in caplog.records] == [
        "skipped a.md: its content hash differs from the event"
    ]


async def test_a_file_that_is_not_there_is_skipped_and_committed(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    event = added("gone.md", sha256(b"x"))
    consumer = FakeEventConsumer([event])

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)
    assert consumer.commits == [event]
    assert [record.getMessage() for record in caplog.records] == [
        "skipped gone.md: it cannot be read (FileNotFoundError)"
    ]


async def test_a_file_that_is_not_utf_8_is_skipped(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    data = b"\xff\xfe not utf-8"
    (corpus / "bad.md").write_bytes(data)
    consumer = FakeEventConsumer([added("bad.md", sha256(data))])

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert summary.skipped == 1
    assert [record.getMessage() for record in caplog.records] == [
        "skipped bad.md: it is not UTF-8 text"
    ]


async def test_a_path_the_operating_system_cannot_take_is_skipped_and_does_not_stop_the_run(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: a NUL byte passes `DocumentAdded` (it is only a string) and makes the file system call raise ValueError.
    # Uncaught, it would end the process before the commit, and a restart would read the same event again for ever.
    poison = added("a\u0000b.md", "0" * 64, offset=0)
    good = added("good.md", write(corpus, "good.md"), offset=1)
    consumer = FakeEventConsumer([poison, good])

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (1, 1)
    assert consumer.commits == [poison, good]
    assert [record.getMessage() for record in caplog.records] == [
        "skipped a\x00b.md: its path is not valid"
    ]


async def test_a_symlink_that_leaves_the_corpus_is_skipped_and_its_target_never_read(
    corpus: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    outside = tmp_path / "outside.md"
    data = b"# Outside\n\nOUTSIDE-TEXT\n"
    outside.write_bytes(data)
    (corpus / "link.md").symlink_to(outside)
    consumer = FakeEventConsumer([added("link.md", sha256(data))])

    # Act
    with caplog.at_level(logging.DEBUG):
        summary = await run_through(service_for(consumer, corpus), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)
    assert "OUTSIDE-TEXT" not in caplog.text


async def test_a_stop_while_the_consumer_is_idle_ends_the_run_without_a_commit(
    corpus: Path,
) -> None:
    # Arrange
    consumer = FakeEventConsumer()
    service = service_for(consumer, corpus)
    stop = asyncio.Event()
    task = asyncio.create_task(service.run(stop))
    await asyncio.sleep(0)

    # Act
    stop.set()
    async with asyncio.timeout(5):
        summary = await task

    # Assert
    assert (summary, consumer.commits) == (ConsumeSummary(0, 0, 0), [])


class StopsWhenItHandsOutAnEvent(FakeEventConsumer):
    """Sets the stop flag as the event leaves, so the stop arrives while that event is in hand."""

    def __init__(self, stop: asyncio.Event, events: list[ConsumedEvent]) -> None:
        super().__init__(events)
        self._stop = stop

    async def poll(self, wait_seconds: float) -> ConsumedEvent | None:
        event = await super().poll(wait_seconds)
        if event is not None:
            self._stop.set()
        return event


async def test_the_event_in_hand_is_finished_and_committed_when_a_stop_arrives(
    corpus: Path,
) -> None:
    # Arrange
    stop = asyncio.Event()
    first = added("a.md", write(corpus, "a.md"), offset=0)
    second = added("b.md", write(corpus, "b.md"), offset=1)
    consumer = StopsWhenItHandsOutAnEvent(stop, [first, second])

    # Act
    async with asyncio.timeout(5):
        summary = await service_for(consumer, corpus).run(stop)

    # Assert
    assert (summary.files, consumer.commits) == (1, [first])


async def test_a_broker_that_goes_away_ends_the_run_with_the_error_and_keeps_what_was_committed(
    corpus: Path,
) -> None:
    # Arrange
    first = added("a.md", write(corpus, "a.md"))
    consumer = FakeEventConsumer([first], fail_after=1)

    # Act
    async with asyncio.timeout(5):
        with pytest.raises(EventBusUnavailableError):
            await service_for(consumer, corpus).run(asyncio.Event())

    # Assert
    assert consumer.commits == [first]
