# RAG-6.4 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-18

Pattern followed: `api/app/services/chat/query_expander.py` and `docs/features/RAG-6.3/plan.md` (both on `feat/RAG-6.3-multi-query`, PR #35: an optional
local-model collaborator behind a `Protocol`, structured reply at temperature 0, `from_settings` returns it or `None`, built once in `app/main.py`,
a lost model is an `...Unavailable` mapped to a 503 with no fallback, ADR-135/137); `api/app/services/chat/chat_history.py` (short sessions, owner checks);
`api/app/services/eval/dataset_reviewer.py` and `api/app/schemas/eval/golden_dataset.py` (the dataset file and its corpus check). No new pattern; the ADR records a technique.
Branch: `feat/RAG-6.4-query-rewriting`, **created after RAG-6.4.0 is merged**. PR #35 (6.3) is merged (b79f0e7), so the precedent files are on `main`.
**Precondition RAG-6.4.0** (maintainer's decision, 2026-12-18): `RetrievalService` is first split into one strategy class per technique, as its own chore PR (`docs/features/RAG-6.4.0/`). 6.4 adds nothing to `retrieval.py`; query rewriting stays in `ChatService` because only the chat has history, and is not a retrieval strategy. File paths below that name `retrieval.py` are read from the new layout after 6.4.0.

## Contract changes
- boundary: none. `/chat/stream` keeps its request, events and errors; `/search` is untouched; `api/openapi.json` unchanged.
- data: no migration. New file `api/eval/multi_turn_dataset.json`. `golden_dataset.json`, `scores.json`, `baseline.json` must not change (AC8).
- config: `CHAT_QUERY_REWRITE` (bool, default false), `CHAT_REWRITE_HISTORY_TURNS` (1 to 5, default 3). Neither is in run 0's frozen list.
- signature: `ChatService.__init__` gains an optional `rewriter`; a new `ChatService.standalone_question(question, turns)`; `get_chat_service` and `app/main.py` build and pass it;
  `ChatHistoryService.recent_turns(account_id, session_id, n)` is new. A mismatch of the setting and the rewriter raises `RuntimeError` at wiring, as the reranker does (ADR-136).
- generated output: none; `api/openapi.json` is never regenerated here (protected path). AC9 is shown by `uv --directory api run pytest tests/unit/test_openapi_stale.py` and `git diff --exit-code api/openapi.json`.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before any code (S)
- files: `docs/features/RAG-6.4/verification.md` only.
- executed how: 5 hand-made two-turn chats about the NestJS docs (not the golden dataset); the real `qwen3:8b` through
  `ChatOllama(temperature=0, reasoning=False).with_structured_output(...)`; record the rewrites, the time of a call, unusable replies in 10 calls, and `ollama ps` (P4).
  Also run the 5 follow-ups raw and rewritten through `POST /api/v1/search` and note whether the right file moves up (read by a person, not a result).
- gate: more than 2 unusable replies in 10, or a second model copy in memory: stop and report (B4).

### R1 — Settings (S)
- files: `api/app/config.py` (change: two settings and their ranges), `api/.env.example`, `api/.env.development.example` (change: commented defaults).
- layer: config.
- test: `api/tests/unit/test_config.py` (change: defaults off and 3; 0 and 6 refused).
- executed how: `Settings()` printed in the `api` container with and without the variables.

### R2 — `QueryRewriter` (M)
- files: `api/app/services/chat/query_rewriter.py` (new: `QueryRewriter(model, history_turns)`, async `rewrite(question, turns) -> str`, a static `clean(reply)` for AC5,
  a `Protocol` for the model, `QueryRewriteUnavailable`, a class-constant prompt that names the NestJS docs (R0 of 6.3 found a neutral prompt drifts off-corpus), answers cut to 400 characters,
  the text never logged; static `from_settings(settings)` returns it or `None` on `create_chat_model(settings, temperature=0)`).
- layer: service (a class, `api-service-classes.md`).
- test: `api/tests/unit/test_query_rewriter.py` (new, a hand-written fake model): cleaning (label, quotes, extra lines); a reply over 2000 characters is cut (AC5); a stored answer over 400 characters is cut in the prompt (own test); empty, malformed and unreachable each raise
  `QueryRewriteUnavailable`; the prompt holds the turns and the question and nothing else; answers are cut.
- executed how: the real rewriter on the R0 conversations in the `api` container, read by a person.
- risk: structured-output API shape: check with Context7 and the installed `langchain-ollama` source first (D4).

### R3 — Read the last turns of a chat (S)
- files: `api/app/services/chat/chat_history.py` (change: `recent_turns` returns the last `n` question/answer pairs, oldest first, for a live chat of this account, no sources, using `_database()`;
  a small frozen dataclass `StoredTurn`).
- layer: service, Postgres.
- test: `api/tests/integration/db/test_db_chat_history_service.py` (change, new tests): order and count; fewer turns than `n`; another account's chat and a deleted chat are `NotFoundError`; a lone question
  with no stored answer is not returned.
- executed how: covered by R4's run through the real route.

### R4 — The rewrite step in the chat path (M)
- files: `api/app/services/chat/chat.py` (change: optional `rewriter`; `standalone_question(question, turns)` returns the question untouched when there is no rewriter or no turn, else the rewrite),
  `api/app/routers/chat.py` (change: `retrieved_turn` reads `recent_turns` only when `session_id` is set and the rewriter is on, after `require_session`, then retrieves with the standalone question; the trace, `ChatTurn.question`
  and the stored turn keep the original; `QueryRewriteUnavailable` maps to `ServiceUnavailableError`), `api/app/main.py` and `api/app/dependencies.py` (change: build once, pass in),
  `api/tests/utils/` (change: a `FakeQueryRewriter`).
- layer: service, route, provider.
- test: `api/tests/unit/test_chat_service.py` (change: AC1 and AC2 never call the rewriter; AC3 retrieval gets the rewrite; the distance check reads its chunks); `api/tests/integration/http/test_http_chat_stream.py`
  (change: AC3 two turns, the second searched with the rewrite; AC4 the stored second question is the original and the prompt holds the original; AC6 a raising fake is a 503 with no stream byte and no text in the log;
  AC7 another account's chat is a 404 with the fake uncalled); `test_retrieval_provider.py`-style wiring test (setting on without a rewriter raises).
- executed how: stack up with `CHAT_QUERY_REWRITE=true` set as R4 of 6.3 did (a one-off `api` container, nothing edited in `api/.env.development`); sign in, ask a covered question, then a follow-up on the same
  `session_id`; compare the sources with the setting off; an off-topic follow-up still answers "not found in the docs"; Ollama stopped gives a 503; logs searched for question text (D8); `ollama ps` (P4).
- risk: the baseline path in `retrieved_turn` changes; AC1 is guarded by the existing chat tests passing unchanged and by the same `chunk_id` lists for 5 questions before and after.

### R5 — The multi-turn test set (M)
- files: `api/app/schemas/eval/multi_turn_dataset.py` (new: strict models, `MultiTurnCase` with `id` `m001`.., `history` of 1 to 3 `{question, answer}`, `question`, one `GoldenSource` reused from `golden_dataset.py`, a `meta` with the
  corpus digest), `api/app/services/eval/multi_turn_dataset_file.py` (new: read and write, as `golden_dataset_file.py`), `api/app/services/eval/dataset_reviewer.py` (change: only if the source check can be shared by a small public method; a bigger
  refactor stops the work, B4/C1), `api/app/cli/` (new module `review_multi_turn_dataset.py`, one module per command) and `app/cli/__init__.py` (change: `--review-multi-turn-dataset`), `api/eval/multi_turn_dataset.json` (new, 12 hand-written cases from the corpus).
- layer: schema, service, cli, data.
- test: `api/tests/unit/test_multi_turn_dataset.py` (new: valid file parses; an unknown key, a history over 3, a missing source and an empty history are refused; no pronoun heuristic: whether a follow-up needs its history is a person's judgement, recorded in `verification.md`),
  `api/tests/unit/test_cli_review_multi_turn_dataset.py` (new: exit 0 on a good file, 1 on an excerpt not in the corpus, on made-up files), and a unit test that the committed file parses.
- executed how: `./fetch-corpus.sh` if the corpus is missing, then `uv --directory api run python -m app.cli --review-multi-turn-dataset`: exit 0, every excerpt found; `git diff --stat` shows the three frozen files unchanged (AC8).
- risk: hand-writing 12 good cases is the slowest step; the review command is the guard. The meaning of each case (does the follow-up really need its history?) is judged by a person.

## Docs to update in this PR
- [ ] docs/features/RAG-6.4/spec.md (acceptance criteria checked off) and `verification.md`
- [ ] docs/ARCHITECTURE.md (flow 5: the step before retrieval and that earlier turns still do not reach the prompt; layout: `eval/multi_turn_dataset.json`; boundary "API to Ollama": one more small call per follow-up when on)
- [ ] docs/DOMAIN_GLOSSARY.md (Query rewriting, Standalone question, `QueryRewriter`, Multi-turn case)
- [ ] docs/decisions/ADR-139 (technique, rewrite only with history, chat path not `RetrievalService`, original question in prompt and storage, distance to the rewrite, no fallback, hand-written set)
- [ ] docs/RUNBOOK.md (turning it on, what a 503 from it means, the review command); docs/EVALUATION.md (one line: 6.4.a will run it on the multi-turn set; no scores)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The 8B model rewrites badly (drops the subject, answers instead of rewriting) | the technique shows nothing, or 503s | R0: 10 calls and a read of the 5 rewrites |
| The answer prompt keeps the original follow-up, so the model may still answer a vague question from good chunks | answer quality not improved while retrieval is | R4 run reads one answer; the choice is open question 1 for a human |
| A baseline path change in `retrieved_turn` moves run 0 (P2) | silent regression | the existing chat tests unchanged, same chunk ids before and after for 5 questions |
| Extra latency and a third loaded call for every follow-up | slower chat | R4 timing, reported not gated |

## Assumptions
- The spec's open questions 1 to 5; question 1 is the one a human should glance at.
- Complexity: R0 S, R1 S, R2 M, R3 S, R4 M, R5 M. Nothing exceeds a day; if R0 trips its gate, stop (F2).
- The multi-turn cases have one source each and are scored in 6.4.a with the same "right chunk contains the excerpt" rule (ADR-128); that metric code is 6.4.a's.
- Not verified here and left to 6.4.a: whether rewriting beats the previous best.
