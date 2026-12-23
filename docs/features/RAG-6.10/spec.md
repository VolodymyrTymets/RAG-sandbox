# RAG-6.10 — Corrective RAG as a LangGraph turn

Task 6.10 of the scope breakdown ("Corrective / agentic RAG (LangGraph)", done when "LangGraph added to the backend"). Measuring it is 6.10.a, a separate ticket.

## Problem
The chat retrieves once. When the first search returns chunks that pass the distance limit but do not answer the question, the model answers from
them anyway (a wrong or thin answer) or the chat refuses although a better query would have found the source. Corrective RAG grades what was
retrieved and, if it is not enough, searches again with a reformulated question before answering or refusing.

## Decided with the maintainer (2026-12-23)
- LangGraph is added as a runtime dependency (rule C2 approved).
- The shape is a **corrective loop**, built on the search improvements section 6 kept (`docs/EVALUATION.md`): the graph reuses the existing search through
  `RetrievalService` (hybrid, self-query, reranking, each by its own setting) and the query rewriting of 6.4. The techniques `EVALUATION.md` marks
  **dropped** (multi-query, HyDE, MMR, small-to-big, contextual) are not graph nodes; their settings keep working inside `RetrievalService`, untouched.
- **The graph owns the whole turn**: rewrite, retrieve, grade, reformulate, generate. Storing the turn, the sources and the SSE framing stay in the route.
- **Structure:** the graph lives in a new top-level `app/graph/` package (`state.py`, `nodes.py`, `graph.py`), following chapter 3 of the maintainer's LangGraph-Langfuse guide. This is a deliberate exception to rules 1 and 2 of `.claude/rules/api-project-structure.md`, recorded in ADR-148 and rule 6.
- **Delivery:** two draft PRs, R0-R3 then R4-R6 (plan, Delivery).
- **LangGraph is the chat path, always** (maintainer, 2026-12-23): no setting switches LangGraph itself on or off. `CHAT_CORRECTIVE` switches only the corrective behaviour: with it off the graph runs `rewrite`, `retrieve` and `generate` with a grader that accepts everything and no retry, which is today's chat.

## Scope
In: the setting, the grader and the reformulator (local `qwen3:8b`, temperature 0), the graph, the route using it, the trace, the eval wiring (so 6.10.a can
run the real chat path), docs and an ADR.
Out: measuring the technique (6.10.a); a tool-calling agent; making it a default or changing the baseline (hybrid as default is its own ticket); a
second model or a checkpointer (no LangGraph persistence: the history stays in `ChatHistoryService`); web search or any non-local fallback (P1); changing
`RETRIEVAL_MAX_DISTANCE`, `top_k`, the prompt, the golden dataset or run 0; GraphRAG (6.11).

## Acceptance criteria
- [ ] AC1 With `CHAT_CORRECTIVE=false` (the default) `/chat/stream`, now served by the graph, gives the same events, errors and stored rows as before the change, with one deliberate refinement of ADR-117 (see AC7): a chat model that is down before its first token is now a 503, not a 200 with an `error` event: the existing chat tests pass unchanged, no grader or reformulator call is made, and the search, the prompt and the model call are run 0's.
- [ ] AC2 With it on, a question whose first chunks the grader accepts is answered from them, with one search and one grading call.
- [ ] AC3 When the grader rejects the chunks, the question is reformulated and searched again, at most `CHAT_CORRECTIVE_MAX_RETRIES` times; the next attempt's chunks are graded the same way.
- [ ] AC4 When the attempts are used up without an accepted set, the answer is the fixed "not found in the docs" text, the chat model is not called, and no source is listed (P3).
- [ ] AC5 A search that returns no chunk (distance limit) skips grading and counts as a rejected attempt.
- [ ] AC6 Tokens, then `sources`, then `done` (or `token`s and one `error`) arrive in the same event shapes as today; the turn is stored before `sources` as today (ADR-124).
- [ ] AC7 A grader, reformulator, search or model that is down before the first token is a 503 with no stream; after it, an `error` event. No fallback to an ungraded answer or the raw question.
- [ ] AC8 The question, chunks and answer never reach a log line (D8); the trace's `retrieval` step covers all attempts and records how many there were.
- [ ] AC9 The loop cannot run forever: the graph's recursion limit is set from the retry setting.
- [ ] AC10 An eval run records `corrective` and its retry limit in its settings; with it off `scores.json` and `baseline.json` keep their bytes and `test_baseline_frozen.py` passes.
- [ ] AC11 The setting together with `CHAT_QUERY_REWRITE` works: the rewrite runs once, before the first search; the reformulator takes the standalone form as its input.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Grader or reformulator reply unparsable or empty | `...Unavailable` on the first one, no retry, as `QueryRewriter` and `QueryExpander` do: a 503 before the first token | plan, as 6.3/6.4 |
| Reformulation equals a query already tried | not an error: the reformulator returns it, the graph does not search again and ends the loop as exhausted ("not found") | plan |
| Client leaves mid-stream | the graph's stream is closed with the model's, as `stream_answer` does today | plan |
| Off-topic question | every attempt is rejected or empty, so "not found" after `max_retries` + 1 searches, costing grading calls (a latency cost, measured in 6.10.a) | spec |

## Open questions, with the assumed answer
| # | Question | Assumed answer | Needs a human? |
|---|----------|----------------|----------------|
| 1 | Does the grader judge each chunk or the set? | The set, one call, "do these chunks contain what is needed to answer?": one call per attempt keeps latency and memory down (P4) | yes, at approval |
| 2 | `CHAT_CORRECTIVE_MAX_RETRIES` default | 2 (so 3 searches at most), range 1 to 3 | no |
| 3 | Does reranking take part? | Only if `RETRIEVAL_RERANK=true` (off, maintainer decision of 2026-12-18); the graph does not switch it | no |
| 4 | Do LangGraph and Python 3.14 work together? | Unknown: R0 tests it before any code | yes if not |
