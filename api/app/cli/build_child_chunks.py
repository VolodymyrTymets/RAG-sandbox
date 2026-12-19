"""`python -m app.cli --build-child-chunks` (RAG-6.8, ADR-145)."""

import asyncio
import logging
import os
import sys
from collections.abc import Callable

from langchain_core.embeddings import Embeddings

from app.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.llm import CloudTracingError, create_embeddings, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.services.embedding.child_chunks import ChildChunkBuilder, ChildSplitter
from app.services.embedding.document_consumer import EmbeddingUnavailableError
from app.services.embedding.document_store import StoreUnavailableError


async def run_build(settings: Settings, embeddings: Embeddings) -> int:
    """Build the missing children. Returns the exit status; an error is one line."""
    engine = create_engine(settings)
    if engine is None:
        sys.stderr.write("DATABASE_URL is not set\n")
        return 1
    try:
        builder = ChildChunkBuilder(
            create_session_factory(engine),
            ChildSplitter(
                size=settings.child_chunk_size, overlap=settings.child_chunk_overlap
            ),
            embeddings,
            dimension=settings.vector_dimension,
            batch_size=settings.embedding_batch_size,
        )
        summary = await builder.build()
    except (EmbeddingUnavailableError, StoreUnavailableError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    finally:
        await engine.dispose()
    sys.stdout.write(
        f"built {summary.children} child chunks for {summary.parents} chunks\n"
    )
    return 0


def build_child_chunks(
    settings: Settings,
    embeddings_factory: Callable[[Settings], Embeddings] = create_embeddings,
) -> int:
    configure_logging(settings.log_level)
    # One line per Ollama call would bury the progress of the build.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        # Before any LangChain client exists: this command hands it the text of every chunk (rule P1).
        forbid_cloud_tracing(os.environ)
    except CloudTracingError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return asyncio.run(run_build(settings, embeddings_factory(settings)))
