"""`ContextualChunkBuilder` on a real Postgres, with a fake model and a corpus in a temporary folder (RAG-6.9, ADR-146).

Each test has its own database (`unseeded_database_url`), because the builder commits.
"""

import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.documents import FakeEmbeddings

from app.config import Settings, get_settings
from app.core.context_model import ContextPromptTooLong
from app.core.db import create_engine, create_session_factory
from app.models import Chunk, ChunkContext, Document
from app.services.embedding.context_cache import ContextCache
from app.services.embedding.context_writer import ContextWriter
from app.services.embedding.contextual_chunks import (
    ContextBuildError,
    ContextSummary,
    ContextualChunkBuilder,
)
from app.services.embedding.document_consumer import EmbeddingUnavailableError

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
VECTOR = [1.0] + [0.0] * (DIMENSION - 1)


class Model:
    """Answers with the number of the call; `replies` are used first."""

    def __init__(self, *replies: str, error: Exception | None = None) -> None:
        self.prompts: list[str] = []
        # How many contexts had been written at each unload.
        self.unloads: list[int] = []
        self._replies = list(replies)
        self._error = error

    async def unload(self) -> None:
        self.unloads.append(len(self.prompts))

    async def complete(self, prompt: str) -> str:
        if self._error is not None:
            raise self._error
        self.prompts.append(prompt)
        if self._replies:
            return self._replies.pop(0)
        return f"context {len(self.prompts)}"


@pytest.fixture
async def factory(unseeded_database_url: str) -> AsyncIterator[Factory]:
    engine = create_engine(Settings(database_url=unseeded_database_url))
    assert engine is not None
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def builder(
    factory: Factory,
    corpus: Path,
    model: Model | None,
    *,
    embeddings: FakeEmbeddings | None = None,
    cache: str = "cache.jsonl",
) -> ContextualChunkBuilder:
    return ContextualChunkBuilder(
        factory,
        corpus,
        ContextCache(corpus / cache),
        embeddings if embeddings is not None else FakeEmbeddings(VECTOR),
        writer=None if model is None else ContextWriter(model),
        model="m",
        dimension=DIMENSION,
        batch_size=2,
    )


async def add_file(
    factory: Factory, corpus: Path, *contents: str, path: str = "a.md"
) -> list[str]:
    data = "\n\n".join(contents).encode()
    (corpus / path).write_bytes(data)
    async with factory() as session, session.begin():
        document = Document(
            source_path=path, content_hash=hashlib.sha256(data).hexdigest()
        )
        session.add(document)
        await session.flush()
        chunks = [
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content=content,
                embedding=VECTOR,
            )
            for index, content in enumerate(contents)
        ]
        session.add_all(chunks)
    return [chunk.id for chunk in chunks]


async def rows(factory: Factory) -> dict[str, tuple[str, str]]:
    async with factory() as session:
        found = await session.execute(
            select(ChunkContext.chunk_id, ChunkContext.context, ChunkContext.content)
        )
        return {row.chunk_id: (row.context, row.content) for row in found}


async def empty(factory: Factory) -> None:
    async with factory() as session, session.begin():
        await session.execute(delete(ChunkContext))


async def test_every_live_chunk_gets_a_row_with_context_and_text(
    factory: Factory, tmp_path: Path
) -> None:
    first, second = await add_file(factory, tmp_path, "one", "two")

    summary = await builder(factory, tmp_path, Model()).build()

    assert summary == ContextSummary(chunks=2, written=2, not_located=0)
    assert await rows(factory) == {
        first: ("context 1", "context 1\n\none"),
        second: ("context 2", "context 2\n\ntwo"),
    }


async def test_a_second_run_asks_and_embeds_nothing(
    factory: Factory, tmp_path: Path
) -> None:
    await add_file(factory, tmp_path, "one")
    await builder(factory, tmp_path, Model()).build()

    summary = await builder(
        factory,
        tmp_path,
        Model(error=AssertionError("must not ask")),
        embeddings=FakeEmbeddings(VECTOR, error=AssertionError("must not embed")),
    ).build()

    assert summary == ContextSummary(chunks=0, written=0, not_located=0)


async def test_a_run_that_stopped_is_finished_without_writing_a_context_again(
    factory: Factory, tmp_path: Path
) -> None:
    await add_file(factory, tmp_path, "one", "two")
    down = FakeEmbeddings(VECTOR, error=ConnectionError("refused"))
    with pytest.raises(EmbeddingUnavailableError):
        await builder(factory, tmp_path, Model(), embeddings=down).build()
    assert await rows(factory) == {}

    summary = await builder(
        factory, tmp_path, Model(error=AssertionError("must not ask"))
    ).build()

    assert summary == ContextSummary(chunks=2, written=0, not_located=0)


async def test_a_full_cache_fills_an_empty_table_with_no_model(
    factory: Factory, tmp_path: Path
) -> None:
    await add_file(factory, tmp_path, "one", "two")
    await builder(factory, tmp_path, Model()).build()
    before = await rows(factory)
    await empty(factory)

    summary = await builder(factory, tmp_path, None).build()

    assert summary == ContextSummary(chunks=2, written=0, not_located=0)
    assert await rows(factory) == before


async def test_without_a_model_a_missing_context_names_the_command(
    factory: Factory, tmp_path: Path
) -> None:
    await add_file(factory, tmp_path, "one")

    with pytest.raises(ContextBuildError, match="--build-contextual-chunks"):
        await builder(factory, tmp_path, None).build()

    assert await rows(factory) == {}


@pytest.mark.parametrize(
    "model",
    [
        Model("", "  "),
        Model(error=ContextPromptTooLong("does not fit num_ctx=1")),
    ],
    ids=["blank twice", "prompt too long"],
)
async def test_a_context_that_cannot_be_written_names_the_file_and_stores_nothing(
    factory: Factory, tmp_path: Path, model: Model
) -> None:
    await add_file(factory, tmp_path, "one")

    with pytest.raises(ContextBuildError, match="a.md"):
        await builder(factory, tmp_path, model).build()

    assert await rows(factory) == {}
    assert not (tmp_path / "cache.jsonl").exists()


async def test_a_file_that_changed_since_it_was_ingested_stops_the_build(
    factory: Factory, tmp_path: Path
) -> None:
    await add_file(factory, tmp_path, "one")
    (tmp_path / "a.md").write_text("another text")

    with pytest.raises(ContextBuildError, match="a.md"):
        await builder(factory, tmp_path, Model()).build()


async def test_a_long_file_is_shown_in_the_window_of_the_chunk_also_after_a_restart(
    factory: Factory, tmp_path: Path
) -> None:
    # Two chunks of 30,000 characters: the second starts in the first window of 40,000, the third in the second one.
    contents = [letter * 30_000 for letter in "abc"]
    ids = await add_file(factory, tmp_path, *contents)
    whole = Model()
    await builder(factory, tmp_path, whole).build()
    await empty(factory)
    async with factory() as session, session.begin():
        session.add(
            ChunkContext(chunk_id=ids[0], context="x", content="x", embedding=VECTOR)
        )

    resumed = Model(error=AssertionError("the same keys are in the cache"))
    summary = await builder(factory, tmp_path, resumed).build()

    assert summary == ContextSummary(chunks=2, written=0, not_located=0)
    document = "\n\n".join(contents)
    assert f"<document>\n{document[40_000:80_000]}\n</document>" in whole.prompts[2]


async def test_the_model_is_unloaded_only_when_the_window_changes(
    factory: Factory, tmp_path: Path
) -> None:
    # Two chunks in the first window of a long file and one in the second, then another file.
    await add_file(factory, tmp_path, "a" * 30_000, "b" * 30_000, "c" * 30_000)
    await add_file(factory, tmp_path, "one", "two", path="b.md")
    model = Model()

    await builder(factory, tmp_path, model).build()

    assert model.unloads == [2, 3]


async def test_a_stored_path_that_leads_out_of_the_corpus_is_not_read(
    factory: Factory, tmp_path: Path
) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    await add_file(factory, tmp_path, "secret", path="outside.md")
    async with factory() as session, session.begin():
        await session.execute(update(Document).values(source_path="../outside.md"))

    with pytest.raises(ContextBuildError, match="outside the corpus"):
        await builder(factory, corpus, Model()).build()
