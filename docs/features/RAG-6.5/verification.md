# RAG-6.5 — verification

## R0 — experiment before any code (2026-12-19)
Code: `main` at `45be0dd`, `api` image rebuilt from it, 6489 live chunks, nothing ingested during the ticket's runs.

**The "before" for AC1:** `search(q, 5)` for the 5 RAG-3.6 questions in the 8 combinations of mode, multi-query and rerank, with the script of `docs/features/RAG-6.5.0/verification.md` (fakes for the expander and reranker). The output equals the lists recorded there (only the trailing newline differs).

**The passage** (`qwen3:8b`, temperature 0, `reasoning=False`, one short passage of about 100 words):
- 5 questions: plain `str` replies, no `<think>` text, 446 to 573 characters, 5.1 to 6.0 s (10.6 s on the first, cold call).
- 10 more calls: 0 blank, 4.8 to 6.2 s.
- The passage as the query of `HybridSearch.rank` (embedding and keyword leg): 0.15 to 0.44 s, rows returned every time.
- `ollama ps`: one `qwen3:8b` (5.6 GB) and one `bge-m3` (664 MB), no second model copy (P4).
- The rate-limiting passage invents a `@RateLimit` decorator, and `security/rate-limiting.md` came only fourth for it. HyDE only steers the search, and the distance stays the question's; whether it helps is 6.5.a's measurement.

Gate (more than 2 of 10 blank, a second model copy, or a keyword query that errors or takes seconds): passed.

## R3a — the shared merge moved, before any HyDE code (own commit)
`MultiQueryPlanning.merge` moved without logic edits into `FusedPlanning` (`retrievals/fused_planning.py`; not `planning.py` as planned, because the factory there imports `MultiQueryPlanning`, which imports the base: a cycle).
`api` image rebuilt, both modules imported in the container, the same script: the 40 lists are identical to the "before". `ruff`, `format`, `mypy` clean; 130 tests (planning, feature layout, DB retrieval) passed.

## R2 — the passage generator
The real `HypotheticalPassage` in the `api` container on the 5 sample questions: 446 to 573 characters, 5.2 to 6.6 s each, the same texts as R0 (temperature 0). Read by hand: four answer their question; the rate-limiting one names a decorator that does not exist.

## R3 — HyDE planning, the factory and the service
- `api` image rebuilt. The 40 lists with HyDE off: identical to the "before".
- HyDE on, real `qwen3:8b`, `search(q, 5)` on the 5 sample questions in `vector` and `hybrid`: all return 5 chunks in 5.0 to 6.5 s (0.0 to 0.1 s without). Read, not scored (6.5.a measures): in `hybrid`, `security/rate-limiting.md` enters the top 5 (fifth) for the rate-limiting question and is absent without HyDE.
- `ruff`, `format`, `mypy` clean; 144 tests (planning, feature layout, DB retrieval) passed.
