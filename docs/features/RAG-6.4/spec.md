# RAG-6.4 — Query rewriting from the chat history

## Problem
A follow-up question ("And how do I test it?") is searched as it stands. It has no subject: its embedding sits far from any passage, and the chat
answers "not found in the docs" or gives a wrong chunk. The history is stored (RAG-4.4, ADR-124) but "earlier turns are not put in the prompt",
and nothing reads it for the search. The scope doc has only the title and "needs: conversation history (4.4); multi-turn test questions".

## Goal / business value
Goal 1 (learn the technique: the local model turns a follow-up and its history into a standalone question) and goal 2 (the technique is measured
in 6.4.a on questions that need it). This ticket builds it, makes it switchable and builds the multi-turn test set; it does not measure it.
All local (P1): the rewrite comes from the `qwen3:8b` already in Ollama, no second model (P4).

## Scope
- in: a `QueryRewriter` (local chat model, temperature 0, structured reply); a read of the last turns of a chat; a step of the chat path that
  rewrites the question when `CHAT_QUERY_REWRITE` is on and the chat has earlier turns; the multi-turn test set (schema, file, review check);
  ADR, glossary, architecture, runbook and evaluation lines.
- **out (explicit):**
  - The eval run, its row in `EVALUATION.md` / `scores.json`, and any `RunSettings` field (6.4.a, a separate PR, P2).
  - Earlier turns in the answer prompt, the chat prompt, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE`, every frozen setting, the golden dataset.
  - `/search` (it has no chat), multi-query (6.3), HyDE (6.5), Langfuse spans for the rewrite, the client (no UI change).
  - A new runtime dependency, a compose service, a second model, a cloud model.

## Acceptance criteria
- [ ] AC1 Given `CHAT_QUERY_REWRITE` unset or false, then the chat searches the question as it does today and the model is not called for a
      rewrite; `/search` is unchanged either way.
- [ ] AC2 Given it is on and the chat has no earlier turn (no `session_id`, or a chat with no stored turn), then the question is searched as it
      is and the model is not called.
- [ ] AC3 Given it is on and the chat has earlier turns, then the last `CHAT_REWRITE_HISTORY_TURNS` (1 to 5, default 3) turns and the
      question go to the model, and retrieval, the distance check ("not found in the docs", P3) and the sources use the standalone question.
- [ ] AC4 The answer prompt, the stored question and the trace keep the user's original question; the rewrite is never stored.
- [ ] AC5 The reply is cleaned (one line, quotes and a leading label dropped, at most 2000 characters); an empty or unparsable reply is an error.
- [ ] AC6 Given it is on, history exists and Ollama cannot be reached or the reply is unusable, then the request is a 503 `SERVICE_UNAVAILABLE`
      before any stream byte, with no fallback to the raw question (P2). Neither the question, the history nor the rewrite is logged (D8).
- [ ] AC7 A chat that is not the caller's is still a 404 and no model call is made.
- [ ] AC8 `api/eval/multi_turn_dataset.json` holds 10 to 15 hand-written cases (history of 1 to 3 turns, a follow-up that does not stand alone,
      one source with an excerpt); a check finds every excerpt in the corpus and in a chunk, as the 5.2 review does. `golden_dataset.json`,
      `scores.json` and `baseline.json` are byte for byte unchanged.
- [ ] AC9 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass; `api/openapi.json` is unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A question that already stands alone, with history | the model may return it unchanged; accepted | assumption |
| The model answers with an explanation, not a question | cleaned to its first line; empty after cleaning is an error (AC5, AC6) | assumption |
| A long stored answer | cut to 400 characters in the model's input | assumption |
| History holds a "not found in the docs" answer | passed as it is stored | assumption |
| Soft-deleted chat | `require_session` refuses it (404) before the read | ADR-124 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Does the answer prompt get the standalone question or the original? | the original (AC4): the prompt is frozen by review (P2) | yes, a glance |
| 2 | The distance of a chunk: to the standalone question or to the original? | the standalone one: the original has no subject, so its distance says nothing | no |
| 3 | Where does the step live: `RetrievalService` or `ChatService`? | `ChatService`: only the chat has history; `RetrievalService.search` keeps its signature | no |
| 4 | Is the multi-turn set hand-written or drafted by the model? | hand-written (12 cases), checked against the corpus; the 8B model's drafts needed a full review in 5.2 | no |
| 5 | Base branch? | `main` after RAG-6.4.0 (the strategy split of `RetrievalService`) is merged; PR #35 (6.3) is already merged | decided by the maintainer |
