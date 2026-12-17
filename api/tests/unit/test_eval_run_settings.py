"""RunSettingsBuilder: the settings of a run come from the service the eval built, not from a second copy (RAG-6.2.a, ADR-136)."""

from typing import Any, cast

import pytest
from utils.eval.run_settings import RunSettingsBuilder
from utils.eval.scores import SETTINGS
from utils.rerank import FakeReranker

from app.config import Settings
from app.services.chat.retrieval import RetrievalService

MODEL = "bge-reranker-v2-m3-Q8_0.gguf"


def service(**kwargs: Any) -> RetrievalService:
    return RetrievalService(cast(Any, object()), cast(Any, object()), 1024, **kwargs)


def build(retrieval: RetrievalService, model: str | None = None) -> Any:
    return RunSettingsBuilder.build(
        Settings(
            chunk_size=SETTINGS.chunk_size,
            chunk_overlap=SETTINGS.chunk_overlap,
            ollama_emb_model=SETTINGS.embedding_model,
            ollama_llm_model=SETTINGS.chat_model,
            retrieval_top_k=SETTINGS.top_k,
            retrieval_max_distance=SETTINGS.max_distance,
        ),
        retrieval,
        k=SETTINGS.k,
        stored_chunks=SETTINGS.stored_chunks,
        corpus_digest=SETTINGS.corpus_digest,
        ragas_version=SETTINGS.ragas_version,
        rerank_model=model,
    )


def test_the_baseline_service_gives_the_settings_of_run_0() -> None:
    assert build(service()).model_dump() == {
        **SETTINGS.model_dump(),
        "judge_model": SETTINGS.chat_model,
    }


def test_a_hybrid_service_is_recorded_with_its_fusion_settings() -> None:
    settings = build(service(mode="hybrid", rrf_k=30, candidates=40))

    assert (settings.retrieval_mode, settings.rrf_k, settings.candidates) == (
        "hybrid",
        30,
        40,
    )


def test_a_reranking_service_is_recorded_with_its_pool_and_model_file() -> None:
    settings = build(
        service(reranker=FakeReranker(), rerank_candidates=15),
        f"/Users/someone/{MODEL}",
    )

    assert (settings.rerank, settings.rerank_candidates, settings.rerank_model) == (
        True,
        15,
        MODEL,
    )


def test_a_stray_candidates_value_in_vector_mode_is_not_recorded() -> None:
    # The fusion settings do nothing in vector mode: two vector runs must stay comparable.
    assert build(service(candidates=99, rrf_k=7)) == build(service())


def test_a_stray_pool_without_a_reranker_is_not_recorded() -> None:
    assert build(service(rerank_candidates=99)) == build(service())


def test_a_reranker_without_a_model_name_is_refused_not_guessed() -> None:
    with pytest.raises(ValueError, match="rerank_model is required"):
        build(service(reranker=FakeReranker()), None)


def test_the_header_line_says_what_the_search_was() -> None:
    assert (
        RunSettingsBuilder.describe(service(), None) == "retrieval vector · no reranker"
    )
    assert (
        RunSettingsBuilder.describe(
            service(mode="hybrid", reranker=FakeReranker(), rerank_candidates=20), MODEL
        )
        == f"retrieval hybrid · rrf_k=60 candidates=20 · reranked by {MODEL} over a pool of 20"
    )
