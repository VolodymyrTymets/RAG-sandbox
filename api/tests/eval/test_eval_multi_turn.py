"""Query rewriting on the multi-turn set: recall@5, MRR@5 and precision@5 of each follow-up as asked and as rewritten. Task: RAG-6.4.a (ADR-140).

Run by naming the file, once per technique: `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py`
(the overrides make the control the plain hybrid search whatever `api/.env` says).
A full `pytest tests/eval` does not collect it (`tests/conftest.py`), so a failed run of it cannot cost a full run its `scores.json` entry
(ADR-131). It writes nothing to the repository: the multi-turn set is not the golden dataset and the run is not run 0's series (P2).
Needs Docker, Ollama with the embedding and the chat model, the corpus folder, the `eval` group, and a multi-turn set a person has read.
"""

import hashlib
import sys
from collections.abc import Callable
from urllib.parse import urlparse

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.progress import Progress
from utils.eval.run_settings import RunSettingsBuilder

from app.config import Settings
from app.models import Chunk, Document
from app.schemas.eval.multi_turn_dataset import MultiTurnDataset
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.multi_turn_dataset_file import MULTI_TURN_DATASET_PATH
from app.services.eval.multi_turn_scorer import MultiTurnReporter, MultiTurnScorer
from app.services.eval.retrieval_scorer import DEFAULT_K
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter
from app.services.retrievals.service import RetrievalService


async def test_the_search_finds_the_source_of_each_follow_up_as_asked_and_as_rewritten(
    # First, on purpose: it is a session fixture of its own, so the unread set fails the run before `ingested_settings` embeds the corpus.
    multi_turn_dataset: MultiTurnDataset,
    ingested_settings: Settings,
    retrieval_service: RetrievalService,
    query_rewriter: QueryRewriter,
    rerank_model: str | None,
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

    # Act
    progress.phase(
        f"multi-turn: scoring {len(multi_turn_dataset.cases)} follow-ups twice (k={DEFAULT_K})"
    )
    report = await MultiTurnScorer(retrieval_service, query_rewriter, DEFAULT_K).score(
        multi_turn_dataset
    )
    progress.phase("multi-turn: done, writing the report")

    # Assert: the numbers are numbers; what they say is the verdict of the record, not of this test (no floor, ADR-129).
    for arm in (report.control, report.technique):
        assert len(arm.ranks) == len(multi_turn_dataset.cases)
        assert 0.0 <= arm.mrr <= arm.recall <= 1.0
        assert 0.0 <= arm.precision <= 1.0
    sha256 = hashlib.sha256(MULTI_TURN_DATASET_PATH.read_bytes()).hexdigest()
    header = [
        f"retrieval-only, 1 run, nothing written to eval/scores.json · k={report.k} · chunk_size={ingested_settings.chunk_size} chunk_overlap={ingested_settings.chunk_overlap}",
        f"embedding model {ingested_settings.ollama_emb_model} at {urlparse(ingested_settings.ollama_emb).netloc}",
        f"stored {documents} documents, {chunks} chunks · corpus digest {multi_turn_dataset.meta.corpus_digest[:12]} · multi-turn dataset sha256 {sha256[:12]}",
        RunSettingsBuilder.describe(retrieval_service, rerank_model),
        f"query rewriting · {ingested_settings.ollama_llm_model} at temperature 0 · last {query_rewriter.history_turns} turns",
    ]
    with capsys.disabled():
        sys.stdout.write("\n" + MultiTurnReporter.render(report, header))
    for name, arm in (("control", report.control), ("technique", report.technique)):
        record_property(f"{name}_recall_at_{report.k}", arm.recall)
        record_property(f"{name}_mrr_at_{report.k}", arm.mrr)
        record_property(f"{name}_precision_at_{report.k}", arm.precision)
