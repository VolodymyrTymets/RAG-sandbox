"""The history of eval runs, `eval/scores.json`: the six scores of each full run and the settings they were measured under. Tasks: RAG-5.4.a (ADR-131), RAG-6.2.a (ADR-136).

The module does no file I/O (`services/eval/score_history_file.py` reads and writes the file) and imports nothing from `services/`.
"""

from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

SCHEMA_VERSION: Literal[1] = 1
# The report prints four decimals; storing more would show differences nobody can see in a run.
DECIMALS = 4
# The room rounding may take between a stored mean and the mean of the stored scores.
MEAN_ROUNDING = 0.0001


def _rounded(value: float) -> float:
    return round(value, DECIMALS)


Score = Annotated[
    float, Field(ge=0, le=1, allow_inf_nan=False), AfterValidator(_rounded)
]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _Strict(BaseModel):
    # An unknown key is a typo in a hand edit, not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


# The settings of the techniques of Phase 6 (ADR-134, ADR-135, ADR-137, ADR-142, ADR-143, ADR-144, ADR-145, ADR-146, ADR-149). A key that holds the value run 0 had is left out of the JSON,
# so the committed `scores.json` and `baseline.json` keep their bytes and a run without a technique looks like run 0 (ADR-136).
TECHNIQUE_KEYS = (
    "retrieval_mode",
    "rrf_k",
    "candidates",
    "rerank",
    "rerank_candidates",
    "rerank_model",
    "multi_query",
    "multi_query_variants",
    "hyde",
    "self_query",
    "mmr",
    "mmr_lambda",
    "mmr_candidates",
    "small_to_big",
    "child_chunk_size",
    "child_chunk_overlap",
    "contextual",
    "context_prompt",
    "context_window",
    "context_num_ctx",
    "context_num_predict",
    "corrective",
    "corrective_max_retries",
    "graph",
    "graph_prompt",
    "graph_depth",
    "graph_max_entity_chunks",
    "graph_num_predict",
    "graph_failed_chunks",
)
# Conditions of the run that are not a technique but still make two runs comparable: left out of the JSON at run 0's value in the same way.
# RAG-6.12 (ADR-150): the context the chat model was given. Ollama's default, 4096, is what run 0 had.
# RAG-7.5 (ADR-154): the prompts of the run that are not at version 1, which is run 0's wording; none is the default.
CONDITION_KEYS = ("num_ctx", "prompts")
# RAG-7.5 (ADR-154): the prompts a full run can use, each with the setting of the run that makes it use it (None: every run). Only these are
# recorded. The rewrite, summary and memory prompts are not: the eval's `ChatAnswerer` never reaches them. The context and entity prompts are
# recorded as `context_prompt` and `graph_prompt`, which stay as they were.
PROMPT_SETTING: dict[str, str | None] = {
    "chat-answer-rules": None,
    "chat-answer-context": None,
    "chat-answer-chunk": None,
    "chunk-grader": "corrective",
    "query-reformulator": "corrective",
    "question-entities": "graph",
    "hyde-passage": "hyde",
    "multi-query": "multi_query",
    "self-query-section": "self_query",
}


class RunSettings(_Strict):
    """What makes two runs comparable (P2): another value of any of these is another measurement."""

    chunk_size: int
    chunk_overlap: int
    stored_chunks: int
    corpus_digest: Digest
    embedding_model: Text
    chat_model: Text
    judge_model: Text
    top_k: int
    max_distance: float
    k: int
    ragas_version: Text
    # RAG-6.1 (ADR-134): `rrf_k` and `candidates` belong to `hybrid` and are None in `vector` mode.
    retrieval_mode: Literal["vector", "hybrid"] = "vector"
    rrf_k: Annotated[int, Field(ge=1)] | None = None
    candidates: Annotated[int, Field(ge=1)] | None = None
    # RAG-6.2 (ADR-135): the pool and the model file belong to reranking and are None without it.
    rerank: bool = False
    rerank_candidates: Annotated[int, Field(ge=1)] | None = None
    # A file name, never a path: `scores.json` is public.
    rerank_model: Text | None = None
    # RAG-6.3 (ADR-137): the variant count belongs to multi-query and is None without it.
    multi_query: bool = False
    multi_query_variants: Annotated[int, Field(ge=1, le=5)] | None = None
    # RAG-6.5 (ADR-142): no settings of its own, the passage length is a constant of the code.
    hyde: bool = False
    # RAG-6.6 (ADR-143): no settings of its own.
    self_query: bool = False
    # RAG-6.7 (ADR-144): lambda and the pool belong to MMR and are None without it.
    mmr: bool = False
    mmr_lambda: Score | None = None
    mmr_candidates: Annotated[int, Field(ge=1)] | None = None
    # RAG-6.8 (ADR-145): how the child chunks of the run were cut; None without small-to-big.
    small_to_big: bool = False
    child_chunk_size: Annotated[int, Field(ge=1)] | None = None
    child_chunk_overlap: Annotated[int, Field(ge=0)] | None = None
    # RAG-6.9 (ADR-146): the prompt version, the window and the model limits the contexts of the run were written with.
    contextual: bool = False
    context_prompt: Annotated[int, Field(ge=1)] | None = None
    context_window: Annotated[int, Field(ge=1)] | None = None
    context_num_ctx: Annotated[int, Field(ge=1)] | None = None
    context_num_predict: Annotated[int, Field(ge=1)] | None = None
    # RAG-6.10 (ADR-148): the answers came through the corrective loop; the retry limit belongs to it and is None without it.
    corrective: bool = False
    corrective_max_retries: Annotated[int, Field(ge=1, le=3)] | None = None
    # RAG-6.11 (ADR-149): how the graph of the run was extracted and read; None without the graph. `graph_failed_chunks` counts the chunks the
    # extraction left out (0 is a value: the build had none), so a run with a hole in its graph says so.
    graph: bool = False
    graph_prompt: Annotated[int, Field(ge=1)] | None = None
    graph_depth: Annotated[int, Field(ge=1)] | None = None
    graph_max_entity_chunks: Annotated[int, Field(ge=1)] | None = None
    graph_num_predict: Annotated[int, Field(ge=1)] | None = None
    graph_failed_chunks: Annotated[int, Field(ge=0)] | None = None
    # RAG-6.12 (ADR-150): the `num_ctx` every chat-model call of the run was given. Run 0's value is the default, so it is left out of the JSON and a
    # run at another value is another series (P2).
    num_ctx: Annotated[int, Field(ge=1)] = 4096
    # RAG-7.5 (ADR-154): the version of each prompt the run used whose wording is not run 0's (version 1), by name. A prompt at version 1 is not
    # written, so run 0's files keep their bytes; a run with a reworded prompt is another series (P2).
    prompts: dict[Text, Annotated[int, Field(ge=2)]] = {}

    @model_validator(mode="after")
    def _only_what_applies_is_set(self) -> Self:
        # A value that does not apply would make two runs of the same measurement look different (P2): refused, not dropped, like an
        # unknown key. `RunSettingsBuilder` (tests/utils/eval) leaves such a value out.
        hybrid = {"rrf_k": self.rrf_k, "candidates": self.candidates}
        reranked = {
            "rerank_candidates": self.rerank_candidates,
            "rerank_model": self.rerank_model,
        }
        expanded = {"multi_query_variants": self.multi_query_variants}
        diverse = {
            "mmr_lambda": self.mmr_lambda,
            "mmr_candidates": self.mmr_candidates,
        }
        children = {
            "child_chunk_size": self.child_chunk_size,
            "child_chunk_overlap": self.child_chunk_overlap,
        }
        contexts = {
            "context_prompt": self.context_prompt,
            "context_window": self.context_window,
            "context_num_ctx": self.context_num_ctx,
            "context_num_predict": self.context_num_predict,
        }
        looped = {"corrective_max_retries": self.corrective_max_retries}
        graphed = {
            "graph_prompt": self.graph_prompt,
            "graph_depth": self.graph_depth,
            "graph_max_entity_chunks": self.graph_max_entity_chunks,
            "graph_num_predict": self.graph_num_predict,
            "graph_failed_chunks": self.graph_failed_chunks,
        }
        for applies, group in (
            (self.retrieval_mode == "hybrid", hybrid),
            (self.rerank, reranked),
            (self.multi_query, expanded),
            (self.mmr, diverse),
            (self.small_to_big, children),
            (self.contextual, contexts),
            (self.corrective, looped),
            (self.graph, graphed),
        ):
            for name, value in group.items():
                if applies and value is None:
                    raise ValueError(f"{name} is required for this run")
                if not applies and value is not None:
                    raise ValueError(f"{name} does not apply to this run")
        planning = {
            "multi_query": self.multi_query,
            "hyde": self.hyde,
            "self_query": self.self_query,
            "graph": self.graph,
        }
        on = [name for name, value in planning.items() if value]
        if len(on) > 1:
            raise ValueError(f"{' and '.join(on)} cannot both be on in one run")
        for name in self.prompts:
            if name not in PROMPT_SETTING:
                raise ValueError(f"{name} is not a prompt a run records")
            setting = PROMPT_SETTING[name]
            if setting is not None and not getattr(self, setting):
                raise ValueError(f"{name} does not apply to this run")
        if self.contextual and self.small_to_big:
            raise ValueError("contextual and small_to_big cannot both be on in one run")
        if self.mmr and self.rerank:
            raise ValueError("mmr and rerank cannot both be on in one run")
        if self.rerank_model is not None and (
            "/" in self.rerank_model or "\\" in self.rerank_model
        ):
            raise ValueError("rerank_model is a file name, not a path")
        return self

    @model_serializer(mode="wrap")
    def _leave_out_run_0_values(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        # Only the JSON form (the files): the Python form keeps every key, which `ScoreRegression._changes` compares by name.
        if info.mode == "json":
            for name in (*TECHNIQUE_KEYS, *CONDITION_KEYS):
                # `in`: a caller's `exclude_none` or `exclude` may have dropped the key already.
                if name in data and data[name] == type(self).model_fields[name].default:
                    del data[name]
        return data


class Scores(_Strict):
    recall_at_5: Score
    mrr_at_5: Score
    precision_at_5: Score
    faithfulness: Score
    answer_relevancy: Score
    context_precision: Score

    def mean(self) -> float:
        """The plain average of the six scores, the system's one number."""
        values = list(self.model_dump().values())
        return _rounded(sum(values) / len(values))


class ScoreEntry(_Strict):
    recorded_at: AwareDatetime
    # The commit the run was made on, with `-dirty` when the code under it had uncommitted changes.
    commit: Text
    dataset_sha256: Digest
    settings: RunSettings
    scores: Scores
    mean_score: Score
    answers_judged: Annotated[int, Field(ge=0)]
    answers_refused: Annotated[int, Field(ge=0)]
    # Why this entry starts a new series and is not compared with the one before; None for an ordinary run.
    new_baseline_reason: Text | None = None

    @model_validator(mode="after")
    def _mean_is_the_mean(self) -> Self:
        if abs(self.mean_score - self.scores.mean()) > MEAN_ROUNDING:
            raise ValueError("mean_score is not the average of the six scores")
        return self


class ScoreHistory(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    # Oldest first: the last one is the newest run.
    entries: list[ScoreEntry]
