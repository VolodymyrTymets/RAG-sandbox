"""RunSettingsBuilder: the settings of a run come from the service the eval built, not from a second copy (RAG-6.2.a, ADR-136)."""

import dataclasses
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from utils.documents import FakeEmbeddings
from utils.eval.run_settings import RunSettingsBuilder
from utils.eval.scores import SETTINGS
from utils.hypothetical_passage import FakePassageGenerator
from utils.prompt_literals import PromptLiterals
from utils.query_expander import FakeQueryExpander
from utils.rerank import FakeReranker
from utils.section_extractor import FakeSectionExtractor

from app.config import Settings
from app.schemas.eval.score_history import RunSettings
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.graph_rag.reader import GRAPH_MAX_ENTITY_CHUNKS
from app.services.retrievals.service import RetrievalService
from app.services.retrievals.strategies import RankedId

MODEL = "bge-reranker-v2-m3-Q8_0.gguf"


def service(**kwargs: Any) -> RetrievalService:
    # Nothing here searches: a session factory with no engine and a fixed-vector embeddings fake are enough.
    return RetrievalService(async_sessionmaker(), FakeEmbeddings([0.0]), 1024, **kwargs)


def build(
    retrieval: RetrievalService,
    model: str | None = None,
    **overrides: Any,
) -> RunSettings:
    return RunSettingsBuilder.build(
        Settings(
            **overrides,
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


def test_a_run_records_the_context_its_chat_model_calls_were_given() -> None:
    # RAG-6.12: at run 0's 4096 the file is unchanged; at another value the run is another series (P2).
    assert build(service(), chat_num_ctx=8192).num_ctx == 8192
    assert build(service()).num_ctx == 4096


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


def test_the_header_line_names_the_corrective_loop_while_it_is_on() -> None:
    assert (
        RunSettingsBuilder.describe(service(), None, 2)
        == "retrieval vector · no reranker · corrective (max 2 retries)"
    )


def test_the_header_line_is_unchanged_while_the_loop_is_off() -> None:
    assert RunSettingsBuilder.describe(
        service(), None, None
    ) == RunSettingsBuilder.describe(service(), None)


def test_the_retry_limit_is_given_to_the_header_while_the_loop_is_on() -> None:
    assert (
        RunSettingsBuilder.corrective_retries(
            Settings(chat_corrective=True, chat_corrective_max_retries=3)
        )
        == 3
    )


def test_no_retry_limit_is_given_to_the_header_while_the_loop_is_off() -> None:
    assert (
        RunSettingsBuilder.corrective_retries(Settings(chat_corrective=False)) is None
    )


def test_the_header_line_of_the_baseline_says_no_reranker() -> None:
    assert (
        RunSettingsBuilder.describe(service(), None) == "retrieval vector · no reranker"
    )


def test_the_header_line_keeps_the_fusion_and_the_pool_settings_apart() -> None:
    line = RunSettingsBuilder.describe(
        service(
            mode="hybrid",
            rrf_k=30,
            candidates=40,
            reranker=FakeReranker(),
            rerank_candidates=15,
        ),
        MODEL,
    )

    assert line == (
        f"retrieval hybrid · rrf_k=30 candidates=40 · reranked by {MODEL} over a pool of 15"
    )


def test_a_multi_query_service_is_recorded_with_its_variant_count() -> None:
    settings = build(service(query_expander=FakeQueryExpander(["a", "b", "c"])))

    assert (settings.multi_query, settings.multi_query_variants) == (True, 3)


def test_a_service_without_an_expander_is_recorded_as_run_0_is() -> None:
    settings = build(service())

    assert (settings.multi_query, settings.multi_query_variants) == (False, None)


def test_the_header_line_names_multi_query_only_when_it_is_on() -> None:
    line = RunSettingsBuilder.describe(
        service(query_expander=FakeQueryExpander(["a", "b"])), None
    )

    assert line == "retrieval vector · no reranker · multi-query of 2 variants"


def test_a_hyde_service_is_recorded_as_hyde_and_named_in_the_header() -> None:
    hyde = service(passage_generator=FakePassageGenerator("a passage"))

    assert build(hyde).hyde is True
    assert RunSettingsBuilder.describe(hyde, None) == (
        "retrieval vector · no reranker · HyDE"
    )


def test_a_service_without_hyde_is_recorded_as_run_0_is() -> None:
    assert build(service()).hyde is False


def test_a_self_query_service_is_recorded_and_named_in_the_header() -> None:
    self_query = service(section_extractor=FakeSectionExtractor())

    assert build(self_query).self_query is True
    assert RunSettingsBuilder.describe(self_query, None) == (
        "retrieval vector · no reranker · self-query"
    )


def test_a_service_without_self_query_is_recorded_as_run_0_is() -> None:
    assert build(service()).self_query is False


def test_an_mmr_service_is_recorded_with_its_lambda_and_pool() -> None:
    mmr = service(mmr_lambda=0.5, mmr_candidates=30)
    settings = build(mmr)

    assert (settings.mmr, settings.mmr_lambda, settings.mmr_candidates) == (
        True,
        0.5,
        30,
    )
    assert RunSettingsBuilder.describe(mmr, None) == (
        "retrieval vector · no reranker · MMR lambda=0.5 with 30 candidates"
    )


def test_a_service_without_mmr_is_recorded_as_run_0_is() -> None:
    assert build(service()).mmr is False


def test_a_small_to_big_service_is_recorded_with_how_the_children_were_cut() -> None:
    small = service(small_to_big=True)
    settings = build(small)

    assert (
        settings.small_to_big,
        settings.child_chunk_size,
        settings.child_chunk_overlap,
    ) == (True, 300, 50)
    assert RunSettingsBuilder.describe(small, None) == (
        "retrieval vector · no reranker · small-to-big"
    )


def test_a_service_without_small_to_big_leaves_its_keys_out_of_the_file() -> None:
    written = build(service()).model_dump(mode="json")

    assert not {"small_to_big", "child_chunk_size", "child_chunk_overlap"} & set(
        written
    )


def test_a_contextual_service_is_recorded_with_how_the_contexts_were_written() -> None:
    contextual = service(contextual=True)
    settings = build(contextual)

    assert (
        settings.contextual,
        settings.context_prompt,
        settings.context_window,
        settings.context_num_ctx,
        settings.context_num_predict,
    ) == (True, 1, 40_000, 16_384, 150)
    assert RunSettingsBuilder.describe(contextual, None) == (
        "retrieval vector · no reranker · contextual (prompt 1)"
    )


def test_a_service_without_contextual_leaves_its_keys_out_of_the_file() -> None:
    written = build(service()).model_dump(mode="json")

    assert not [name for name in written if name.startswith("context")]


def test_a_corrective_run_is_recorded_with_its_retry_limit() -> None:
    settings = build(service(), chat_corrective=True, chat_corrective_max_retries=3)

    assert (settings.corrective, settings.corrective_max_retries) == (True, 3)


def test_a_run_without_the_corrective_loop_leaves_its_keys_out_of_the_file() -> None:
    written = build(service()).model_dump(mode="json")

    assert not [name for name in written if name.startswith("corrective")]


def test_a_retry_limit_without_the_loop_is_refused() -> None:
    with pytest.raises(ValueError, match="corrective_max_retries does not apply"):
        RunSettings.model_validate(
            {**build(service()).model_dump(), "corrective_max_retries": 2}
        )


# RAG-6.11 (ADR-149): the graph.
def graph_service() -> RetrievalService:
    return service(graph_rag=GraphRag(FakeQuestionEntities(), FakeGraphReader()))


class FakeQuestionEntities:
    async def extract(self, question: str) -> list[str]:
        return []


class FakeGraphReader:
    async def read(self, entities: Sequence[str]) -> list[RankedId]:
        return []


def test_a_graph_run_is_recorded_with_how_the_graph_was_extracted_and_read() -> None:
    graph = graph_service()
    settings = RunSettingsBuilder.build(
        Settings(
            chunk_size=SETTINGS.chunk_size,
            chunk_overlap=SETTINGS.chunk_overlap,
            ollama_emb_model=SETTINGS.embedding_model,
            ollama_llm_model=SETTINGS.chat_model,
            retrieval_top_k=SETTINGS.top_k,
            retrieval_max_distance=SETTINGS.max_distance,
        ),
        graph,
        k=SETTINGS.k,
        stored_chunks=SETTINGS.stored_chunks,
        corpus_digest=SETTINGS.corpus_digest,
        ragas_version=SETTINGS.ragas_version,
        rerank_model=None,
        graph_failed_chunks=3,
    )

    assert (
        settings.graph,
        settings.graph_prompt,
        settings.graph_depth,
        settings.graph_max_entity_chunks,
        settings.graph_num_predict,
        settings.graph_failed_chunks,
    ) == (True, 1, 1, GRAPH_MAX_ENTITY_CHUNKS, 350, 3)
    assert RunSettingsBuilder.describe(graph, None) == (
        "retrieval vector · no reranker · graph (prompt 1)"
    )


def test_a_graph_run_with_no_failed_chunks_still_says_zero() -> None:
    settings = RunSettings.model_validate(
        {
            **build(service()).model_dump(),
            "graph": True,
            "graph_prompt": 1,
            "graph_depth": 1,
            "graph_max_entity_chunks": 60,
            "graph_num_predict": 350,
            "graph_failed_chunks": 0,
        }
    )

    assert settings.model_dump(mode="json")["graph_failed_chunks"] == 0


def test_a_graph_run_without_the_failed_count_is_refused_not_guessed() -> None:
    with pytest.raises(ValueError, match="graph_failed_chunks is required"):
        build(graph_service())


def test_a_run_without_the_graph_leaves_its_keys_out_of_the_file() -> None:
    written = build(service()).model_dump(mode="json")

    assert not [name for name in written if name.startswith("graph")]


def test_a_graph_value_without_the_graph_is_refused() -> None:
    with pytest.raises(ValueError, match="graph_depth does not apply"):
        RunSettings.model_validate({**build(service()).model_dump(), "graph_depth": 1})


def test_the_graph_and_another_query_planning_cannot_both_be_on_in_one_run() -> None:
    with pytest.raises(ValueError, match="cannot both be on"):
        RunSettings.model_validate(
            {
                **build(service()).model_dump(),
                "graph": True,
                "graph_prompt": 1,
                "graph_depth": 1,
                "graph_max_entity_chunks": 60,
                "graph_num_predict": 350,
                "graph_failed_chunks": 0,
                "self_query": True,
            }
        )


def reworded(monkeypatch: pytest.MonkeyPatch, versions: dict[str, int]) -> None:
    """The prompts of `app/prompt/` with the given names at another version, as after a rewording."""
    prompts = [
        dataclasses.replace(prompt, version=versions.get(prompt.name, prompt.version))
        for prompt in PromptLiterals.prompts()
    ]
    monkeypatch.setattr(PromptLiterals, "prompts", staticmethod(lambda: prompts))


def test_the_baseline_prompts_are_not_recorded() -> None:
    # RAG-7.5 (ADR-154): every prompt is at version 1, run 0's wording.
    assert build(service()).prompts == {}


def test_a_reworded_answer_prompt_is_recorded_whatever_the_technique(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reworded(monkeypatch, {"chat-answer-rules": 2, "chat-answer-chunk": 3})

    assert build(service()).prompts == {"chat-answer-chunk": 3, "chat-answer-rules": 2}


def test_a_reworded_prompt_of_a_technique_that_is_off_is_not_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reworded(monkeypatch, {"chunk-grader": 2, "hyde-passage": 2})

    assert build(service()).prompts == {}


def test_a_reworded_prompt_of_a_technique_that_is_on_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reworded(monkeypatch, {"chunk-grader": 2, "hyde-passage": 2})

    settings = build(
        service(passage_generator=FakePassageGenerator()), chat_corrective=True
    )

    assert settings.prompts == {"chunk-grader": 2, "hyde-passage": 2}


def test_a_prompt_the_eval_never_reaches_is_not_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reworded(monkeypatch, {"query-rewrite": 2, "summary-instructions": 2})

    assert build(service()).prompts == {}
