"""The ingestion consumer (RAG-3.3 to RAG-3.5). The boundaries are fakes (event bus, store, embeddings); the corpus is real."""

import asyncio
import hashlib
import json
import logging
from pathlib import Path

import pytest
from ollama import ResponseError
from utils.documents import FakeDocumentStore, FakeEmbeddings
from utils.events import FakeEventConsumer

from app.core.events import ConsumedEvent, EventBusUnavailableError
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.document_consumer import (
    ConsumeSummary,
    DocumentConsumerService,
    EmbeddingUnavailableError,
)
from app.services.embedding.document_store import (
    DocumentRejectedError,
    StoreUnavailableError,
)

TOPIC = "document.added"
DIMENSION = 3
VECTOR = [1.0, 0.0, 0.0]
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


def service_for(
    consumer: FakeEventConsumer,
    corpus: Path,
    store: FakeDocumentStore | None = None,
    embeddings: FakeEmbeddings | None = None,
    *,
    batch_size: int = 32,
) -> DocumentConsumerService:
    return DocumentConsumerService(
        consumer,
        MarkdownChunker(size=1000, overlap=200),
        corpus,
        store if store is not None else FakeDocumentStore(),
        embeddings if embeddings is not None else FakeEmbeddings(VECTOR),
        dimension=DIMENSION,
        batch_size=batch_size,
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
        "stored a.md: chunks=2",
        "stored sub/b.md: chunks=1",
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


async def test_the_file_is_saved_with_one_embedding_of_each_chunk_text(
    corpus: Path,
) -> None:
    # Arrange
    digest = write(corpus, "a.md")
    consumer = FakeEventConsumer([added("a.md", digest)])
    store, embeddings = FakeDocumentStore(), FakeEmbeddings(VECTOR)

    # Act
    await run_through(service_for(consumer, corpus, store, embeddings), consumer)

    # Assert
    (saved,) = store.saved
    assert (saved.source_path, saved.content_hash) == ("a.md", digest)
    assert [d.chunk_index for d in saved.drafts] == [0, 1]
    assert embeddings.batches == [[d.content for d in saved.drafts]]
    assert saved.embeddings == [VECTOR, VECTOR]


async def test_the_chunks_are_embedded_in_batches_of_the_configured_size(
    corpus: Path,
) -> None:
    # Arrange: three sections, so three chunks.
    text = "# A\n\none\n\n# B\n\ntwo\n\n# C\n\nthree\n"
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md", text))])
    store, embeddings = FakeDocumentStore(), FakeEmbeddings(VECTOR)

    # Act
    await run_through(
        service_for(consumer, corpus, store, embeddings, batch_size=2), consumer
    )

    # Assert
    assert [len(batch) for batch in embeddings.batches] == [2, 1]
    assert len(store.saved[0].embeddings) == 3


async def test_a_file_with_no_chunk_is_saved_without_calling_the_model(
    corpus: Path,
) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md", ""))])
    store, embeddings = FakeDocumentStore(), FakeEmbeddings(VECTOR)

    # Act
    await run_through(service_for(consumer, corpus, store, embeddings), consumer)

    # Assert
    assert ([d.drafts for d in store.saved], embeddings.batches) == ([[]], [])


@pytest.mark.parametrize(
    ("stored_hash", "soft_deleted", "message"),
    [
        (sha256(BODY.encode()), False, "already stored a.md"),
        (sha256(BODY.encode()), True, "already stored a.md (soft-deleted)"),
        ("0" * 64, True, "already stored a.md (soft-deleted)"),
    ],
    ids=["same hash", "soft-deleted", "soft-deleted and changed"],
)
async def test_a_stored_file_is_neither_embedded_nor_saved_and_its_event_is_committed(
    corpus: Path,
    caplog: pytest.LogCaptureFixture,
    stored_hash: str,
    soft_deleted: bool,
    message: str,
) -> None:
    # Arrange
    event = added("a.md", write(corpus, "a.md"))
    consumer = FakeEventConsumer([event])
    store = FakeDocumentStore(
        {"a.md": stored_hash}, soft_deleted=["a.md"] if soft_deleted else []
    )
    embeddings = FakeEmbeddings(VECTOR)

    # Act
    with caplog.at_level(
        logging.INFO, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(
            service_for(consumer, corpus, store, embeddings), consumer
        )

    # Assert
    assert summary == ConsumeSummary(files=0, chunks=0, skipped=0, already_stored=1)
    assert (store.saved, embeddings.batches, consumer.commits) == ([], [], [event])
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, message)
    ]


async def test_a_changed_file_is_embedded_and_saved_with_its_new_hash(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    new_hash = write(corpus, "a.md")
    event = added("a.md", new_hash)
    consumer = FakeEventConsumer([event])
    store, embeddings = FakeDocumentStore({"a.md": "0" * 64}), FakeEmbeddings(VECTOR)

    # Act
    with caplog.at_level(
        logging.INFO, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(
            service_for(consumer, corpus, store, embeddings), consumer
        )

    # Assert
    assert summary == ConsumeSummary(files=1, chunks=2, skipped=0)
    assert [(d.source_path, d.content_hash) for d in store.saved] == [
        ("a.md", new_hash)
    ]
    assert (len(embeddings.batches), consumer.commits) == (1, [event])
    assert [record.getMessage() for record in caplog.records] == [
        "replaced a.md: chunks=2"
    ]


async def test_an_old_event_of_a_changed_file_changes_nothing(corpus: Path) -> None:
    # Arrange: the file and the store hold the new version, the replayed event the one before it.
    new_hash = write(corpus, "a.md")
    event = added("a.md", sha256(b"the old version"))
    consumer = FakeEventConsumer([event])
    store, embeddings = FakeDocumentStore({"a.md": new_hash}), FakeEmbeddings(VECTOR)

    # Act
    summary = await run_through(
        service_for(consumer, corpus, store, embeddings), consumer
    )

    # Assert
    assert (summary.skipped, consumer.commits) == (1, [event])
    assert (store.saved, embeddings.batches) == ([], [])


async def test_a_changed_file_is_not_replaced_when_ollama_is_down(corpus: Path) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md"))])
    store = FakeDocumentStore({"a.md": "0" * 64})
    embeddings = FakeEmbeddings(VECTOR, ConnectionError())

    # Act
    with pytest.raises(EmbeddingUnavailableError):
        await run_through(service_for(consumer, corpus, store, embeddings), consumer)

    # Assert: uncommitted, so the event is read again.
    assert (store.saved, consumer.commits) == ([], [])


async def test_a_changed_file_the_model_refuses_keeps_its_old_version(
    corpus: Path,
) -> None:
    # Arrange
    event = added("a.md", write(corpus, "a.md", "# T\n\nPOISON\n"))
    consumer = FakeEventConsumer([event])
    store = FakeDocumentStore({"a.md": "0" * 64})
    embeddings = FakeEmbeddings(VECTOR, refuses="POISON")

    # Act
    summary = await run_through(
        service_for(consumer, corpus, store, embeddings), consumer
    )

    # Assert
    assert (summary.skipped, consumer.commits, store.saved) == (1, [event], [])


@pytest.mark.parametrize(
    ("store", "embeddings", "raised"),
    [
        (
            FakeDocumentStore(read_error=StoreUnavailableError(OSError())),
            FakeEmbeddings(VECTOR),
            StoreUnavailableError,
        ),
        (
            FakeDocumentStore(save_error=StoreUnavailableError(OSError())),
            FakeEmbeddings(VECTOR),
            StoreUnavailableError,
        ),
        (
            FakeDocumentStore(),
            FakeEmbeddings(VECTOR, ConnectionError("http://secret-host:11434")),
            EmbeddingUnavailableError,
        ),
        (
            FakeDocumentStore(),
            FakeEmbeddings(VECTOR, ResponseError("model not found")),
            EmbeddingUnavailableError,
        ),
        (FakeDocumentStore(), FakeEmbeddings([1.0]), RuntimeError),
    ],
    ids=[
        "database down on the lookup",
        "database down on the save",
        "ollama unreachable",
        "model not pulled",
        "wrong vector length",
    ],
)
async def test_an_event_that_cannot_be_stored_ends_the_run_uncommitted(
    corpus: Path,
    store: FakeDocumentStore,
    embeddings: FakeEmbeddings,
    raised: type[Exception],
) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md"))])

    # Act
    with pytest.raises(raised) as error:
        await run_through(service_for(consumer, corpus, store, embeddings), consumer)

    # Assert
    assert (consumer.commits, store.saved) == ([], [])
    assert "secret-host" not in str(error.value)


async def test_a_file_holding_a_nul_byte_is_skipped_and_not_embedded(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: Postgres text cannot hold it, so storing it would fail on every restart.
    event = added("a.md", write(corpus, "a.md", "# T\n\nbad\x00byte\n"))
    consumer = FakeEventConsumer([event])
    embeddings = FakeEmbeddings(VECTOR)

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(
            service_for(consumer, corpus, embeddings=embeddings), consumer
        )

    # Assert
    assert (summary.skipped, embeddings.batches, consumer.commits) == (1, [], [event])
    assert [record.getMessage() for record in caplog.records] == [
        "skipped a.md: it holds a NUL byte"
    ]


async def test_a_file_the_model_keeps_refusing_is_skipped_committed_and_the_next_one_is_stored(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    bad = added("bad.md", write(corpus, "bad.md", "# T\n\nPOISON\n"), offset=0)
    good = added("good.md", write(corpus, "good.md"), offset=1)
    consumer = FakeEventConsumer([bad, good])
    store = FakeDocumentStore()
    embeddings = FakeEmbeddings(VECTOR, refuses="POISON")

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(
            service_for(consumer, corpus, store, embeddings), consumer
        )

    # Assert
    assert (summary.files, summary.skipped) == (1, 1)
    assert [d.source_path for d in store.saved] == ["good.md"]
    assert consumer.commits == [bad, good]
    assert [record.getMessage() for record in caplog.records] == [
        "the embedding model answered HTTP 500, trying once more",
        "skipped bad.md: the embedding model refuses its text (HTTP 500)",
    ]


async def test_one_error_from_a_busy_model_does_not_skip_the_file(corpus: Path) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md"))])
    store = FakeDocumentStore()

    # Act
    summary = await run_through(
        service_for(consumer, corpus, store, FakeEmbeddings(VECTOR, busy_calls=1)),
        consumer,
    )

    # Assert
    assert (summary.files, summary.skipped) == (1, 0)
    assert [d.source_path for d in store.saved] == ["a.md"]


async def test_a_file_the_database_rejects_is_skipped_and_committed(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    event = added("a.md", write(corpus, "a.md"))
    consumer = FakeEventConsumer([event])
    store = FakeDocumentStore(save_error=DocumentRejectedError("22000"))

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert (summary.files, summary.skipped, consumer.commits) == (0, 1, [event])
    assert [record.getMessage() for record in caplog.records] == [
        "skipped a.md: the database rejects its data (SQLSTATE 22000)"
    ]


FILE_ID = "0b5f3a52-6a62-4a3e-9d3c-5c1a0a9a4f10"


def uploaded(
    source_path: str, content_hash: str, file_id: str = FILE_ID, offset: int = 0
) -> ConsumedEvent:
    value = json.dumps(
        {"source_path": source_path, "content_hash": content_hash, "file_id": file_id}
    )
    return ConsumedEvent(TOPIC, 0, offset, source_path.encode(), value.encode())


async def test_an_upload_is_read_from_the_store_and_saved_with_its_chunks(
    corpus: Path,
) -> None:
    # Arrange
    data = BODY.encode()
    event = uploaded("uploads/notes.md", sha256(data))
    consumer = FakeEventConsumer([event])
    store = FakeDocumentStore(uploads={FILE_ID: data})

    # Act
    summary = await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (1, 0)
    assert store.upload_reads == [(FILE_ID, "uploads/notes.md")]
    assert [saved.source_path for saved in store.saved] == ["uploads/notes.md"]
    assert consumer.commits == [event]


async def test_an_upload_whose_row_is_missing_is_skipped_and_committed(
    corpus: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    event = uploaded("uploads/gone.md", sha256(b"x"))
    consumer = FakeEventConsumer([event])
    store = FakeDocumentStore()

    # Act
    with caplog.at_level(
        logging.WARNING, logger="app.services.embedding.document_consumer"
    ):
        summary = await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)
    assert consumer.commits == [event]
    assert [record.getMessage() for record in caplog.records] == [
        "skipped uploads/gone.md: no upload with this id and name"
    ]


async def test_an_old_event_of_a_replaced_upload_changes_nothing(corpus: Path) -> None:
    # Arrange: the row now holds the newer bytes, as `DocumentUploadService` updates it in place.
    old = uploaded("uploads/notes.md", sha256(b"# Old\n\nold text\n"), offset=0)
    consumer = FakeEventConsumer([old])
    store = FakeDocumentStore(uploads={FILE_ID: b"# New\n\nnew text\n"})

    # Act
    summary = await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)
    assert store.saved == []


async def test_an_upload_that_is_not_utf_8_is_skipped(corpus: Path) -> None:
    # Arrange
    data = b"\xff\xfe not text"
    consumer = FakeEventConsumer([uploaded("uploads/bad.md", sha256(data))])
    store = FakeDocumentStore(uploads={FILE_ID: data})

    # Act
    summary = await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert (summary.files, summary.skipped) == (0, 1)


async def test_a_corpus_event_never_reads_an_upload(corpus: Path) -> None:
    # Arrange
    consumer = FakeEventConsumer([added("a.md", write(corpus, "a.md"))])
    store = FakeDocumentStore()

    # Act
    await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert store.upload_reads == []


async def test_a_database_that_is_down_while_reading_an_upload_ends_the_run_uncommitted(
    corpus: Path,
) -> None:
    # Arrange
    consumer = FakeEventConsumer([uploaded("uploads/a.md", sha256(b"x"))])
    store = FakeDocumentStore(upload_error=StoreUnavailableError(OSError()))

    # Act
    with pytest.raises(StoreUnavailableError):
        await run_through(service_for(consumer, corpus, store), consumer)

    # Assert
    assert consumer.commits == []
