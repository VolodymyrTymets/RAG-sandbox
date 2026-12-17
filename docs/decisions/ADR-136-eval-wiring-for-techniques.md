# ADR-136 — The eval builds its search from the settings and records the technique, with files that keep their bytes

- **Date:** 2026-12-17
- **Status:** accepted; completes the follow-ups of ADR-134 and ADR-135
- **Deciders:** maintainer (wiring only; no eval run for a technique in this ticket)
- **Ticket:** RAG-6.2.a

## Context
Hybrid search (ADR-134) and reranking (ADR-135) are switchable, but both eval modules built `RetrievalService` with its defaults, so `RETRIEVAL_MODE=hybrid` or `RETRIEVAL_RERANK=true` would still have measured `vector`. And `RunSettings` had no field for either, so `scores.json` could not tell such a run from run 0. A run that measured the baseline under a technique's name is worse than no run (P2).

## Decision
- **One builder:** `RetrievalService.from_settings(settings, session_factory, embeddings, reranker)` turns the retrieval settings into a service; `get_retrieval_service` and the eval fixture `retrieval_service` (`tests/eval/conftest.py`) both call it. It raises when `RETRIEVAL_RERANK` and the reranker disagree, so a run cannot quietly measure without the reranker it records.
- **Recorded from the service, not from `Settings`:** `RunSettingsBuilder` (`tests/utils/eval/run_settings.py`) reads mode, `rrf_k`, `candidates`, the reranker and its pool from the service object. A second copy of the settings is how a run could say `vector` and measure `hybrid`.
- **Six new `RunSettings` fields** with run 0's values as defaults: `retrieval_mode` (`vector`), `rrf_k`, `candidates`, `rerank` (false), `rerank_candidates`, `rerank_model`. A value that does not apply (`candidates` in vector mode, the rerank fields without reranking) is refused by the schema and left out by the builder, so two vector runs never differ because of an irrelevant setting. `rerank_model` is a file name; a path is refused (the repo is public).
- **Files keep their bytes:** `RunSettings` leaves these keys out of its JSON form while they hold their default (a wrap serializer, JSON mode only; the Python `model_dump` that `ScoreRegression._changes` compares keeps every key). `scores.json` and `baseline.json` render byte-for-byte as committed (unit tests on the real files); `schema_version` stays 1.
- **Preflight:** with `RETRIEVAL_RERANK=true` the eval asks `GET /v1/models` of the reranker server before the ingestion and fails naming the host when it is down or runs another file than `bge-reranker-v2-m3-Q8_0.gguf`. The `/rerank` reply and `/props` hold the full path of the file, `/v1/models` a bare name.
- **How a technique run is committed:** its `RunSettings` differ from run 0's, so `ScoreRegression` calls it not comparable unless the run carries `EVAL_NEW_BASELINE="why"`; that starts a new series, which run 0's floor does not hold. Compare the technique by hand with the previous best (run 0 for the first, the best so far for the next), by more than run 0's spread: a technique stays only if it beats the previous best, and each run changes one thing relative to it (P2). So hybrid is run alone first; reranking is then run on top of the winner, not together with it. The result is kept in the table "What really works" of `docs/EVALUATION.md`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Keep two builders (app and eval) and test them equal | the drift is the bug; one function removes it |
| Write the new keys into every entry | rewrites run 0's history and `baseline.json` (P2) |
| Take the recorded values from `Settings` | a second copy of the truth |
| A `RERANK_MODEL` setting | a config change this ticket rules out; the server says which file it runs |

## Consequences
- Positive: the next PRs can run each technique once and label it; no number, default or frozen setting changed.
- Accepted cost: `RetrievalService` imports `Settings`; the eval needs the host `llama-server` for a reranked run.
- Follow-ups: the eval run per technique, each with `EVAL_NEW_BASELINE` and a row in `docs/EVALUATION.md`.

## Revisit when
A third technique adds settings that change what a run measures, or `RunSettings` needs a field with no run-0 default.
