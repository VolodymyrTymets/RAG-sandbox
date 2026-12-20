"""`python -m app.cli --build-contextual-chunks` (RAG-6.9, ADR-146)."""

import asyncio
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

from langchain_core.embeddings import Embeddings

from app.config import Settings
from app.core.context_model import ContextModel, ContextModelUnavailable
from app.core.db import create_engine, create_session_factory
from app.core.llm import CloudTracingError, create_embeddings, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.services.embedding.context_cache import DEFAULT_CACHE_PATH, ContextCache
from app.services.embedding.context_writer import NUM_CTX, NUM_PREDICT, ContextWriter
from app.services.embedding.contextual_chunks import (
    ContextBuildError,
    ContextualChunkBuilder,
)
from app.services.embedding.document_consumer import EmbeddingUnavailableError
from app.services.embedding.document_store import StoreUnavailableError


async def run_build(
    settings: Settings,
    embeddings: Embeddings,
    *,
    cache_path: Path = DEFAULT_CACHE_PATH,
    cache_only: bool = False,
) -> int:
    """Build the missing rows. Returns the exit status; an error is one line.

    `cache_only` calls no model and fails on the first context the cache does not have (the eval uses it).
    """
    engine = create_engine(settings)
    if engine is None:
        sys.stderr.write("DATABASE_URL is not set\n")
        return 1
    model = (
        None
        if cache_only
        else ContextModel.from_settings(
            settings, num_ctx=NUM_CTX, num_predict=NUM_PREDICT
        )
    )
    try:
        builder = ContextualChunkBuilder(
            create_session_factory(engine),
            settings.corpus_dir,
            ContextCache(cache_path),
            embeddings,
            writer=None if model is None else ContextWriter(model),
            model=settings.ollama_llm_model,
            dimension=settings.vector_dimension,
            batch_size=settings.embedding_batch_size,
        )
        summary = await builder.build()
    except (
        ContextBuildError,
        ContextModelUnavailable,
        EmbeddingUnavailableError,
        StoreUnavailableError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    finally:
        if model is not None:
            await model.aclose()
        await engine.dispose()
    sys.stdout.write(
        f"built {summary.chunks} contextual chunks: {summary.written} contexts written by the model, "
        f"{summary.chunks - summary.written} from the cache, {summary.not_located} chunks not located in their file\n"
    )
    return 0


def build_contextual_chunks(
    settings: Settings,
    embeddings_factory: Callable[[Settings], Embeddings] = create_embeddings,
) -> int:
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        # Before any LangChain client exists: this command hands it the text of every chunk (rule P1).
        forbid_cloud_tracing(os.environ)
    except CloudTracingError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return asyncio.run(run_build(settings, embeddings_factory(settings)))
