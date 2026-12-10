"""`python -m app.cli --consume-documents` (RAG-3.3): the exit status, what it prints, the signals, and the other commands."""

import asyncio
import hashlib
import signal
from collections.abc import Callable
from pathlib import Path

import pytest
from utils.events import FakeEventConsumer

from app.cli import consume_documents, main
from app.cli.consume_documents import consume_until_stopped, run_document_consumer
from app.config import Settings
from app.core.events import ConsumedEvent

TOPIC = "document.added"


def corpus_with(root: Path, *names: str) -> tuple[Path, list[ConsumedEvent]]:
    events: list[ConsumedEvent] = []
    for offset, name in enumerate(names):
        data = b"# Page\n\ntext\n"
        (root / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        value = f'{{"source_path":"{name}","content_hash":"{digest}"}}'.encode()
        events.append(ConsumedEvent(TOPIC, 0, offset, name.encode(), value))
    return root, events


async def test_it_prints_what_it_consumed_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    corpus, events = corpus_with(tmp_path, "a.md", "b.md")
    fake = FakeEventConsumer(events)

    # Act
    async with asyncio.timeout(5):
        status = await run_document_consumer(
            Settings(corpus_dir=corpus), fake, fake.stop
        )

    # Assert
    captured = capsys.readouterr()
    assert (status, captured.out, captured.err) == (
        0,
        "consumed 2 events, 2 chunks, 0 skipped\n",
        "",
    )
    assert fake.closed is True


async def test_the_chunk_settings_reach_the_chunker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    (tmp_path / "a.md").write_text("# Page\n\n" + "word " * 100, encoding="utf-8")
    data = (tmp_path / "a.md").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    value = f'{{"source_path":"a.md","content_hash":"{digest}"}}'.encode()
    fake = FakeEventConsumer([ConsumedEvent(TOPIC, 0, 0, b"a.md", value)])
    settings = Settings(corpus_dir=tmp_path, chunk_size=100, chunk_overlap=10)

    # Act
    async with asyncio.timeout(5):
        await run_document_consumer(settings, fake, fake.stop)

    # Assert
    assert capsys.readouterr().out.startswith("consumed 1 events, 6 chunks")


async def test_a_missing_corpus_is_one_line_naming_the_fetch_script_and_reads_no_event(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventConsumer()

    # Act
    status = await run_document_consumer(
        Settings(corpus_dir=tmp_path / "nope"), fake, fake.stop
    )

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert "./fetch-corpus.sh" in captured.err
    assert fake.closed is True


async def test_an_empty_corpus_folder_is_the_same_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange: a bind mount of a folder that does not exist on the host is an empty folder in the container.
    fake = FakeEventConsumer()

    # Act
    status = await run_document_consumer(Settings(corpus_dir=tmp_path), fake, fake.stop)

    # Assert
    assert status == 1
    assert "./fetch-corpus.sh" in capsys.readouterr().err


async def test_a_broker_that_goes_away_is_one_line_naming_the_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    corpus, events = corpus_with(tmp_path, "a.md", "b.md")
    fake = FakeEventConsumer(events, fail_after=1)

    # Act
    async with asyncio.timeout(5):
        status = await run_document_consumer(
            Settings(corpus_dir=corpus), fake, fake.stop
        )

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert "KAFKA_BOOTSTRAP_SERVERS" in captured.err
    assert fake.closed is True


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT"])
async def test_a_stop_signal_ends_an_idle_consumer_with_status_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    # Arrange: the loop's signal registration is the boundary; the handlers are recorded, never installed, so no real
    # signal is sent to the test process.
    corpus, _events = corpus_with(tmp_path, "a.md")
    handlers: dict[int, Callable[[], None]] = {}
    registered = asyncio.Event()
    loop = asyncio.get_running_loop()

    def record(sig: int, callback: Callable[[], None], *_args: object) -> None:
        handlers[sig] = callback
        if len(handlers) == 2:
            registered.set()

    monkeypatch.setattr(loop, "add_signal_handler", record)
    monkeypatch.setattr(loop, "remove_signal_handler", lambda _sig: True)
    fake = FakeEventConsumer()
    task = asyncio.create_task(consume_until_stopped(Settings(corpus_dir=corpus), fake))
    async with asyncio.timeout(5):
        await registered.wait()

    # Act
    handlers[getattr(signal, name)]()
    async with asyncio.timeout(5):
        status = await task

    # Assert
    assert set(handlers) == {signal.SIGTERM, signal.SIGINT}
    assert (status, capsys.readouterr().out) == (
        0,
        "consumed 0 events, 0 chunks, 0 skipped\n",
    )
    assert fake.closed is True


def test_main_builds_the_consumer_from_the_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange: a consumer whose broker is gone at once, so `main` returns without a signal.
    corpus, events = corpus_with(tmp_path, "a.md")
    monkeypatch.setenv("CORPUS_DIR", str(corpus))
    monkeypatch.setenv("KAFKA_INGEST_GROUP_ID", "other-group")
    fake = FakeEventConsumer(events, fail_after=0)
    seen: list[str] = []
    # `configure_logging` replaces the root logger's handlers: recorded here, so the test run keeps its own.
    levels: list[str] = []
    monkeypatch.setattr(consume_documents, "configure_logging", levels.append)
    monkeypatch.setenv("LOG_LEVEL", "WARNING")

    def factory(settings: Settings) -> FakeEventConsumer:
        seen.append(settings.kafka_ingest_group_id)
        return fake

    # Act
    status = main(["--consume-documents"], consumer_factory=factory)

    # Assert
    assert (status, seen, levels) == (1, ["other-group"], ["WARNING"])
    assert "KAFKA_BOOTSTRAP_SERVERS" in capsys.readouterr().err
    assert fake.closed is True


@pytest.mark.parametrize(
    "argv",
    [
        ["--consume-documents", "--check"],
        ["--consume-documents", "--publish-corpus"],
        ["--consume-documents", "--export-openapi"],
    ],
    ids=["check with consume", "consume with publish", "consume with export"],
)
def test_a_wrong_combination_with_the_consume_command_is_a_usage_error(
    argv: list[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)

    assert raised.value.code == 2
