# ADR-137 — Multi-query: the local chat model rewords the question, each wording is searched, the rankings are fused

- **Date:** 2026-12-18
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.3; build only, the eval run is RAG-6.3.a)
- **Ticket:** RAG-6.3

## Context
A question worded unlike its source passage lands far from it in embedding space, and the search tries one phrasing. Run 0 misses 8 of 40 golden questions, 7 of them how-to questions. Multi-query asks a model for other wordings of the question, searches each, and merges the results. The model must be local (P1), and no second model may be added (P4).

## Decision
- **Where:** `RetrievalService.search` embeds the question, asks a `QueryExpander` (`app/services/chat/query_expander.py`) for `RETRIEVAL_MULTI_QUERY_VARIANTS` (1 to 5, default 3) other wordings, embeds each, and ranks the question and every wording with the current `RETRIEVAL_MODE` over the same pool. The rankings are fused by the reciprocal rank fusion of ADR-134 (`RETRIEVAL_RRF_K`; the question counts as one ranking, so every query weighs the same). With reranking on (ADR-135) the fused pool goes to the reranker, scored against the original question only.
- **Distance stays the question's:** every returned chunk carries its cosine distance to the original question, read by id for a chunk only a wording found (as hybrid does for keyword hits). The chat's "not found in the docs" check (ADR-123, P3) reads the same quantity as before.
- **The model:** `qwen3:8b` already in Ollama, through a second `ChatOllama` client at temperature 0 with a structured reply (`with_structured_output`), as the dataset drafting does. Ollama keeps one copy of the model whatever the temperature (checked, `docs/features/RAG-6.3/verification.md`), so it costs no memory (P4). The prompt says the question is about the NestJS docs: without it the variants drifted off the corpus ("in C#", "a healthcare provider").
- **Cleaning:** blank wordings, copies of the question and repeats (case and spacing ignored) are dropped; at most the asked count is used.
- **No silent fallback:** a model that cannot be reached, a reply that does not parse, or one with no usable wording is `QueryExpansionUnavailable`, a 503 `SERVICE_UNAVAILABLE`. Falling back to the single-question search would let an eval run measure something else (P2, as ADR-135).
- **Switch:** `RETRIEVAL_MULTI_QUERY` (default off, the baseline of run 0), built once at startup (`app.state.query_expander`, `None` when off). `RetrievalService.from_settings` raises when the setting and the expander disagree (ADR-136).
- **Recorded:** `RunSettings` gets `multi_query` and `multi_query_variants`, read from the service and left out of the JSON while at run 0's values, so `scores.json` and `baseline.json` keep their bytes (ADR-136).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A prompt without the corpus name | R0 gave off-corpus wordings for 2 of 5 questions |
| Fall back to the plain search when expansion fails | a run would silently measure the baseline (P2) |
| Embed the wordings with `aembed_documents` | they are queries, and the question itself uses `aembed_query` |
| Weight the original question higher | a second parameter with nothing yet measured; plain RRF first |
| A separate model or a cloud model for the wordings | P4 and P1 |

## Consequences
- Positive: a switchable technique with run 0 unchanged (the id lists of the 5 sample questions are identical with it off).
- Accepted cost: one chat-model call per search (3 to 4 s against 0.1 s measured), and `N` more embeddings and searches.
- Risk to watch in 6.3.a: the question's nearest chunk can drop out of the fused top `k`, and the chat refuses by the smallest returned distance; count refused answers.
- The call to the chat model has no timeout of its own, as the chat path has none; a model that hangs while Ollama swaps (P4) makes `/search` wait instead of answer 503. Add one if it is seen.
- Result of RAG-6.3.a (2026-12-18, one search-only run on top of hybrid): recall@5 0.7750, MRR@5 0.5279, precision@5 0.1550 against hybrid's 0.8750, 0.6854, 0.1750. It does not beat the previous best, so it stays off (`docs/EVALUATION.md`, `docs/features/RAG-6.3.a/verification.md`). The decision above stands as a built, switchable technique; this is not a decision to enable it.
- Placement amended by ADR-141 (RAG-6.5.0): the expander is `app/services/retrievals/multi_query/query_expander.py`; the decision above stands.

## Revisit when
6.3.a shows no gain over the previous best by more than run 0's spread, or the model returns unusable replies often enough to make a 503 common.
