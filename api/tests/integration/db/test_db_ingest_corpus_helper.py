"""`ingest_corpus` of the eval tests (RAG-5.3) on a real Postgres with fake embeddings: the fixture is proved without Ollama."""

from pathlib import Path

from sqlalchemy import func, select
from utils.documents import FakeEmbeddings
from utils.eval.ingestion import ingest_corpus
from utils.eval.reviewing import FILE_TEXT, corpus_with

from app.config import Settings
from app.core.db import create_engine
from app.models import Chunk, Document


async def counts(settings: Settings) -> tuple[int, int]:
    engine = create_engine(settings)
    assert engine is not None
    try:
        async with engine.connect() as connection:
            documents = await connection.scalar(select(func.count(Document.id)))
            chunks = await connection.scalar(select(func.count(Chunk.id)))
    finally:
        await engine.dispose()
    return documents or 0, chunks or 0


async def test_every_file_of_the_corpus_is_stored_with_its_chunks(
    tmp_path: Path, unseeded_database_url: str
) -> None:
    # Arrange
    corpus = corpus_with(
        tmp_path / "corpus", {"a.md": FILE_TEXT, "dir/b.md": FILE_TEXT}
    )
    settings = Settings(database_url=unseeded_database_url, corpus_dir=corpus)
    embeddings = FakeEmbeddings([1.0] + [0.0] * (settings.vector_dimension - 1))

    done: list[tuple[int, int]] = []

    # Act
    summary = await ingest_corpus(
        settings, embeddings, lambda n, of: done.append((n, of))
    )

    # Assert
    documents, chunks = await counts(settings)
    assert (summary.files, summary.skipped, documents) == (2, 0, 2)
    assert chunks == summary.chunks > 0
    assert done == [(1, 2), (2, 2)]


async def test_ingesting_the_same_corpus_again_stores_nothing_twice(
    tmp_path: Path, unseeded_database_url: str
) -> None:
    corpus = corpus_with(tmp_path / "corpus", {"a.md": FILE_TEXT})
    settings = Settings(database_url=unseeded_database_url, corpus_dir=corpus)
    embeddings = FakeEmbeddings([1.0] + [0.0] * (settings.vector_dimension - 1))
    first = await ingest_corpus(settings, embeddings)

    second = await ingest_corpus(settings, embeddings)

    assert (second.files, second.already_stored) == (0, 1)
    assert await counts(settings) == (1, first.chunks)
