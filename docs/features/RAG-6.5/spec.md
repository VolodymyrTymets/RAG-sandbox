# RAG-6.5 — HyDE (hypothetical document embeddings)

## Problem
`RetrievalService.search` embeds the question. A question ("How can a guard be applied to a WebSocket gateway?") and the passage that answers it
use different words and a different form, so they can sit far apart in embedding space (run 0 misses 8 of 40 golden questions, 7 of them how-to).
HyDE embeds an *answer-shaped* text instead: the local chat model writes a short hypothetical passage that answers the question, and that passage
is searched. The scope doc has only the title "HyDE" and no done-when; this spec states it, as RAG-6.3 did for multi-query.

## Goal / business value
Goal 1 (learn the technique: search with a made-up answer, not the question) and goal 2 (measured quality, compared with the previous best in
6.5.a). This ticket builds HyDE and makes it switchable; it does not measure it. All local (P1): the passage comes from the `qwen3:8b` already in
Ollama, so no second model (P4).

## Scope
- in: a `HypotheticalPassage` service that asks the local chat model for one passage; a HyDE planning strategy in `retrievals/hyde/` (ADR-141) behind
  `RETRIEVAL_HYDE` (default off) that searches the question and the passage with the current `RETRIEVAL_MODE` and fuses the two rankings by RRF;
  `RunSettings` records the technique; an ADR; glossary, architecture, runbook and evaluation lines.
- **out (explicit):**
  - The eval run and its row in `EVALUATION.md` / `scores.json` (6.5.a, a separate PR, P2).
  - Any change to a frozen setting, the golden dataset, the chat prompt, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE` or a default.
  - Running HyDE together with multi-query (refused at startup, see AC6); making hybrid or HyDE the default; Langfuse spans for the generation;
    a new runtime dependency, compose service, second model or cloud model.

## Acceptance criteria
- [x] AC1 Given `RETRIEVAL_HYDE` unset or false, `search` returns what it returns today in `vector` and `hybrid` mode (same `chunk_id` lists for the
      5 RAG-3.6 sample questions, and multi-query on/off too), and the chat model is not called for a passage.
- [x] AC2 Given it is on, the passage is embedded (`aembed_query`) and ranked with the current mode over the same pool as the question; the two
      rankings are fused by RRF (`RETRIEVAL_RRF_K`, each counting once); the best `k` come back.
- [x] AC3 Each returned chunk carries its cosine distance to the **original question**, including a chunk only the passage found, so the chat's
      "not found in the docs" check (P3) reads what it read before. An off-topic question with HyDE on still gets "not found in the docs".
- [x] AC4 The passage is trimmed and capped at 1000 characters (the constant `PASSAGE_LIMIT`, not `CHUNK_SIZE`); a blank passage is an error (AC5).
- [x] AC5 Given it is on and Ollama cannot be reached, or the reply is blank, the search is a 503 `SERVICE_UNAVAILABLE`, with no
      fallback to the plain search (P2, as ADR-135/137). "Blank" means empty after trimming, or content that is not a string. Neither the question nor the passage is logged (D8).
- [x] AC6 `RETRIEVAL_HYDE` and `RETRIEVAL_MULTI_QUERY` both true fails at startup with a clear message: both are query planning, and one change per
      run (P2).
- [x] AC7 With reranking on, the rerank step takes the fused pool and scores it against the original question only.
- [x] AC8 `RunSettings` records `hyde`; a run with it off renders `scores.json` and `baseline.json` byte for byte as committed.
- [x] AC9 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass; `api/openapi.json` is unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The passage is the question again, or blank | blank is a 503; a copy is searched anyway (no dedup: it still adds nothing harmful, RRF just double-counts) | assumption |
| The passage is long | cut to 1000 characters at a word boundary | assumption |
| The model hallucinates a wrong API in the passage | it only steers the search; the answer is built from stored chunks, and distance stays the question's | HyDE's design, P3 |
| Hybrid mode: the keyword leg gets the passage text | same `rank(...)` call as multi-query uses; checked in R0 (long text as a keyword query) | assumption, R0 |
| Chat with query rewriting on | HyDE writes the passage from the rewritten question, as the rest of the search | ADR-139 |
| `/search` and chat | both follow the setting | ADR-134 precedent |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Replace the question's search with the passage's (the paper), or fuse both? | fuse both with RRF: reuses the audited merge, keeps the question's own ranking as a guard against a bad passage, keeps the P3 distance rule | decided 2026-12-19: fuse |
| 2 | How do HyDE and multi-query combine? | they do not: mutually exclusive (AC6); multi-query was dropped in 6.3.a | no |
| 3 | A setting for the passage length? | no: a constant (`PASSAGE_LIMIT = 1000`, not tied to `CHUNK_SIZE`); a knob with nothing measured is noise | no |
| 4 | Is `RunSettings` wiring part of 6.5 or 6.5.a? | 6.5, as in 6.3: the setting must not exist unrecorded | no |
