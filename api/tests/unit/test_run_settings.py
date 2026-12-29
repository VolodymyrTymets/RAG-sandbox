"""RunSettings: the settings of the techniques, and which of them reach a file. Tasks: RAG-6.2.a (ADR-136), RAG-6.3 (ADR-137)."""

import json
from typing import Any

import pytest
from utils.eval.scores import SETTINGS

from app.schemas.eval.score_history import CONDITION_KEYS, TECHNIQUE_KEYS, RunSettings

HYBRID = {"retrieval_mode": "hybrid", "rrf_k": 60, "candidates": 20}
RERANKED = {
    "rerank": True,
    "rerank_candidates": 20,
    "rerank_model": "bge-reranker-v2-m3-Q8_0.gguf",
}
MULTI_QUERY = {"multi_query": True, "multi_query_variants": 3}
HYDE = {"hyde": True}
SELF_QUERY = {"self_query": True}
MMR = {"mmr": True, "mmr_lambda": 0.5, "mmr_candidates": 20}
SMALL_TO_BIG = {
    "small_to_big": True,
    "child_chunk_size": 300,
    "child_chunk_overlap": 50,
}
CONTEXTUAL = {
    "contextual": True,
    "context_prompt": 1,
    "context_window": 40_000,
    "context_num_ctx": 16_384,
    "context_num_predict": 150,
}
CORRECTIVE = {"corrective": True, "corrective_max_retries": 2}
GRAPH = {
    "graph": True,
    "graph_prompt": 1,
    "graph_depth": 1,
    "graph_max_entity_chunks": 60,
    "graph_num_predict": 350,
    "graph_failed_chunks": 0,
}


def with_(**changes: object) -> RunSettings:
    return RunSettings.model_validate({**SETTINGS.model_dump(), **changes})


def test_settings_without_a_technique_have_run_0s_values() -> None:
    technique = {name: SETTINGS.model_dump()[name] for name in TECHNIQUE_KEYS}

    assert technique == {
        "retrieval_mode": "vector",
        "rrf_k": None,
        "candidates": None,
        "rerank": False,
        "rerank_candidates": None,
        "rerank_model": None,
        "multi_query": False,
        "multi_query_variants": None,
        "hyde": False,
        "self_query": False,
        "mmr": False,
        "mmr_lambda": None,
        "mmr_candidates": None,
        "small_to_big": False,
        "child_chunk_size": None,
        "child_chunk_overlap": None,
        "contextual": False,
        "context_prompt": None,
        "context_window": None,
        "context_num_ctx": None,
        "context_num_predict": None,
        "corrective": False,
        "corrective_max_retries": None,
        "graph": False,
        "graph_prompt": None,
        "graph_depth": None,
        "graph_max_entity_chunks": None,
        "graph_num_predict": None,
        "graph_failed_chunks": None,
    }


def test_the_json_of_a_run_without_a_technique_has_none_of_the_new_keys() -> None:
    assert set(TECHNIQUE_KEYS) & set(SETTINGS.model_dump(mode="json")) == set()


def test_the_python_form_keeps_every_key_so_runs_are_compared_by_name() -> None:
    assert set(TECHNIQUE_KEYS) <= set(SETTINGS.model_dump())


@pytest.mark.parametrize(
    ("changes", "keys"),
    [
        (HYBRID, {"retrieval_mode", "rrf_k", "candidates"}),
        (RERANKED, {"rerank", "rerank_candidates", "rerank_model"}),
        (MULTI_QUERY, {"multi_query", "multi_query_variants"}),
        (HYDE, {"hyde"}),
        (SELF_QUERY, {"self_query"}),
        (MMR, {"mmr", "mmr_lambda", "mmr_candidates"}),
        (SMALL_TO_BIG, set(SMALL_TO_BIG)),
        (CONTEXTUAL, set(CONTEXTUAL)),
        (CORRECTIVE, set(CORRECTIVE)),
        (GRAPH, set(GRAPH)),
        (
            {**HYBRID, **RERANKED},
            set(TECHNIQUE_KEYS)
            - set(MULTI_QUERY)
            - set(HYDE)
            - set(SELF_QUERY)
            - set(MMR)
            - set(SMALL_TO_BIG)
            - set(CONTEXTUAL)
            - set(CORRECTIVE)
            - set(GRAPH),
        ),
        (
            {**HYBRID, **RERANKED, **MULTI_QUERY},
            set(TECHNIQUE_KEYS)
            - set(HYDE)
            - set(SELF_QUERY)
            - set(MMR)
            - set(SMALL_TO_BIG)
            - set(CONTEXTUAL)
            - set(CORRECTIVE)
            - set(GRAPH),
        ),
    ],
    ids=[
        "hybrid",
        "reranked",
        "multi-query",
        "hyde",
        "self-query",
        "mmr",
        "small-to-big",
        "contextual",
        "corrective",
        "graph",
        "hybrid and reranked",
        "all three",
    ],
)
def test_a_technique_run_writes_its_keys_and_loads_back_equal(
    changes: dict[str, Any], keys: set[str]
) -> None:
    settings = with_(**changes)

    written = settings.model_dump(mode="json")

    assert keys <= set(written)
    assert RunSettings.model_validate_json(json.dumps(written)) == settings


def test_a_file_without_the_keys_loads_as_run_0s_settings() -> None:
    text = json.dumps(SETTINGS.model_dump(mode="json"))

    assert RunSettings.model_validate_json(text) == SETTINGS


@pytest.mark.parametrize(
    "changes",
    [
        {"candidates": 20},
        {"rrf_k": 60},
        {"rerank_candidates": 20},
        {"rerank_model": "bge-reranker-v2-m3-Q8_0.gguf"},
    ],
    ids=["candidates", "rrf_k", "rerank_candidates", "rerank_model"],
)
def test_a_value_that_does_not_apply_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="does not apply"):
        with_(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"retrieval_mode": "hybrid", "rrf_k": 60},
        {"retrieval_mode": "hybrid", "candidates": 20},
        {"rerank": True, "rerank_candidates": 20},
        {"rerank": True, "rerank_model": "m.gguf"},
    ],
    ids=["no-candidates", "no-rrf_k", "no-model", "no-pool"],
)
def test_a_technique_without_its_values_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="is required"):
        with_(**changes)


@pytest.mark.parametrize(
    "model", ["/home/me/models/m.gguf", "C:\\models\\m.gguf", "models/m.gguf"]
)
def test_a_model_with_a_path_is_refused_because_the_file_is_public(model: str) -> None:
    with pytest.raises(ValueError, match="not a path"):
        with_(**{**RERANKED, "rerank_model": model})


def test_an_unknown_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="retrieval_mode"):
        with_(retrieval_mode="bm25")


def test_a_dump_that_already_dropped_a_key_does_not_break_the_serializer() -> None:
    # `exclude_none` removes the None keys before the wrap serializer sees them: it must not try to delete them again.
    text = SETTINGS.model_dump_json(exclude_none=True)

    assert "rrf_k" not in text


def test_a_variant_count_without_multi_query_is_refused() -> None:
    with pytest.raises(ValueError, match="multi_query_variants does not apply"):
        with_(multi_query_variants=3)


def test_multi_query_without_a_variant_count_is_refused_not_guessed() -> None:
    with pytest.raises(ValueError, match="multi_query_variants is required"):
        with_(multi_query=True)


@pytest.mark.parametrize("count", [0, 6])
def test_a_variant_count_outside_one_to_five_is_refused(count: int) -> None:
    with pytest.raises(ValueError, match="multi_query_variants"):
        with_(multi_query=True, multi_query_variants=count)


def test_a_run_with_both_query_planning_techniques_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot both be on"):
        with_(**MULTI_QUERY, **HYDE)


@pytest.mark.parametrize("other", [MULTI_QUERY, HYDE], ids=["multi-query", "hyde"])
def test_a_run_with_self_query_and_another_planning_is_refused(
    other: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match="cannot both be on"):
        with_(**SELF_QUERY, **other)


@pytest.mark.parametrize("missing", ["mmr_lambda", "mmr_candidates"])
def test_an_mmr_run_without_one_of_its_settings_is_refused(missing: str) -> None:
    with pytest.raises(ValueError, match=f"{missing} is required"):
        with_(**{**MMR, missing: None})


@pytest.mark.parametrize("name", ["mmr_lambda", "mmr_candidates"])
def test_an_mmr_setting_on_a_run_without_mmr_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match=f"{name} does not apply"):
        with_(**{name: MMR[name]})


def test_a_run_with_mmr_and_reranking_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot both be on"):
        with_(**MMR, **RERANKED)


@pytest.mark.parametrize(
    "missing",
    ["context_prompt", "context_window", "context_num_ctx", "context_num_predict"],
)
def test_a_contextual_run_without_one_of_its_settings_is_refused(missing: str) -> None:
    with pytest.raises(ValueError, match=f"{missing} is required"):
        with_(**{**CONTEXTUAL, missing: None})


def test_a_run_with_contextual_and_small_to_big_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot both be on"):
        with_(**CONTEXTUAL, **SMALL_TO_BIG)


def test_a_run_at_run_0s_context_leaves_num_ctx_out_of_the_file() -> None:
    # RAG-6.12: the committed `scores.json` and `baseline.json` keep their bytes, and a file without the key is run 0's 4096.
    assert SETTINGS.num_ctx == 4096
    assert set(CONDITION_KEYS) & set(SETTINGS.model_dump(mode="json")) == set()
    assert set(CONDITION_KEYS) <= set(SETTINGS.model_dump())


def test_a_run_at_another_context_writes_it_and_loads_back_equal() -> None:
    settings = with_(num_ctx=8192)

    written = settings.model_dump(mode="json")

    assert written["num_ctx"] == 8192
    assert RunSettings.model_validate_json(json.dumps(written)) == settings
    assert settings != SETTINGS


def test_a_context_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="num_ctx"):
        with_(num_ctx=0)


def test_a_run_with_no_reworded_prompt_writes_no_prompts() -> None:
    # RAG-7.5 (ADR-154): run 0's wording is version 1, so the committed files keep their bytes.
    assert SETTINGS.prompts == {}
    assert "prompts" not in SETTINGS.model_dump(mode="json")


def test_a_reworded_prompt_is_written_and_loads_back_equal() -> None:
    settings = with_(prompts={"chat-answer-rules": 2})

    written = settings.model_dump(mode="json")

    assert written["prompts"] == {"chat-answer-rules": 2}
    assert RunSettings.model_validate_json(json.dumps(written)) == settings
    assert settings != SETTINGS


@pytest.mark.parametrize("version", [0, 1])
def test_a_prompt_at_version_1_or_below_is_refused(version: int) -> None:
    # Version 1 is run 0's wording: written, it would make a run look different from one that is not.
    with pytest.raises(ValueError, match="prompts"):
        with_(prompts={"chat-answer-rules": version})


def test_a_prompt_a_run_does_not_record_is_refused() -> None:
    with pytest.raises(ValueError, match="query-rewrite is not a prompt a run records"):
        with_(prompts={"query-rewrite": 2})


@pytest.mark.parametrize(
    ("name", "technique"),
    [
        ("chunk-grader", CORRECTIVE),
        ("query-reformulator", CORRECTIVE),
        ("question-entities", GRAPH),
        ("hyde-passage", HYDE),
        ("multi-query", MULTI_QUERY),
        ("self-query-section", SELF_QUERY),
    ],
)
def test_a_prompt_of_a_technique_needs_the_technique_on(
    name: str, technique: dict[str, object]
) -> None:
    with pytest.raises(ValueError, match=f"{name} does not apply to this run"):
        with_(prompts={name: 2})

    assert with_(prompts={name: 2}, **technique).prompts == {name: 2}


@pytest.mark.parametrize(
    "name", ["chat-answer-rules", "chat-answer-context", "chat-answer-chunk"]
)
def test_the_answer_prompts_apply_to_every_run(name: str) -> None:
    assert with_(prompts={name: 3}).prompts == {name: 3}
