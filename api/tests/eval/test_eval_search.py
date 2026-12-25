"""The scores of the search on the golden dataset: recall@5, MRR@5 and precision@5. Tasks: RAG-5.3, RAG-5.4.a, RAG-6.2.a (ADR-128, ADR-129, ADR-136).

Run with `uv --directory api run --group eval pytest tests/eval`: it needs Docker, Ollama with the embedding model, the corpus folder
and the `eval` dependency group (the score entry names the Ragas version). The shared setup is in `conftest.py`. It sets no quality floor (run 0 is 5.6).
"""

import sys
from collections.abc import Callable
from urllib.parse import urlparse

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.progress import Progress
from utils.eval.run_settings import RunSettingsBuilder
from utils.eval.score_sheet import ScoreSheet

from app.config import Settings
from app.models import Chunk, Document
from app.schemas.eval.golden_dataset import GoldenDataset
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.retrieval_scorer import (
    DEFAULT_K,
    RetrievalReporter,
    RetrievalScorer,
)
from app.services.retrievals.service import RetrievalService


async def test_the_search_finds_the_source_of_each_answerable_case(
    score_sheet: ScoreSheet,
    ragas_version: str,
    ingested_settings: Settings,
    retrieval_service: RetrievalService,
    rerank_model: str | None,
    graph_build: int | None,
    golden_dataset: GoldenDataset,
    engine: AsyncEngine,
    record_property: Callable[[str, object], None],
    capsys: pytest.CaptureFixture[str],
    progress: Progress,
) -> None:
    # Arrange
    async with engine.connect() as connection:
        documents = await connection.scalar(select(func.count(Document.id)))
        chunks = await connection.scalar(select(func.count(Chunk.id)))
    files = CorpusPublisherService.list_corpus(ingested_settings.corpus_dir)
    assert documents == len(files), "the stored documents are not the corpus files"
    assert chunks, "no chunk was stored"
    searcher = retrieval_service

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
        RunSettingsBuilder.describe(
            searcher,
            rerank_model,
            RunSettingsBuilder.corrective_retries(ingested_settings),
        ),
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
        RunSettingsBuilder.build(
            ingested_settings,
            searcher,
            k=report.k,
            stored_chunks=chunks,
            corpus_digest=golden_dataset.meta.corpus_digest,
            ragas_version=ragas_version,
            rerank_model=rerank_model,
            graph_failed_chunks=graph_build,
        ),
    )
