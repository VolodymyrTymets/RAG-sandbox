"""Command-line entry points that need the whole app: `python -m app.cli --export-openapi` (task 4.1, ADR-0020),
`python -m app.cli --publish-corpus` (RAG-3.2, ADR-115) and `python -m app.cli --consume-documents` (RAG-3.3, ADR-118)."""

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from pydantic_settings import SettingsConfigDict

from app.config import Settings
from app.core.events import (
    EventBusError,
    EventConsumer,
    EventPublisher,
    KafkaEventConsumer,
    KafkaEventPublisher,
)
from app.core.logging import configure_logging
from app.core.openapi import is_current, render
from app.main import create_app
from app.services.chunking import MarkdownChunker
from app.services.corpus_publisher import (
    FETCH_HINT,
    CorpusMissingError,
    CorpusPublishError,
    CorpusPublisherService,
)
from app.services.document_consumer import DocumentConsumerService

# The committed contract at the repo root (ADR-0003); generated, never hand-edited.
OPENAPI_PATH = Path(__file__).resolve().parent.parent / "openapi.json"
EXPORT_COMMAND = "uv run python -m app.cli --export-openapi"


class ContractSettings(Settings):
    """Settings that ignore `.env`; init arguments still win over the environment."""

    model_config = SettingsConfigDict(env_file=None)


def contract_app() -> FastAPI:
    """The app the contract is taken from. Fixed settings: the file must not depend on a developer's
    `.env` or environment."""
    return create_app(ContractSettings(app_env="local", database_url=None))


def export_openapi(path: Path = OPENAPI_PATH, *, check: bool = False) -> int:
    """Write the OpenAPI contract to `path`, or with `check` only compare it. Returns the exit status."""
    app = contract_app()
    if check:
        if is_current(app, path):
            return 0
        sys.stderr.write(f"{path.name} is stale: run `{EXPORT_COMMAND}`\n")
        return 1
    path.write_text(render(app), encoding="utf-8")
    return 0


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


def main(
    argv: list[str] | None = None,
    *,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
    consumer_factory: Callable[[Settings], EventConsumer] = kafka_consumer,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="Project commands."
    )
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--export-openapi", action="store_true")
    command.add_argument(
        "--publish-corpus",
        action="store_true",
        help="send one document.added event per Markdown file of the corpus folder",
    )
    command.add_argument(
        "--consume-documents",
        action="store_true",
        help="read document.added events and chunk each file until stopped (SIGTERM or Ctrl-C)",
    )
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument("--path", type=Path, default=OPENAPI_PATH)
    options = parser.parse_args(argv)
    if options.publish_corpus or options.consume_documents:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        if options.consume_documents:
            return consume_documents(Settings(), consumer_factory)
        return publish_corpus(Settings(), bus_factory)
    return export_openapi(options.path, check=options.check)


if __name__ == "__main__":
    sys.exit(main())
