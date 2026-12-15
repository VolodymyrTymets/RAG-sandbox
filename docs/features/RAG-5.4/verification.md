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
