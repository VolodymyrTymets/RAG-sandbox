"""`EvalGraph`: the eval's graph is built from the entity cache alone, and says how many chunks it left out (RAG-6.11, AC11)."""

import hashlib
from pathlib import Path

import pytest
from utils.eval.graph import EvalGraph
from utils.neo4j import GraphTarget

from app.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.models import Chunk, Document
from app.schemas.embedding.graph_entities import ChunkGraph
from app.services.embedding.entity_cache import EntityCache
from app.services.embedding.entity_extractor import (
    NUM_PREDICT,
    PROMPT_VERSION,
    RETRY_SEED,
    RETRY_TEMPERATURE,
)
from app.services.embedding.graph_builder import BUILD_COMMAND, GraphBuildError

VECTOR = [1.0] + [0.0] * (get_settings().vector_dimension - 1)
MODEL = "qwen3:8b"


def key(source_path: str, chunk: str) -> str:
    return EntityCache.key(
        model=MODEL,
        prompt_version=PROMPT_VERSION,
        num_predict=NUM_PREDICT,
        retry_temperature=RETRY_TEMPERATURE,
        retry_seed=RETRY_SEED,
        source_path=source_path,
        chunk=chunk,
    )


async def add_chunks(settings: Settings, *contents: str) -> None:
    engine = create_engine(settings)
    assert engine is not None
    try:
        async with create_session_factory(engine)() as session, session.begin():
            document = Document(
                source_path="a.md", content_hash=hashlib.sha256(b"a").hexdigest()
            )
            session.add(document)
            await session.flush()
            session.add_all(
                Chunk(
                    document_id=document.id,
                    chunk_index=index,
                    content=content,
                    embedding=VECTOR,
                )
                for index, content in enumerate(contents)
            )
    finally:
        await engine.dispose()


def settings_for(database_url: str, target: GraphTarget) -> Settings:
    return target.settings().model_copy(
        update={"database_url": database_url, "ollama_llm_model": MODEL}
    )


async def test_the_graph_is_built_from_the_cache_and_the_failed_chunks_are_counted(
    unseeded_database_url: str, graph_target: GraphTarget, tmp_path: Path
) -> None:
    settings = settings_for(unseeded_database_url, graph_target)
    await add_chunks(settings, "fine", "broken")
    cache = EntityCache(tmp_path / "entities.jsonl")
    cache.put(key("a.md", "fine"), ChunkGraph(entities=("guard",), relations=()))
    cache.put_failed(key("a.md", "broken"))

    summary, live = await EvalGraph.build(settings, tmp_path / "entities.jsonl")

    assert (summary.chunks, summary.failed, summary.extracted, live) == (1, 1, 0, 2)


async def test_a_chunk_with_no_cache_entry_fails_at_once_naming_the_build_command(
    unseeded_database_url: str, graph_target: GraphTarget, tmp_path: Path
) -> None:
    settings = settings_for(unseeded_database_url, graph_target)
    await add_chunks(settings, "uncached")

    with pytest.raises(GraphBuildError, match="--build-graph") as caught:
        await EvalGraph.build(settings, tmp_path / "entities.jsonl")

    assert BUILD_COMMAND in str(caught.value)
