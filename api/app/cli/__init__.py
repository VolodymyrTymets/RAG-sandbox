"""Command-line entry points that need the whole app, run as `python -m app.cli`. One module per command:
`build_child_chunks`, `build_contextual_chunks`, `build_graph`, `export_openapi`, `publish_corpus`, `consume_documents`, `consume_turns`, `draft_golden_dataset`, `review_golden_dataset`, `review_multi_turn_dataset`, `freeze_baseline`, `setup_checkpointer` and `setup_memory_store`."""

import argparse
from collections.abc import Callable
from pathlib import Path

from langchain_core.embeddings import Embeddings

# The modules, not their functions: each function is named like its module and would replace it as an attribute here.
from app.cli import (
    build_child_chunks,
    build_contextual_chunks,
    build_graph,
    consume_documents,
    consume_turns,
    draft_golden_dataset,
    export_openapi,
    freeze_baseline,
    publish_corpus,
    review_golden_dataset,
    review_multi_turn_dataset,
    setup_checkpointer,
    setup_memory_store,
)
from app.config import Settings
from app.core.events import EventConsumer, EventPublisher, KafkaEventPublisher
from app.core.llm import create_embeddings
from app.services.embedding.document_store import DocumentStore
from app.services.eval.golden_dataset_file import GOLDEN_DATASET_PATH
from app.services.eval.multi_turn_dataset_file import MULTI_TURN_DATASET_PATH


def main(
    argv: list[str] | None = None,
    *,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
    consumer_factory: Callable[
        [Settings], EventConsumer
    ] = consume_documents.kafka_consumer,
    store_factory: Callable[[Settings], DocumentStore] = consume_documents.sql_store,
    embeddings_factory: Callable[[Settings], Embeddings] = create_embeddings,
    models_factory: Callable[
        [Settings], draft_golden_dataset.ModelProvider
    ] = draft_golden_dataset.ollama_models,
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
    command.add_argument(
        "--consume-turns",
        action="store_true",
        help="read chat.turn.completed events and update each user's long-term memories until stopped (RAG-6.13; SIGTERM or Ctrl-C)",
    )
    command.add_argument(
        "--draft-golden-dataset",
        action="store_true",
        help="draft the golden dataset of questions with the local chat model (needs Ollama and the corpus folder)",
    )
    command.add_argument(
        "--review-golden-dataset",
        action="store_true",
        help="check the golden dataset against the corpus folder and print the sheet to review it from (read-only, needs no Ollama)",
    )
    command.add_argument(
        "--review-multi-turn-dataset",
        action="store_true",
        help="check the multi-turn dataset (RAG-6.4) against the corpus folder and print the sheet to review it from (read-only, needs no Ollama)",
    )
    command.add_argument(
        "--freeze-baseline",
        action="store_true",
        help="make run 0 (eval/baseline.json) from the last three runs of the score history (read-only on the history, needs no Ollama)",
    )
    command.add_argument(
        "--setup-checkpointer",
        action="store_true",
        help="create the tables of the chat's conversation checkpointer (RAG-6.12; needs the database; safe to run again)",
    )
    command.add_argument(
        "--setup-memory-store",
        action="store_true",
        help="create the tables of the long-term memory store (RAG-6.13; needs the database; safe to run again)",
    )
    command.add_argument(
        "--build-child-chunks",
        action="store_true",
        help="cut every stored chunk that has no child chunks, embed the pieces and store them (needs Ollama and the database)",
    )
    command.add_argument(
        "--build-contextual-chunks",
        action="store_true",
        help="write a context for every stored chunk that has none, embed both and store them (needs Ollama, the database and the corpus folder; hours)",
    )
    command.add_argument(
        "--build-graph",
        action="store_true",
        help="extract entities for every stored chunk that is not in the Neo4j graph and write them (needs Ollama, the database and Neo4j; hours)",
    )
    parser.add_argument(
        "--skip-failed",
        action="store_true",
        help="with --build-graph: leave a chunk whose reply cannot be read out of the graph instead of stopping",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="with --build-graph: ask the model again for the chunks marked failed",
    )
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="the dataset file to write",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="picks the passages",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing dataset file (--draft-golden-dataset) or baseline file (--freeze-baseline)",
    )
    parser.add_argument("--path", type=Path, default=export_openapi.OPENAPI_PATH)
    options = parser.parse_args(argv)
    if not options.draft_golden_dataset and (
        options.out is not None or options.seed is not None
    ):
        parser.error("--out and --seed only go with --draft-golden-dataset")
    if options.force and not (options.draft_golden_dataset or options.freeze_baseline):
        parser.error(
            "--force only goes with --draft-golden-dataset or --freeze-baseline"
        )
    if (options.skip_failed or options.retry_failed) and not options.build_graph:
        parser.error("--skip-failed and --retry-failed only go with --build-graph")
    if options.setup_checkpointer:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return setup_checkpointer.setup_checkpointer(Settings())
    if options.setup_memory_store:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return setup_memory_store.setup_memory_store(Settings())
    if options.consume_turns:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return consume_turns.consume_turns(Settings())
    if options.build_graph:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return build_graph.build_graph(
            Settings(),
            skip_failed=options.skip_failed,
            retry_failed=options.retry_failed,
        )
    if options.draft_golden_dataset:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return draft_golden_dataset.draft_golden_dataset(
            Settings(),
            GOLDEN_DATASET_PATH if options.out is None else options.out,
            draft_golden_dataset.DEFAULT_SEED if options.seed is None else options.seed,
            force=options.force,
            model_factory=models_factory,
        )
    if options.freeze_baseline:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return freeze_baseline.freeze_baseline(force=options.force)
    if options.review_golden_dataset:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return review_golden_dataset.review_golden_dataset(
            Settings(), GOLDEN_DATASET_PATH
        )
    if options.review_multi_turn_dataset:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return review_multi_turn_dataset.review_multi_turn_dataset(
            Settings(), MULTI_TURN_DATASET_PATH
        )
    if options.build_child_chunks:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return build_child_chunks.build_child_chunks(Settings(), embeddings_factory)
    if options.build_contextual_chunks:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        return build_contextual_chunks.build_contextual_chunks(
            Settings(), embeddings_factory
        )
    if options.publish_corpus or options.consume_documents:
        if options.check:
            parser.error("--check only goes with --export-openapi")
        if options.consume_documents:
            return consume_documents.consume_documents(
                Settings(), consumer_factory, store_factory, embeddings_factory
            )
        return publish_corpus.publish_corpus(Settings(), bus_factory)
    return export_openapi.export_openapi(options.path, check=options.check)
