# RAG-5.4 — verification

Evidence for each requirement of `plan.md`, with the real output.

## R1 — Spike (2026-12-15)
A throwaway script outside the repo (scratch venv, Python 3.14.6, `ragas 0.4.4`, `langchain-ollama`), `RAGAS_DO_NOT_TRACK=true`, `OPENAI_API_KEY` unset, `qwen3:8b` (temperature 0, `reasoning=False`) as judge, `bge-m3` for embeddings, Ollama on `localhost:11434`. Three hand-made samples, the legacy `single_turn_ascore` API on the three metrics, with `socket.connect` logged.

```
sample 1: faithfulness=1.000(25s) answer_relevancy=0.629(9s) context_precision=1.000(23s)
sample 2: faithfulness=1.000(11s) answer_relevancy=0.758(5s) context_precision=0.500(16s)
sample 3: faithfulness=0.000(7s) answer_relevancy=0.000(4s) context_precision=0.000(18s)
total 119 s; connect hosts: ['127.0.0.1', '::1']
```

What it settled:
- The legacy API (`LangchainLLMWrapper(ChatOllama)`, `LangchainEmbeddingsWrapper(OllamaEmbeddings)`, `single_turn_ascore`) works on Python 3.14 with the repo's own LangChain clients. The collections API needs `llm_factory` over an OpenAI client, so it is not used. Ragas prints `DeprecationWarning`s for both wrappers and for importing from `ragas.metrics`; the adapter is one file, so a move to `ragas.metrics.collections` is local.
- NaN rate: 0 of 9 metric calls. A sample whose answer was "not found in the docs" scored 0 on all three: it must not reach the judge (the plan excludes and counts refused cases).
- Time: about 35 to 40 s per case once the model is warm (the first sample includes loading). 40 cases are about 25 minutes of judging, plus the answers (one chat generation per case) and the 9 minutes of ingestion. Under the plan's 45-minute stop line for the scoring.
- Network: only `127.0.0.1` and `::1` were connected to.
- Ragas ships `py.typed`: no stub is needed unless `mypy --strict` says otherwise.
- Exceptions for an unparsable judge reply: `ragas.exceptions.RagasOutputParserException` and `ragas.exceptions.LLMDidNotFinishException`. R2 maps only these two (and NaN) to `None`.
- Analytics: `ragas._analytics` posts with `requests` to `https://t.explodinggradients.com` unless `RAGAS_DO_NOT_TRACK` is `true`.
- Not seen here: what a dead judge host raises (R2 must let it propagate; R4 checks it).

## R2 — Dependency and judge adapter
First try: `ragas` in the `dev` group. `docker build --target development api` (what `docker compose up --build` uses for `api`) **failed**:
```
error: [Errno 2] No such file or directory: '/usr/bin/g++'
hint: `scikit-network` (v0.33.5) was included because `poc-base-fast-api:dev` (v0.1.0) depends on `ragas` (v0.4.4) which depends on `scikit-network`
ERROR: failed to build: failed to solve: process "/bin/sh -c uv sync --locked" did not complete successfully: exit code: 1
```
`scikit-network` has no Python 3.14 wheel for the container's Linux, so uv builds it from source and the image has no compiler. The fix is bigger than the ticket (a Dockerfile change or a new group), so the maintainer was asked and chose a separate `eval` group (`default-groups = ["dev"]`, so `uv sync`, CI and the images leave it out).

After the change (default environment, no ragas, as CI):
```
uv --directory api run ruff check .          All checks passed!
uv --directory api run ruff format --check . 273 files already formatted
uv --directory api run mypy                  Success: no issues found in 269 source files
uv --directory api run pytest -m "not db and not redis" -q    1193 passed, 369 deselected
```
With the group (`--group eval`): `mypy` Success: no issues found in 269 source files; `pytest tests/eval/test_ragas_judge.py` 7 passed.
Image size, `docker build --target development api`: baseline `rag-sandbox-api:latest` (built from `main`) 635MB; this branch 636MB (it builds again, and ragas is not in it).
Network: the unit suite with `socket.connect` logged (with ragas installed, before the move): `pytest exit 0 | connect hosts: ['127.0.0.1']`.
mypy needs `ignore_missing_imports` for `ragas.*` because CI does not install the group; it carries a `WHY:` and is for the maintainer to approve in the PR (B3). Ragas' exception constructors are untyped, so the tests raise the class, not an instance.

## R3 — Answer scorer
`uv --directory api run pytest tests/unit/test_answer_scorer.py tests/unit/test_eval_preflight.py` : 22 passed (the means over judged cases only, a refused case not judged and listed, a mark the judge cannot give counted and not 0, a metric with no mark is `n/a`, a run with no mark at all raises, not-answerable cases never asked, the order, the progress callback; `ChatAnswerer` over the real `ChatService` with a fake retriever and model).

## R4 — The real runs (2026-12-15, commit `471d14f`)
Docker 29.6.2, Ollama on `localhost:11434` with `qwen3:8b` and `bge-m3`, corpus digest `74f4474ddc44`.

### Run 1: `uv --directory api run --group eval pytest tests/eval -q --junitxml=run1.xml`
```
k=5 · chunk_size=1000 chunk_overlap=200
embedding model bge-m3 at localhost:11434
stored 193 documents, 6489 chunks · corpus digest 74f4474ddc44
scored 40 answerable cases (6 not answerable left out)
recall@5 = 0.8000 (32/40)
MRR@5    = 0.6875
precision@5 = 0.1600
not found in the top 5: q005 q017 q020 q022 q028 q030 q039 q040   (the same eight as run 4)

[eval + 521.0s] ollama: qwen3:8b is available at localhost:11434
[eval + 521.0s] answers: asking and judging 40 cases
...
[eval +3750.3s] answers: 40/40 cases asked and judged
chat model qwen3:8b at localhost:11434, default temperature · top_k=5 max_distance=0.55
judge qwen3:8b at temperature 0 · answer relevancy embeddings bge-m3 · ragas 0.4.4
asked 40 answerable cases (6 not answerable left out): 37 judged, 3 refused
faithfulness = 0.9340 (37/37 scored)
answer relevancy = 0.9842 (37/37 scored)
context precision = 0.8636 (37/37 scored)
refused (not judged): q017, q022, q028   (all three were also retrieval misses)

9 passed, 30 warnings in 3766.91s (1:02:46)      exit 0
```
The JUnit file carries `faithfulness`, `answer_relevancy`, `context_precision`, `answers_judged` (37), `answers_refused` (3), `scored`, `left_out`. The retrieval numbers equal run 4 of `EVALUATION.md` (AC9). Pace: about 80 to 110 s per case, not the 35 to 40 s of the spike (real answers, five long chunks as context). The scoring part took 53 minutes, over the 45 minutes the plan named as a stop line; the run was let finish at the maintainer's word.

### Failure modes
- Cloud tracing: `LANGSMITH_TRACING=true uv --directory api run --group eval pytest tests/eval/test_eval_retrieval.py -q -x` : `CloudTracingError: unset LANGSMITH_TRACING: cloud tracing is not allowed`, 1 error in 2.12s (AC5).
- Dead chat host: `OLLAMA_LLM=http://localhost:1`: the retrieval test passed after the ingestion; the answer test errored at setup with `AssertionError: Ollama at localhost:1 is not answering (ConnectError): start it, or fix the address in api/.env`. `1 passed, 1 error in 519.49s (0:08:39)`, exit 1. It is not "in seconds": the ingestion comes first, as the plan's note says.
- Dead judge host only (a one-off edit of the judge's `base_url`, restored with `git checkout`, `git status` clean after): the answer test **failed** after the first answer, with `httpx.ConnectError: All connection attempts failed`; no "n/a" report. `1 failed, 1 passed in 616.88s (0:10:16)`, exit 1. **That message does not name the host**: the host appears only in the edited source line of the traceback. In real use the chat and judge share `OLLAMA_LLM`, so the preflight names it first; a judge on a host of its own would need its own preflight (no such setting exists).
- Collection (AC8), `pytest --collect-only -q`, with `-m db`, with `-m "not e2e"` and with `tests`: each lists 0 items under `tests/eval`.

### The rest of the gate
```
uv --directory api run ruff check .           All checks passed!
uv --directory api run ruff format --check .  275 files already formatted
uv --directory api run mypy                   Success: no issues found in 271 source files
uv --directory api run pytest -m "not db and not redis" -q    1199 passed, 369 deselected
uv --directory api run pytest -q              1568 passed in 99.34s (0:01:39)   (no eval item collected)
```

### Run 2 (spread between two runs, same commit `471d14f`)
`uv --directory api run --group eval pytest tests/eval -q --junitxml=run2.xml`: `9 passed, 30 warnings in 3539.07s (0:58:59)`, exit 0.

| | Run 1 | Run 2 | Difference |
|---|-------|-------|------------|
| recall@5, MRR@5, precision@5 | 0.8000, 0.6875, 0.1600 | same | none; same 8 misses |
| judged / refused | 37 / 3 (q017, q022, q028) | 37 / 3 (same) | none |
| faithfulness | 0.9340 | 0.9228 | -0.0112 |
| answer relevancy | 0.9842 | 0.9831 | -0.0011 |
| context precision | 0.8636 | 0.8636 | 0.0000 |

All marks were given in both runs (37/37 each). The answers are sampled at the default temperature, so faithfulness and relevancy move a little from run to run; context precision did not move, because the retrieved chunks and their order do not change. The spread seen from two runs is about 0.01 on faithfulness. Two runs are not a confidence interval.

### Eval path without `--group eval`
After `uv --directory api sync --locked` (ragas removed), `uv --directory api run pytest tests/eval -q -x` stops at collection: `ModuleNotFoundError: No module named 'ragas'` (from `tests/utils/eval/ragas_judge.py:14`), `1 error in 0.05s`. This is the message the RUNBOOK gives.

### Self-review fix (after the runs)
`/review-pr` found that `ChatAnswerer` used a looser refusal test than the chat (`*Not found in the docs.*` or a quoted reply would have been judged). It now asks `ChatService.sources` (the chat's own rule, ADR-122); two cases were added to its unit test. After it: ruff, format and mypy clean, `pytest -m "not db and not redis"` 1201 passed. **The two real runs above were made before this change and were not repeated** (about an hour each): in both, the 3 refused cases were the exact replies, so no change is expected, but it is not measured.
