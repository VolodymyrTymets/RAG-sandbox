"""`python -m app.cli --build-graph` (RAG-6.11)."""

import asyncio
import logging
import os
import sys
from pathlib import Path

from app.config import Settings
from app.core.context_model import ContextModel, ContextModelUnavailable
from app.core.db import create_engine, create_session_factory
from app.core.graph_db import GraphUnavailableError, create_graph_driver
from app.core.llm import CloudTracingError, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.services.embedding.document_store import StoreUnavailableError
from app.services.embedding.entity_cache import DEFAULT_CACHE_PATH, EntityCache
from app.services.embedding.entity_extractor import (
    NUM_PREDICT,
    EntityExtractionUnavailable,
    EntityExtractor,
)
from app.services.embedding.graph_builder import GraphBuilder, GraphBuildError
from app.services.embedding.knowledge_graph import KnowledgeGraph

# Chunks asked of the model between two unloads: the server's memory for earlier prompts grows with them (rule P4).
UNLOAD_EVERY = 200
# Only the unload call of `ContextModel` is used; the window means nothing for it.
_UNLOAD_NUM_CTX = 4096


async def run_build(
    settings: Settings,
    *,
    cache_path: Path = DEFAULT_CACHE_PATH,
    cache_only: bool = False,
    skip_failed: bool = False,
    retry_failed: bool = False,
) -> int:
    """Build the missing chunks of the graph. Returns the exit status; an error is one line.

    `cache_only` calls no model and fails on the first chunk the cache does not have (the eval uses it).
    """
    engine = create_engine(settings)
    if engine is None:
        sys.stderr.write("DATABASE_URL is not set\n")
        return 1
    driver = create_graph_driver(settings)
    if driver is None:
        await engine.dispose()
        sys.stderr.write("NEO4J_URI and NEO4J_PASSWORD are not set\n")
        return 1
    model = (
        None
        if cache_only
        else ContextModel.from_settings(
            settings, num_ctx=_UNLOAD_NUM_CTX, num_predict=NUM_PREDICT
        )
    )
    try:
        builder = GraphBuilder(
            create_session_factory(engine),
            KnowledgeGraph(driver),
            EntityCache(cache_path),
            extractor=None if cache_only else EntityExtractor.from_settings(settings),
            model=settings.ollama_llm_model,
            unloader=model,
            unload_every=UNLOAD_EVERY,
            skip_failed=skip_failed,
            retry_failed=retry_failed,
        )
        summary = await builder.build()
    except (
        GraphBuildError,
        GraphUnavailableError,
        EntityExtractionUnavailable,
        ContextModelUnavailable,
        StoreUnavailableError,
    ) as error:
        # `str(error)` is a file and a chunk index, or the class of the cause: never a chunk's text or a query (D8).
        message = (
            "Ollama does not answer (OLLAMA_LLM, OLLAMA_LLM_MODEL)"
            if isinstance(error, EntityExtractionUnavailable)
            else "Neo4j does not answer (NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD)"
            if isinstance(error, GraphUnavailableError)
            else "the database does not answer (DATABASE_URL)"
            if isinstance(error, StoreUnavailableError)
            else str(error)
        )
        sys.stderr.write(f"{message}\n")
        return 1
    finally:
        if model is not None:
            await model.aclose()
        await driver.close()
        await engine.dispose()
    sys.stdout.write(
        f"graph: {summary.chunks} chunks written, {summary.extracted} extracted by the model, "
        f"{summary.failed} failed and left out, {summary.removed} dead chunks removed\n"
    )
    if summary.newly_failed:
        # The build did not cover the corpus: say which chunks, and do not report a clean run (AC5).
        sys.stderr.write(
            "left out as failed in this run:\n"
            + "".join(f"  {name}\n" for name in summary.newly_failed)
        )
        return 1
    return 0


def build_graph(
    settings: Settings, *, skip_failed: bool = False, retry_failed: bool = False
) -> int:
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        # Before any LangChain client exists: this command hands it the text of every chunk (rule P1).
        forbid_cloud_tracing(os.environ)
    except CloudTracingError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return asyncio.run(
        run_build(settings, skip_failed=skip_failed, retry_failed=retry_failed)
    )
