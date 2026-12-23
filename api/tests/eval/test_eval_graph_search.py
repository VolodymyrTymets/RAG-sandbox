"""Corrective RAG on the golden dataset, search only: recall@5, MRR@5 and precision@5 of the chunks the turn graph ends with. Task: RAG-6.10.a (ADR-148).

Run by naming the file, once per side: `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false CHAT_QUERY_REWRITE=false CHAT_CORRECTIVE=false uv --directory api run --group eval pytest tests/eval/test_eval_graph_search.py`
and the same with `CHAT_CORRECTIVE=true` (the overrides make the control the plain hybrid search whatever `api/.env` says).
Both sides go through the turn graph, so they share the chat's distance cutoff and differ by the loop only; the scores are not comparable with the
raw search of `test_eval_search.py`. A full `pytest tests/eval` does not collect it (`tests/conftest.py`), and it writes nothing to the repository (P2).
Needs Docker, Ollama with the embedding and the chat model, the corpus folder and the `eval` group.
"""

import asyncio
import sys
from collections.abc import Callable
from urllib.parse import urlparse

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.preflight import OllamaPreflight
from utils.eval.progress import Progress
from utils.eval.run_settings import RunSettingsBuilder

from app.config import Settings
from app.core.llm import create_chat_model
from app.graph.graph import GraphBuilder
from app.models import Chunk, Document
from app.schemas.eval.golden_dataset import GoldenDataset
from app.services.chat.chat import ChatService
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.graph_searcher import GraphSearcher
from app.services.eval.retrieval_scorer import (
    DEFAULT_K,
    RetrievalReporter,
    RetrievalScorer,
)
from app.services.retrievals.corrective.chunk_grader import ChunkGrader
from app.services.retrievals.corrective.query_reformulator import QueryReformulator
from app.services.retrievals.service import RetrievalService


@pytest.fixture(scope="module")
def chat_host_ready(eval_settings: Settings, progress: Progress) -> None:
    """The chat model (it grades and reformulates) is there, or the run stops naming the host before the ingestion."""
    # Sync on purpose, like the ingestion fixture: an async module fixture would run on another loop than the tests.
    progress.phase(
        asyncio.run(
            OllamaPreflight.check(
                eval_settings.ollama_llm, eval_settings.ollama_llm_model
            )
        )
    )


async def test_the_search_finds_the_source_of_each_case_through_the_turn_graph(
    chat_host_ready: None,
    ingested_settings: Settings,
    retrieval_service: RetrievalService,
    rerank_model: str | None,
    golden_dataset: GoldenDataset,
    engine: AsyncEngine,
    record_property: Callable[[str, object], None],
    capsys: pytest.CaptureFixture[str],
    progress: Progress,
) -> None:
    # Arrange: the chat as `get_chat_service` builds it, over the ingested database; the grader and reformulator as the app builds them.
    async with engine.connect() as connection:
        documents = await connection.scalar(select(func.count(Document.id)))
        chunks = await connection.scalar(select(func.count(Chunk.id)))
    files = CorpusPublisherService.list_corpus(ingested_settings.corpus_dir)
    assert documents == len(files), "the stored documents are not the corpus files"
    assert chunks, "no chunk was stored"
    chat = ChatService(
        retrieval_service,
        create_chat_model(ingested_settings),
        ingested_settings.retrieval_top_k,
        ingested_settings.retrieval_max_distance,
    )
    searcher = GraphSearcher(
        GraphBuilder.build(),
        chat,
        ChunkGrader.from_settings(ingested_settings),
        QueryReformulator.from_settings(ingested_settings),
        ingested_settings.retrieval_top_k,
    )
    not_answerable = [
        case.question for case in golden_dataset.cases if not case.answerable
    ]

    # Act
    progress.phase(
        f"graph search: scoring {len(golden_dataset.cases)} cases (k={DEFAULT_K})"
    )
    report = await RetrievalScorer(searcher, DEFAULT_K).score(golden_dataset)
    progress.phase("graph search: asking the not-answerable questions")
    unanswered = await searcher.unanswered(not_answerable)
    progress.phase("graph search: done, writing the report")

    # Assert: the numbers are numbers; what they are is the verdict of the record, not of this test (no floor, ADR-129).
    answerable = sum(1 for case in golden_dataset.cases if case.answerable)
    assert len(report.scores) == answerable
    assert 0.0 <= report.mrr <= report.recall <= 1.0
    assert 0.0 <= report.precision <= 1.0
    assert 0 <= unanswered <= len(not_answerable)
    header = [
        f"graph search, nothing written to eval/scores.json · k={report.k} · chunk_size={ingested_settings.chunk_size} chunk_overlap={ingested_settings.chunk_overlap}",
        f"embedding model {ingested_settings.ollama_emb_model} at {urlparse(ingested_settings.ollama_emb).netloc} · chat model {ingested_settings.ollama_llm_model} · max_distance={ingested_settings.retrieval_max_distance}",
        f"stored {documents} documents, {chunks} chunks · corpus digest {golden_dataset.meta.corpus_digest[:12]}",
        RunSettingsBuilder.describe(
            retrieval_service,
            rerank_model,
            RunSettingsBuilder.corrective_retries(ingested_settings),
        ),
    ]
    with capsys.disabled():
        sys.stdout.write("\n" + RetrievalReporter.render(report, header))
        sys.stdout.write(
            f"\nnot-answerable questions that ended with no chunk: {unanswered} of {len(not_answerable)}\n"
        )
    record_property(f"recall_at_{report.k}", report.recall)
    record_property(f"mrr_at_{report.k}", report.mrr)
    record_property(f"precision_at_{report.k}", report.precision)
    record_property("scored", len(report.scores))
    record_property("not_answerable_unanswered", unanswered)
