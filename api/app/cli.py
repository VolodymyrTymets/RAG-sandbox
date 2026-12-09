"""Command-line entry points that need the whole app: `python -m app.cli --export-openapi` (task 4.1, ADR-0020) and
`python -m app.cli --publish-corpus` (RAG-3.2, ADR-115)."""

import argparse
import asyncio
import logging
import sys
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from pydantic_settings import SettingsConfigDict

from app.config import Settings
from app.core.events import (
    EventBusUnavailableError,
    EventPublisher,
    KafkaEventPublisher,
)
from app.core.openapi import is_current, render
from app.main import create_app
from app.services.corpus_publisher import (
    CorpusMissingError,
    CorpusPublishError,
    CorpusPublisherService,
)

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
    except (CorpusMissingError, CorpusPublishError, EventBusUnavailableError) as error:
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
    # to check, and the original stays as its `__cause__`, so the library's lines would only bury it.
    logging.getLogger("aiokafka").setLevel(logging.CRITICAL)
    return asyncio.run(run_corpus_events(settings, bus_factory(settings)))


def main(
    argv: list[str] | None = None,
    *,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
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
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument("--path", type=Path, default=OPENAPI_PATH)
    options = parser.parse_args(argv)
    if options.publish_corpus:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return publish_corpus(Settings(), bus_factory)
    return export_openapi(options.path, check=options.check)


if __name__ == "__main__":
    sys.exit(main())
