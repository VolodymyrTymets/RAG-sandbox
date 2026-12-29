# Evaluation

> What we measure, how to run it, and the log of every run. Update the log in the same PR as any change that can move a score (rule E1, P2).

Goal 2 of `docs/BUSINESS_MODEL.md`: every technique is compared with the baseline, one change per run. Run 0, the frozen baseline, is below (RAG-5.6, ADR-133); the log of runs is further down.

## How to run
```
uv --directory api run --group eval pytest tests/eval -q
```
Needs Docker, Ollama on the host with `bge-m3` and `qwen3:8b`, the corpus folder (`./fetch-corpus.sh`), and the `eval` dependency group (`--group eval`: Ragas, which `uv sync`, CI and the images do not install, ADR-130). About 1 hour (1h02m46s and 58m59s measured): about 9 minutes for the retrieval part (the test starts its own pgvector database, ingests the 193 files, and asks the real search for the top 5 chunks of each question), then about 50 minutes for the answers (the real chat answers each of the 40 questions and a local judge scores each answer). It prints a line per phase and then the report; add `--junitxml=<file>` to get the scores as test properties. Details and failures: `docs/RUNBOOK.md` "Scoring retrieval"; decisions: ADR-127 (dataset), ADR-128 (metrics), ADR-129 (the `eval` test level).

### Is the last eval run worse than the one before?
`api/tests/unit/test_committed_scores.py` answers this: it compares the last entry of `api/eval/scores.json` with the one before it.

```bash
uv --directory api run pytest tests/unit/test_committed_scores.py
```

It only reads the saved scores, so it needs no Docker or Ollama, runs no new eval, and runs in CI. The rules are in `api/app/services/eval/score_regression.py` (tested on made-up entries by `test_score_regression.py`). The allowed drops: "Score history and the regression check" below; what to do on a failure: `docs/RUNBOOK.md` "Scoring retrieval".

## Input
`api/eval/golden_dataset.json`: 46 cases, 40 answerable and 6 not answerable, drafted by `qwen3:8b` and reviewed by hand (`reviewed: true`). An answerable case has one source: a file and one line of text (the excerpt). The 6 not-answerable cases are not searched. Corpus: the NestJS docs, 193 files, digest `74f4474ddc44…`. The test fails if the dataset is not reviewed or the corpus digest differs.

## Metrics in use (retrieval)
A retrieved chunk is **right** when it has the case's `source_path` and its text contains the excerpt (trailing spaces of each line trimmed). The search is read raw: `RETRIEVAL_MAX_DISTANCE` is not applied. k is 5, fixed in code.

| Metric | Definition | Range | Reads as |
|--------|------------|-------|----------|
| recall@5 | answerable cases with a right chunk in the top 5 / answerable cases | 0 to 1 | how often the source is found at all |
| MRR@5 | mean of 1 / rank of the first right chunk, 0 for a miss | 0 to 1 | how high the source ranks; 1 means always first |
| precision@5 | mean over cases of (right chunks among the 5 / 5) | 0 to about 0.2 | how much of the top 5 is the source; with one source per case it is recall@5 / 5 unless a neighbour holds the same excerpt too |

Precision@5 is reported beside the other two and does not replace them (ADR-128). While no case has two right chunks in its top 5, it carries no information that recall@5 does not.

## Metrics in use (answers, RAG-5.4, ADR-130)
The answers come from the real chat path (`RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE`, the baseline prompt, `qwen3:8b` at its default temperature) and are scored by Ragas with `qwen3:8b` at temperature 0 as judge and `bge-m3` for the embeddings, all local. The three means are over the answers that were judged.

| Metric | Reads as | Range |
|--------|----------|-------|
| faithfulness | how much of the answer the retrieved chunks support | 0 to 1 |
| answer relevancy | how well the answer fits the question | 0 to 1 |
| context precision (with the expected answer as reference) | whether the chunks the model was given are useful, with the useful ones ranked first scoring higher; the LLM-judged cousin of precision@5 | 0 to 1 |

An answerable question the chat refuses ("not found in the docs") is not judged: it is left out of the three means and counted and listed. A mark the judge could not give (an unparsable or cut-off reply, a NaN) is left out of that metric's mean and counted, never 0; a dead host stops the run. Judged and refused counts are always printed beside the means.

## Metrics planned, not built
| Metric | Task | Notes |
|--------|------|-------|
| share of not-answerable questions the chat refuses | not planned | different measure (P3); proposed as its own ticket |

## Latency (RAG-5.5, ADR-132)
Read by hand from the local Langfuse (`docs/RUNBOOK.md` "Tracing the chat with Langfuse"): p95 of the `chat` traces, the whole request from retrieval to the last token. The eval run is not traced. Run 0 has no latency figure (ADR-133): it would need the tracing stack and hand-asked questions on a stated machine state. Latency is comparable only between runs made the same way. A check on 2026-12-16 over 20 hand-asked questions gave p50 14.5 s and p95 26.3 s (computed from the traces, Langfuse running, machine swapping): not a baseline.

## Short-term memory (RAG-6.12, ADR-150)
Not measured against run 0, as the ticket says: the memory feeds the query rewrite only, and the rewrite is off in every full run. The eval answers each question as a single turn through the conversation graph without a checkpointer, at `num_ctx` 4096 (run 0's value, left out of `scores.json` while it is 4096), so the golden-dataset scores are unchanged by it. Answer quality with a summary is "Not verified".

## Long-term memory (RAG-6.13, ADR-151)
Not measured against run 0, as the ticket says: memories feed the query rewrite only, the rewrite is off in every full run, and the eval's `ChatAnswerer` runs with no account, so it does no recall and the golden-dataset scores are unchanged by it. What was measured is the extractor, by hand, on 15 dialogs (`docs/features/RAG-6.13/verification.md`, ADR-151). Answer quality with memories is "Not verified".

## Settings that make runs comparable
Printed at the top of each report: k, `CHUNK_SIZE`/`CHUNK_OVERLAP`, embedding model and address, stored documents and chunks, corpus digest. The retrieval line of the header and `scores.json` also say the technique: `retrieval vector · no reranker`, or the hybrid fusion settings and the reranker file with its pool (ADR-136). The answer scores add: the chat model and its temperature, the judge model, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE` and the Ragas version. Change one of these, the dataset, or the metric definitions, and the next row of the log is a new baseline, not a comparison (P2, ADR-127). The ones run 0 was measured with are frozen by a unit test (below).

## Run 0, the frozen baseline (RAG-5.6, ADR-133)
`api/eval/baseline.json`: the mean of three full runs made on commit `771bec9` (clean tree, 2026-12-17) with equal settings and dataset, their spread and their source runs. Made by `uv --directory api run python -m app.cli --freeze-baseline` from the last three entries of `scores.json`.

| Metric | Run 0 | Lowest | Highest |
|--------|-------|--------|---------|
| recall@5 | 0.8000 | 0.8000 | 0.8000 |
| MRR@5 | 0.6875 | 0.6875 | 0.6875 |
| precision@5 | 0.1600 | 0.1600 | 0.1600 |
| faithfulness | 0.9231 | 0.9055 | 0.9541 |
| answer relevancy | 0.9833 | 0.9796 | 0.9855 |
| context precision | 0.8578 | 0.8461 | 0.8636 |
| mean score | 0.7353 | 0.7313 | 0.7418 |

Judged 37 at the fewest, refused 3 at the most. The search scores and the eight missed questions were the same in all three runs; the chat refused q017, q022 and q028 in two runs and answered q017 in the third. A difference from run 0 smaller than the spread is not evidence for a technique.

**Frozen:** the golden dataset (its sha256), `CHUNK_SIZE` 1000, `CHUNK_OVERLAP` 200, `RETRIEVAL_TOP_K` 5, `RETRIEVAL_MAX_DISTANCE` 0.55, the chat model `qwen3:8b` and the embedding model `bge-m3`. `tests/unit/test_baseline_frozen.py` fails when one changes. The wording of every prompt is frozen by `tests/unit/test_prompt_wording.py` (ADR-154): a reworded prompt needs a new version, which a full run records as `prompts` in `scores.json` (the prompts a full run can reach; not the rewrite, summary or memory prompts, and not in a retrieval-only report) and which makes it another series. Frozen by review only: the metric definitions, `k`, the judge.

**Changing it** is a new baseline: its own PR, an ADR, the eval run with `EVAL_NEW_BASELINE="why"`, then `--freeze-baseline --force` on three runs of one clean commit, the first of them marked with `EVAL_NEW_BASELINE`.

## Score history and the regression check (RAG-5.4.a, ADR-131, ADR-133)
`api/eval/scores.json` holds one entry per full run, written by the run itself; the tables below are for reading. **Mean score** is the plain average of the six metrics. A unit test fails when the newest entry is worse than the one before: any drop of a search metric, more than 0.05 of an answer metric, more than 0.025 of the mean (the figures of ADR-133; ADR-131 had 0.03 and 0.01), or more refused answers than any earlier run of the series had. Another setting or dataset needs `EVAL_NEW_BASELINE="why"` on the run.

Since ADR-133 the allowed drops are 0 for a search metric, 0.05 for an answer metric and 0.025 for the mean, and refused answers may not rise above the most any earlier run of the same series refused. A second unit test, in the same file, holds every committed run with run 0's settings and dataset to run 0 by the same allowances (the floor); a run of another series is exempt. A series is a place in the history: a run with `EVAL_NEW_BASELINE` starts one, and the runs after it belong to it even when their recorded settings equal run 0's (a technique that changes code only).

## Techniques wired and first measured
The eval can run hybrid search and reranking since RAG-6.2.a (ADR-136): the search is built from the settings by `RetrievalService.from_settings`, and `scores.json` records the technique in `settings`. The defaults stay `vector` and no reranker, so run 0 and its floor are unchanged. Each technique is its own run, one change from the previous best (P2); the results are in the table "What really works" below and in `scores.json`.
```
RETRIEVAL_MODE=hybrid EVAL_NEW_BASELINE="hybrid search" uv --directory api run --group eval pytest tests/eval
RETRIEVAL_RERANK=true EVAL_NEW_BASELINE="reranking" uv --directory api run --group eval pytest tests/eval
```
- The first run of a technique has settings other than run 0's, so it needs `EVAL_NEW_BASELINE`; it starts a new series that run 0's floor does not hold. Compare it by hand with the previous best (run 0 for the first technique, the best technique so far for the next), by more than run 0's spread. A technique stays only if it beats the previous best; the next one is then run on top of it, so it differs from the previous best by that one change only.
- Reranking needs the host `llama-server` (`docs/RUNBOOK.md`, Reranking), with `RERANK_URL` left at `http://localhost:8081` (pytest runs on the host). A missing server or another model file fails the run before the ingestion. The run is slower: about 1.5 s more per question, and the host swaps more with `qwen3:8b` loaded (P4).
- **Hybrid search (RAG-6.1, ADR-134):** the keyword query form was chosen after reading the 8 questions run 0 missed, so the golden dataset is no longer blind to this technique: read the result with that in mind. Not BM25.
- **Multi-query (RAG-6.3, ADR-137):** switchable by `RETRIEVAL_MULTI_QUERY=true` and recorded in `scores.json` (`multi_query`, `multi_query_variants`). Measured once, retrieval only, in RAG-6.3.a (`docs/features/RAG-6.3.a/verification.md`): **dropped**, it scored below hybrid on all three search scores. That run was `pytest tests/eval/test_eval_search.py` alone, which prints the report and writes nothing to `scores.json`, so the retrieval-only eval mode the scope doc asks for was not needed to make it; the answer scores were not run.
- **HyDE (RAG-6.5, ADR-142):** switchable by `RETRIEVAL_HYDE=true` and recorded in `scores.json` (`hyde`). Measured in RAG-6.5.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.5.a/verification.md`): **dropped**. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run.
- **Self-query (RAG-6.6, ADR-143):** switchable by `RETRIEVAL_SELF_QUERY=true` and recorded in `scores.json` (`self_query`). Measured in RAG-6.6.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.6.a/verification.md`): **kept**, off by default. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run.
- **MMR (RAG-6.7, ADR-144):** switchable by `RETRIEVAL_MMR=true` (with `RETRIEVAL_MMR_LAMBDA`, `RETRIEVAL_MMR_CANDIDATES`) and recorded in `scores.json` (`mmr`, `mmr_lambda`, `mmr_candidates`). λ 0.5 was chosen on sample questions that are not in the golden dataset. Measured in RAG-6.7.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.7.a/verification.md`): **dropped**. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run.
- **Small-to-big (RAG-6.8, ADR-145):** switchable by `RETRIEVAL_SMALL_TO_BIG=true` and recorded in `scores.json` (`small_to_big`, `child_chunk_size`, `child_chunk_overlap`); the eval builds the child chunks in its own database after the ingestion. Measured in RAG-6.8.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.8.a/verification.md`): **dropped**. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run.
- **Contextual retrieval (RAG-6.9, ADR-146):** switchable by `RETRIEVAL_CONTEXTUAL=true` and recorded in `scores.json` (`contextual`, `context_prompt`, `context_window`, `context_num_ctx`, `context_num_predict`). Measured in RAG-6.9.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.9.a/verification.md`): **dropped**. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run. The eval builds `chunk_contexts` in its own database from the context cache of `--build-contextual-chunks`.
- **Query rewriting (RAG-6.4, ADR-139; RAG-6.4.a, ADR-140):** switchable by `CHAT_QUERY_REWRITE=true`. Measured once, retrieval only, on `api/eval/multi_turn_dataset.json` (12 hand-written follow-up cases, read by the maintainer; not the golden dataset, not frozen by `test_baseline_frozen.py`): **kept**, off by default. The eval's `ChatAnswerer` calls `ChatService.retrieve`, which has no history, so run 0, its floor and `scores.json` are untouched. The run is `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py` (about 9 minutes); a full `pytest tests/eval` does not collect it (ADR-140).
- **Corrective RAG (RAG-6.10, ADR-148):** switchable by `CHAT_CORRECTIVE=true` (with `CHAT_CORRECTIVE_MAX_RETRIES`) and recorded in `scores.json` (`corrective`, `corrective_max_retries`, left out while off). Measured in RAG-6.10.a, 3 retrieval-only runs against 3 of hybrid through the turn graph, and one full run each (`docs/features/RAG-6.10.a/verification.md`): **dropped**. The eval's `ChatAnswerer` runs every question through the graph, so run 0's series answers through it with the loop off. The retrieval-only run is `GraphSearcher` (the chunks the loop ends with, `RETRIEVAL_MAX_DISTANCE` applied): `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false CHAT_QUERY_REWRITE=false CHAT_CORRECTIVE=true uv --directory api run --group eval pytest tests/eval/test_eval_graph_search.py -s` (about 13 minutes with the loop on, 8 with it off); a full `pytest tests/eval` does not collect it. Its scores are not comparable with the raw-retrieval rows above.
- **GraphRAG (RAG-6.11, ADR-149; RAG-6.11.a):** switchable by `RETRIEVAL_GRAPH=true` and recorded in `scores.json` (`graph`, `graph_prompt`, `graph_depth`, `graph_max_entity_chunks`, `graph_num_predict`, `graph_failed_chunks`, left out while off). Measured in RAG-6.11.a, retrieval only, 3 runs against 3 of hybrid (`docs/features/RAG-6.11.a/verification.md`): **dropped**. Run with `pytest tests/eval/test_eval_search.py` alone, so nothing is in `scores.json`; the answer scores were not run. The eval starts its own Neo4j container and builds it from the entity cache only (`api/assets/graph/entities.jsonl`, written by `--build-graph`); a chunk missing from the cache fails the run at once. A chunk the extraction could not read is left out and counted in `graph_failed_chunks`, so a run with a hole in its graph says so (0 in the six runs). The settings validator wants `NEO4J_URI` and `NEO4J_PASSWORD` in the environment even then; throwaway values on the command line are enough, the run uses its container's. `graph_max_entity_chunks` is 60, kept by the maintainer after reading the 5 sample questions of RAG-3.6 (never the golden dataset).
- **Reranking (RAG-6.2, ADR-135):** a reranker only reorders its pool of 20; a miss whose source is outside it (RAG-3.6 question 5) stays a miss.
- Checked while wiring (one module, nothing recorded, not a comparison; `docs/features/RAG-6.2.a/verification.md`): the retrieval part with the baseline settings reproduced run 0's scores exactly, and the answer part ran with the baseline header.

### What really works
One row per technique. **Without** is the previous best (the scores before the technique), **With** the scores of the run with the technique added; both are copied from `scores.json`. A technique that does not beat the previous best by more than its spread is marked "dropped" and stays off.

| Technique | Without | With | How to enable |
|-----------|---------|------|---------------|
| Hybrid search (RAG-6.1, ADR-134), 1 run | run 0 (vector only):<br>recall@5 0.8000<br>MRR@5 0.6875<br>precision@5 0.1600<br>faithfulness 0.9231<br>answer relevancy 0.9833<br>context precision 0.8578<br>mean score 0.7353 | recall@5 0.8750<br>MRR@5 0.6854<br>precision@5 0.1750<br>faithfulness 0.9671<br>answer relevancy 0.9765<br>context precision 0.8802<br>mean score 0.7599 | `RETRIEVAL_MODE=hybrid` (`RETRIEVAL_RRF_K`, `RETRIEVAL_CANDIDATES`) |
| Reranking (RAG-6.2, ADR-135) on top of hybrid, mean of 3 runs | hybrid:<br>recall@5 0.8750<br>MRR@5 0.6854<br>precision@5 0.1750<br>faithfulness 0.9671<br>answer relevancy 0.9765<br>context precision 0.8802<br>mean score 0.7599 | recall@5 0.9000<br>MRR@5 0.7342<br>precision@5 0.1800<br>faithfulness 0.9380<br>answer relevancy 0.9564<br>context precision 0.9018<br>mean score 0.7684 | `RETRIEVAL_RERANK=true` (`RETRIEVAL_RERANK_CANDIDATES`), host `llama-server` up |
| Query rewriting (RAG-6.4.a, ADR-139, ADR-140) on top of hybrid, 1 run, **kept (off by default)**; **the 12-case multi-turn set, not the golden dataset: do not read against the rows above** | control arm of the same run (follow-ups as asked, hybrid), printed, not in `scores.json`:<br>recall@5 0.4167<br>MRR@5 0.2319<br>precision@5 0.0833 | rewritten by `qwen3:8b`, same run, printed, not in `scores.json`:<br>recall@5 0.6667<br>MRR@5 0.5417<br>precision@5 0.1333<br>answer scores: not run | `CHAT_QUERY_REWRITE=true` (`CHAT_REWRITE_HISTORY_TURNS`), local `qwen3:8b` |
| Multi-query (RAG-6.3, ADR-137) on top of hybrid, 1 run, **dropped** | hybrid, search scores (from `scores.json`):<br>recall@5 0.8750<br>MRR@5 0.6854<br>precision@5 0.1750 | recall@5 0.7750<br>MRR@5 0.5279<br>precision@5 0.1550<br>answer scores: not run<br>(printed by one search-only run, not in `scores.json`) | `RETRIEVAL_MULTI_QUERY=true` (`RETRIEVAL_MULTI_QUERY_VARIANTS`), local `qwen3:8b` |
| HyDE (RAG-6.5.a, ADR-142) on top of hybrid, mean of 3 runs each, **dropped** | hybrid, the same day and code:<br>recall@5 0.8667<br>MRR@5 0.6562<br>precision@5 0.1733 | recall@5 0.8333<br>MRR@5 0.6203<br>precision@5 0.1667<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_HYDE=true`, local `qwen3:8b` |
| Self-query (RAG-6.6.a, ADR-143) on top of hybrid, mean of 3 runs each, **kept (off by default)** | hybrid, the same day and code:<br>recall@5 0.8667<br>MRR@5 0.6579<br>precision@5 0.1733 | recall@5 0.8583<br>MRR@5 0.6879<br>precision@5 0.1717<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_SELF_QUERY=true`, local `qwen3:8b` |
| MMR (RAG-6.7.a, ADR-144) on top of hybrid, mean of 3 runs each, **dropped** | hybrid, the same day and code:<br>recall@5 0.8667<br>MRR@5 0.6492<br>precision@5 0.1733 | recall@5 0.8417<br>MRR@5 0.6454<br>precision@5 0.1683<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_MMR=true` (`RETRIEVAL_MMR_LAMBDA`, `RETRIEVAL_MMR_CANDIDATES`) |
| Small-to-big (RAG-6.8.a, ADR-145) on top of hybrid, mean of 3 runs each, **dropped** | hybrid, the same day and code:<br>recall@5 0.8583<br>MRR@5 0.6332<br>precision@5 0.1717 | recall@5 0.7833<br>MRR@5 0.6379<br>precision@5 0.1567<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_SMALL_TO_BIG=true` (`CHILD_CHUNK_SIZE`, `CHILD_CHUNK_OVERLAP`), after `--build-child-chunks` |
| Contextual retrieval (RAG-6.9.a, ADR-146) on top of hybrid, mean of 3 runs each, **dropped** | hybrid, the same day and code:<br>recall@5 0.8750<br>MRR@5 0.6621<br>precision@5 0.1750 | recall@5 0.8167<br>MRR@5 0.6858<br>precision@5 0.1633<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_CONTEXTUAL=true`, after `--build-contextual-chunks` |
| Corrective RAG (RAG-6.10.a, ADR-148) on top of hybrid, mean of 3 retrieval-only runs each, **dropped**; **through the turn graph, `RETRIEVAL_MAX_DISTANCE` applied: do not read against the rows above** | hybrid through the graph, the same day and code:<br>recall@5 0.8667<br>MRR@5 0.6611<br>precision@5 0.1733<br>(1 full run: faithfulness 0.9541, answer relevancy 0.9719, context precision 0.8858, mean 0.7435, 36 judged / 4 refused) | recall@5 0.8667<br>MRR@5 0.6624<br>precision@5 0.1733<br>(1 full run: faithfulness 0.9377, answer relevancy 0.9663, context precision 0.8935, mean 0.7484, 36 judged / 4 refused) | `CHAT_CORRECTIVE=true` (`CHAT_CORRECTIVE_MAX_RETRIES`), local `qwen3:8b` |
| GraphRAG (RAG-6.11.a, ADR-149) on top of hybrid, mean of 3 runs each, **dropped** | hybrid, the same day and code:<br>recall@5 0.8583<br>MRR@5 0.6631<br>precision@5 0.1717 | recall@5 0.8333<br>MRR@5 0.5914<br>precision@5 0.1667<br>answer scores: not run<br>(printed by search-only runs, not in `scores.json`) | `RETRIEVAL_GRAPH=true`, after `--build-graph` (Neo4j, compose profile `graph`) |

- **Hybrid works on retrieval:** +3 sources found (recall@5); MRR@5 is not shown equal to run 0's (see the note on run-to-run movement below). The keyword query form was tuned after reading run 0's 8 misses, and its answer scores are one sampled run.
- **Query rewriting is kept, on a small set:** 8 of 12 follow-ups found their source against 5 as asked, MRR@5 0.5417 against 0.2319; 7 cases better, 2 worse, 3 the same. The rewrite gives "it" its subject back; it cost two cases, one of which (m010) already named its subject. Twelve cases and one run: one case is 0.0833 of recall (`docs/features/RAG-6.4.a/verification.md`). Not the default: that is a new baseline with answer scores.
- **Multi-query is dropped:** on top of hybrid it found 4 fewer sources (recall@5 0.7750 against 0.8750) and ranked them lower (MRR@5 0.5279 against 0.6854), below run 0 too (0.8000, 0.6875). Both are outside every hybrid run seen (see the note on run-to-run movement below). Against run 0's list of 8 misses, q003, q009 and q031 are missed now and q039 and q040 are found. No cause was looked into. The setting stays, off.
- **HyDE is dropped:** recall@5 fell 0.0333 (0.8667 to 0.8333), more than hybrid's spread of 0.0250; MRR@5 fell 0.0359, inside hybrid's spread of 0.0521. q034 was missed in all three HyDE runs and in no hybrid run. It adds about 6 s to a search. The setting stays, off.
- **Self-query is kept, narrowly:** MRR@5 rose 0.0300 (0.6579 to 0.6879) against hybrid's spread of 0.0229; recall@5 fell 0.0083, inside its spread of 0.0250. q006 was missed in two self-query runs and in no control. It added about 0.9 s to a search in the eval. Its lowest MRR@5 (0.6717) is barely above the day's highest control (0.6708), and RAG-6.5.a read hybrid at 0.6333 to 0.6946 on the code before RAG-6.6, a range that holds self-query's mean, so this is weak evidence. Not the default. Whether the next technique runs on top of it is the maintainer's decision.
- **MMR is dropped:** recall@5 fell 0.0250 (0.8667 to 0.8417), equal to hybrid's spread; MRR@5 fell 0.0038, inside hybrid's spread of 0.0300. q006 and q024 were each missed by one MMR run and by no control; no case that every control missed was found. Only λ 0.5 with a pool of 20 was tried. The setting stays, off.
- **Small-to-big is dropped:** recall@5 fell 0.0750 (0.8583 to 0.7833), three times hybrid's spread of 0.0250; MRR@5 rose 0.0047, inside its spread of 0.0337. q004, q006, q009, q011 and q016 were missed in all three small-to-big runs and in no control; q030 and q040 were found in all three and in no control. No cause was looked into. Only children of 300 characters with 50 overlap were tried. The setting stays, off.
- **Contextual retrieval is dropped:** recall@5 fell 0.0583 (0.8750 to 0.8167), more than hybrid's spread of 0.0500; MRR@5 rose 0.0237, inside its spread of 0.0367. q004, q009, q031, q036 and q039 were missed in all three contextual runs and in no control; q017 and q020 were found in all three and in no control. No cause was looked into. Only the prompt, window and model of RAG-6.9 were tried, with both rankings contextual. The setting stays, off.
- **Corrective RAG is dropped:** recall@5 did not move (0.8667 both sides) and MRR@5 rose 0.0013, against a control spread of 0.0250 on each; no gain beyond the spread, so the rule gives dropped, though no search score fell either. The same 4 cases (q005, q017, q020, q030) were missed in all six runs. With the loop on 3 of the 6 not-answerable questions ended with no chunk, against 1 of 6 with it off, in every run: a count of six, not part of the verdict. The full runs (one each) show no answer score down by more than 0.05 (faithfulness -0.0164, relevancy -0.0056, context precision +0.0077) and the same 4 refused cases; their MRR@5 gap (+0.0437) is the control's lowest reading, not a result. It costs about 4.5 minutes more per search-only run and 3m41s more per full run. The two full runs are in `scores.json` as new series (`hybrid-graph-path`, `corrective-RAG`). The setting stays, off. No cause was looked into.
- **GraphRAG is dropped:** MRR@5 fell 0.0717 (0.6631 to 0.5914), twice hybrid's spread of 0.0354, and was lower than the control in each of the three pairs; recall@5 fell 0.0250, equal to its spread of 0.0250. Nothing rose, so the rule gives dropped, not mixed. No case was lost in all three GraphRAG runs and none gained: q016 and q024 were each missed in one run, and q040 in all three against two of three controls; most of the MRR@5 loss is in the order, which the reports do not print (three extra misses explain at most 0.025 of the 0.0717). It adds about 1.8 s to a search (one model call and one Neo4j read) and a Neo4j of about 1 GiB (measured in RAG-6.11, not in these runs). Only the cap of 60, depth 1 and prompt 1 were tried. The setting stays, off. No cause was looked into.
- **Hybrid's search scores move between runs** (found in RAG-6.5.a): three runs of the same `api/` code gave recall@5 0.8500 to 0.8750 and MRR@5 0.6333 to 0.6854. The controls of RAG-6.7.a, on later code, read MRR@5 as low as 0.6292 (0.6292 to 0.6592), and those of RAG-6.8.a 0.6142 to 0.6479 (recall@5 0.8500 to 0.8750). The cause is not known. The one-run comparisons above are weaker than they read: hybrid's recall gain over run 0 (0.8000) holds in all of them, but its MRR@5 is not shown equal to run 0's 0.6875 (mean 0.6562). The multi-query drop (0.5279) and the reranked MRR@5 (0.7342) are both outside every hybrid run seen. Compare a new technique over several runs of each side.
- **Reranking works on ranking:** the search scores are the same in all three runs (MRR@5 +0.049). Answer quality is not shown better: relevancy is about 0.02 lower in all three runs, faithfulness ranges 0.9215 to 0.9590 (inside the noise), and the mean gain (+0.0085) is near run 0's spread (0.0105). It costs the host server and about 12 minutes more per run.

**Decision (maintainer, 2026-12-18):** hybrid search becomes the default; reranking stays off. It improves ranking but needs the host `llama-server` next to Ollama, which costs development time, and its answer gain is not shown. It is to be added later in task 1.6 of the scope breakdown. Making hybrid the default is a new baseline (a changed frozen default, ADR-133): its own PR, with an ADR and three runs; this PR only records the measurements.

## Log of runs
Newest first. A run goes here when the code or a setting that can move a score changed, or when the scores are quoted somewhere. Add the commit, the numbers copied from the report, and one line on what changed since the row below.

| # | Date | Commit | Chunk size / overlap | Chunks | recall@5 | MRR@5 | precision@5 | Misses | Time | What changed |
|---|------|--------|----------------------|--------|----------|-------|-------------|--------|------|--------------|
| 0 | 2026-12-17 | `771bec9` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | 0.1600 | 8 | 58m41s, 1h42m04s, 1h02m49s | run 0: the mean of three runs, see "Run 0" above; code and settings as row 6 plus the tracing of 5.5, which the eval does not use |
| 6 | 2026-12-16 | `32813f5` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | 0.1600 | 8 | 1h06m08s | eval tests split in two modules, scores written to `scores.json`; search and answers unchanged |
| 5 | 2026-12-15 | `471d14f` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | 0.1600 | 8 | 1h02m46s | answer scores added (see below); retrieval unchanged |
| 4 | 2026-12-15 | `faa2473` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | 0.1600 | 8 | 8m36s | precision@5 added to the report; retrieval unchanged |
| 3 | 2026-12-15 | `41d191b` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m42s | dataset check moved before the ingestion; same numbers |
| 2 | 2026-12-15 | `37f8650` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m45s | repeat of run 1: identical numbers and misses |
| 1 | 2026-12-15 | `37f8650` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m38s | first run of the eval test (RAG-5.3) |

All six: embeddings `bge-m3` (Ollama, `localhost:11434`), 193 documents, 40 scored cases, 6 left out, corpus digest `74f4474ddc44`, raw retrieval.

## Log of answer scores
Means over the judged answers, same settings and commit as the rows above. The chat answers at its default temperature, so these move a little between runs.

| Run | Judged / refused | faithfulness | answer relevancy | context precision |
|-----|------------------|--------------|------------------|-------------------|
| 5 | 37 / 3 | 0.9340 | 0.9842 | 0.8636 |
| 5, repeated | 37 / 3 | 0.9228 | 0.9831 | 0.8636 |
| 6 | 37 / 3 | 0.9091 | 0.9834 | 0.8636 |
| run 0, run 1 of 3 | 37 / 3 | 0.9541 | 0.9855 | 0.8636 |
| run 0, run 2 of 3 | 38 / 2 | 0.9097 | 0.9847 | 0.8461 |
| run 0, run 3 of 3 | 37 / 3 | 0.9055 | 0.9796 | 0.8636 |
| **run 0 (mean)** | 37 / 3 (fewest judged, most refused) | 0.9231 | 0.9833 | 0.8578 |

Refused in runs 5, 5 repeated and 6: q017, q022, q028. In the three runs of run 0 the same three, except that run 2 answered q017.

## Latest result: questions not found in the top 5 (runs 4 to 6)
| Case | Kind | Question |
|------|------|----------|
| q005 | factual | What happens when a response does not conform to its expected schema in a NestJS application? |
| q017 | how-to | How can you create a new type that includes only specific properties from an existing type in NestJS GraphQL? |
| q020 | how-to | How can a client-side application receive real-time updates from a NestJS server using Server-Sent Events? |
| q022 | how-to | How does the `@Resource()` decorator define a fixed URI for a resource in a NestJS application? |
| q028 | how-to | How can a developer access the underlying driver instance in NestJS when using RabbitMQ? |
| q030 | how-to | When should a developer choose to migrate all routes at once during a Fastify to NestJS migration? |
| q039 | how-to | How can a guard be applied to a WebSocket gateway in NestJS? |
| q040 | how-to | How can a developer apply a pipe to all WebSocket gateways in a NestJS application? |

Seven of the eight are how-to questions, and the same eight missed in every run, run 6 included. This is a count, not a diagnosis: no cause has been looked into. They are the misses of run 0 too (the three runs of 5.6 missed the same eight).

## Admin uploads (RAG-7.1, ADR-152)
Not measured, and no score moves: the eval ingests the corpus folder into its own database and never sees an upload, and `RunSettings` and `scores.json` are unchanged. What an upload does to the scores of the live database is the next ticket, 7.3.

## Limits to keep in mind
- One source and one excerpt line per case: a question answered by another chunk of the docs than the labelled one counts as a miss.
- The eval tests set no score floor (ADR-129). The floor against run 0 is in the unit tests and sees only a run that was committed (ADR-133).
- The questions and expected answers were drafted by an 8B local model; the review (5.2) kept all 46, but weak questions may remain (ADR-127).
- Raw retrieval can overstate what the chat answers: a hit can be a question the chat still refuses with "not found in the docs".
- The judge is the model that wrote the answers (`qwen3:8b`): a model can rate its own wording too kindly. No second judge is used because P4 allows no second model.
- The answers are sampled, so the scores move between runs of the same code: faithfulness read 0.9340, 0.9228 and 0.9091 (0.025 from highest to lowest), relevancy within 0.0011 (three runs only). Compare techniques by more than that. The regression check allows 0.05 between neighbouring runs on an answer score (ADR-133; it was 0.03 until run 2 of 5.6 moved faithfulness by 0.0444).
- The 3 refused cases are not scored, so the means do not show how often the chat refuses; they are the same 3 whose source the search missed.
- A run takes about an hour, almost all of it the local answers and judging.
