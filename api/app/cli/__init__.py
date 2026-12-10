"""Command-line entry points that need the whole app, run as `python -m app.cli`. One module per command:
`export_openapi`, `publish_corpus` and `consume_documents`."""

import argparse
from collections.abc import Callable
from pathlib import Path

from langchain_core.embeddings import Embeddings

# The modules, not their functions: each function is named like its module and would replace it as an attribute here.
from app.cli import consume_documents, export_openapi, publish_corpus
from app.config import Settings
from app.core.events import EventConsumer, EventPublisher, KafkaEventPublisher
from app.core.llm import create_embeddings
from app.services.embedding.document_store import DocumentStore


def main(
    argv: list[str] | None = None,
    *,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
    consumer_factory: Callable[
        [Settings], EventConsumer
    ] = consume_documents.kafka_consumer,
    store_factory: Callable[[Settings], DocumentStore] = consume_documents.sql_store,
    embeddings_factory: Callable[[Settings], Embeddings] = create_embeddings,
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
        help="read document.added events, embed and store each file until stopped (SIGTERM or Ctrl-C)",
    )
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument("--path", type=Path, default=export_openapi.OPENAPI_PATH)
    options = parser.parse_args(argv)
    if options.publish_corpus or options.consume_documents:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        if options.consume_documents:
            return consume_documents.consume_documents(
                Settings(), consumer_factory, store_factory, embeddings_factory
            )
        return publish_corpus.publish_corpus(Settings(), bus_factory)
    return export_openapi.export_openapi(options.path, check=options.check)
