# ADR-139 — Query rewriting: a follow-up is made standalone before the search, in the chat path

- **Date:** 2026-12-18
- **Status:** accepted; amended by ADR-140 (no `RunSettings` field, no history-aware answer path); a chat's first question is rewritten too when memories were recalled for it (ADR-151, RAG-6.13), which reverses "already standalone" for that case; the read of the stored turns is replaced by the conversation state of ADR-150 (the last-N slice, `ANSWER_LIMIT` and the 503 are unchanged)
- **Deciders:** maintainer (signed plan of RAG-6.4, re-signed after the 6.4.0 layout change)
- **Ticket:** RAG-6.4

## Context
Each chat turn is searched alone (ADR-124: earlier turns are not put in the prompt). "How do I apply it to a single controller?" has no subject, so its embedding lies far from any passage: in the R0 experiment the raw follow-up found its file in the top 3 for 1 of 5 hand-made chats, its rewrite for 4 of 5 (`docs/features/RAG-6.4/verification.md`). The technique is off by default, so run 0 and its floor stay valid (P2); whether it helps the score is measured in 6.4.a, not here.

## Decision
- **Where:** `QueryRewriter` (`app/services/chat/query_rewriter.py`), used by `ChatService.standalone_question`. Not a retrieval strategy (ADR-138): it needs the chat history, which `RetrievalService` and `/search` do not have.
- **What it does:** with `CHAT_QUERY_REWRITE=true` and at least one earlier turn, `qwen3:8b` (temperature 0, structured reply `{question}`, the client of the query expander) gets the last `CHAT_REWRITE_HISTORY_TURNS` (1 to 5, default 3) turns and the follow-up, and returns it as one standalone question. A stored answer is cut to 400 characters in the prompt; the reply is cleaned to one line of at most 2000 characters, without quotes or a leading label.
- **Only the search reads the rewrite.** The retrieval, the "not found" distance check (the distance is to the rewrite's embedding) and the sources use it. The answer prompt, the stored turn and the trace keep the user's own question: the stored chat must read as the user wrote it, and the prompt is frozen by review (P2). Earlier turns still do not reach the prompt.
- **Always built, an empty state when off (ADR-138).** `QueryRewriter(None, 0)` gives the question back, calls nothing and has `history_turns == 0`, so the route reads no history and runs no extra query for the baseline. `ChatService` takes `rewriter: QueryRewriting | None = None` (a `Protocol` with `history_turns` and `rewrite`, as `QueryExpanding`) and builds the empty one itself.
- **No fallback.** A model that cannot be reached, a reply that does not parse or is empty is `QueryRewriteUnavailable`, which `ChatService` maps to a 503 `SERVICE_UNAVAILABLE` before any search and before the trace starts. A quiet fall back to the raw question would let a measured run measure something else (P2; the same rule as ADR-135 and ADR-137). The log names the error class, never the question, the history or the rewrite (D8).
- **Order in the route:** `require_session`, `recent_turns`, the rewrite, then the trace starts with the original question, then the retrieval. So a chat of another account is a 404 before any model call, and the trace's `retrieval` time does not include the rewrite.
- **Settings:** `CHAT_QUERY_REWRITE` (false) and `CHAT_REWRITE_HISTORY_TURNS` (3); named `chat_*`, not `retrieval_*`, because `/search` has no history. Not in run 0's frozen list; not in `RunSettings` (ADR-140: 6.4.a added no field).
- **A multi-turn test set**, `api/eval/multi_turn_dataset.json` (12 cases, written by hand, `reviewed: false` until a person reads each), with its own schema and `--review-multi-turn-dataset`. Separate from the golden dataset, which is frozen and whose questions all stand alone (P2).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| The rewrite inside `RetrievalService` as a fourth strategy | the service has no history; it would have to take one only for this |
| The rewrite also in the answer prompt | changes the frozen prompt and what the user sees; one change per run (P2) |
| Fall back to the raw question when the rewrite fails | hides a failure and makes a run measure a mix |
| Rewrite every question, with or without history | an extra model call with nothing to resolve; the first question of a chat is already standalone |
| Add follow-up cases to the golden dataset | it is frozen (P2) |

## Consequences
- One more chat-model call (1 to 2 s warm on the development machine) for each follow-up while the setting is on, and none while it is off; no second copy of the model in memory (`ollama ps`), so P4 holds.
- A follow-up that already stands alone is rewritten too, since the model is only told to return it unchanged; whether that costs anything is for 6.4.a.
- The eval's `ChatAnswerer` calls `ChatService.retrieve`, which this ticket does not change, so run 0's answer path is untouched; 6.4.a did not give the answer path a history (ADR-140): its run is retrieval only.
- Placement amended by ADR-141 (RAG-6.5.0): the rewriter is `app/services/retrievals/query_rewriting/query_rewriter.py`. It is still not a retrieval strategy, as decided above.
