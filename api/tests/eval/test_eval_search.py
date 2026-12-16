"""The scores of the search on the golden dataset: recall@5, MRR@5 and precision@5. Tasks: RAG-5.3, RAG-5.4.a (ADR-128, ADR-129).

Run with `uv --directory api run --group eval pytest tests/eval`: it needs Docker, Ollama with the embedding model, the corpus folder
and, for the other eval modules, the `eval` dependency group. The shared setup is in `conftest.py`. It sets no quality floor (run 0 is 5.6).
"""

import sys
from collections.abc import Callable
from importlib.metadata import version
from urllib.parse import urlparse

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.progress import Progress
from utils.eval.score_sheet import ScoreSheet

from app.config import Settings
from app.core.db import create_session_factory
from app.core.llm import create_embeddings
from app.models import Chunk, Document
from app.schemas.eval.golden_dataset import GoldenDataset
from app.schemas.eval.score_history import RunSettings
from app.services.chat.retrieval import RetrievalService
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.retrieval_scorer import (
    DEFAULT_K,
    RetrievalReporter,
    RetrievalScorer,
)


async def test_the_search_finds_the_source_of_each_answerable_case(
    ingested_settings: Settings,
    golden_dataset: GoldenDataset,
    engine: AsyncEngine,
    record_property: Callable[[str, object], None],
    capsys: pytest.CaptureFixture[str],
    progress: Progress,
    score_sheet: ScoreSheet,
) -> None:
    # Arrange
    async with engine.connect() as connection:
        documents = await connection.scalar(select(func.count(Document.id)))
        chunks = await connection.scalar(select(func.count(Chunk.id)))
    files = CorpusPublisherService.list_corpus(ingested_settings.corpus_dir)
    assert documents == len(files), "the stored documents are not the corpus files"
    assert chunks, "no chunk was stored"
    searcher = RetrievalService(
        create_session_factory(engine),
        create_embeddings(ingested_settings),
        ingested_settings.vector_dimension,
    )

    # Act
    progress.phase(f"search: scoring {len(golden_dataset.cases)} cases (k={DEFAULT_K})")
    report = await RetrievalScorer(searcher, DEFAULT_K).score(golden_dataset)
    progress.phase("search: done, writing the report")

    # Assert: the numbers are numbers; what they are is not judged here (no floor before run 0).
    answerable = sum(1 for case in golden_dataset.cases if case.answerable)
    assert len(report.scores) == answerable
    assert 0.0 <= report.mrr <= report.recall <= 1.0
    assert 0.0 <= report.precision <= 1.0
    header = [
        f"k={report.k} · chunk_size={ingested_settings.chunk_size} chunk_overlap={ingested_settings.chunk_overlap}",
        f"embedding model {ingested_settings.ollama_emb_model} at {urlparse(ingested_settings.ollama_emb).netloc}",
        f"stored {documents} documents, {chunks} chunks · corpus digest {golden_dataset.meta.corpus_digest[:12]}",
    ]
    with capsys.disabled():
        sys.stdout.write("\n" + RetrievalReporter.render(report, header))
    record_property(f"recall_at_{report.k}", report.recall)
    record_property(f"mrr_at_{report.k}", report.mrr)
    record_property(f"precision_at_{report.k}", report.precision)
    record_property("scored", len(report.scores))
    record_property("left_out", report.left_out)
    score_sheet.search_done(
        report,
        RunSettings(
            chunk_size=ingested_settings.chunk_size,
            chunk_overlap=ingested_settings.chunk_overlap,
            stored_chunks=chunks,
            corpus_digest=golden_dataset.meta.corpus_digest,
            embedding_model=ingested_settings.ollama_emb_model,
            chat_model=ingested_settings.ollama_llm_model,
            judge_model=ingested_settings.ollama_llm_model,
            top_k=ingested_settings.retrieval_top_k,
            max_distance=ingested_settings.retrieval_max_distance,
            k=report.k,
            ragas_version=version("ragas"),
        ),
    )
