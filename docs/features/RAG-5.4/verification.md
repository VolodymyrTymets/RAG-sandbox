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
