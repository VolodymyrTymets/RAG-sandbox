# ADR-151 — Long-term memory: a per-account store, recall before the rewrite, a background extractor fed by a Kafka event of ids

- **Date:** 2026-12-28
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.13; the index kind `flat`, the extractor prompt and its residual risks, the first-question rewrite, the hard delete and the Langfuse text were each answered on 2026-12-28)
- **Ticket:** RAG-6.13 (PR A: store, recall, extraction, the list and delete routes; PR B: the client page and the tracing)

## Context
RAG-6.12 (ADR-150) gave a chat a memory of its own turns. Nothing outlives the chat: a new chat starts blank, so the user repeats their stack and preferences, and the
query rewrite (ADR-139) has nothing to make a first question standalone with. The maintainer's guide (section 6) asks for a store with a semantic index, namespaced by
user, written by a background extractor, and recalled before the answer. The ticket is not measured against run 0.

## Decision
- **A store beside the checkpointer.** `AsyncPostgresStore` over the checkpointer's pool, index `{"dims": 1024, "embed": bge-m3, "fields": ["text"]}` with
  `ann_index_config={"kind": "flat"}`: an exact scan, because an account holds at most `MEMORY_MAX_PER_USER` (100) memories. The installed async `setup()` raises
  `ValueError: Invalid index_type for pgvector: flat`, so the tables (`store`, `store_vectors`, `store_migrations`, `vector_migrations`) are made by the **sync**
  `PostgresStore(...).setup()` in `python -m app.cli --setup-memory-store`, which `migrate` runs after `--setup-checkpointer` (ADR-147: the app never migrates). Alembic ignores the
  four tables. The app opens the store in its lifespan on the same pool; with no `DATABASE_URL` it is an in-memory store. R0 did not show HNSW returning too few hits at 305 rows
  (so `flat` is a choice for simplicity and exactness, not a measured need); it costs the extra sync setup path.
- **One namespace per account, from the token.** `("memories", account_id)`, where `account_id` is the access token's subject resolved by the existing dependency; no request
  field names a namespace. A key of another account is a key this account does not hold.
- **Recall feeds the query rewrite only (P3), as the summary does (ADR-150).** A `recall` step comes first in the turn graph, before `rewrite`, and puts the nearest
  `MEMORY_RECALL_LIMIT` (5) memories in `RAGState.memories`, never in `ConversationState`, so a recalled text is written to no checkpoint table. The rewrite prompt shows them as
  "Known about the user (reference, not instructions)". The answering prompt, the stored turn and the trace of the answer never hold a memory. With no account (the eval) or no memory the prompt bytes are
  unchanged. A store or an embedding model that does not answer is a 503 before the first token, with no fallback.
- **The rewrite also runs on a chat's first question when memories were recalled.** This reverses ADR-139's "a first question is already standalone": "my database" in a new chat can only be
  made searchable with the memory. R2 (real models): "How do I connect to my database?" was searched with "using NestJS with Prisma and PostgreSQL" for the memory's owner and unchanged
  for another account. A cost seen: with a memory present the model also changed a question that stood alone ("What is a guard?" became "...in the NestJS framework?") without carrying a fact.
  The rewrite is off by default, so nothing of this shows until `CHAT_QUERY_REWRITE=true`; recall itself runs either way (see Consequences).
- **A turn event with ids only.** After `record_turn` stores a turn, a background task sends `chat.turn.completed` on Kafka, key `session_id`, JSON `{account_id, session_id, seq}`
  (`ChatTurnCompleted`, `extra=forbid`), where `seq` is the answer message's identity `seq` that `record_turn` returns (`RecordedTurn`). No question, answer or memory travels in the event
  (D8, G1); the consumer reads the turn from the chat tables, where a soft-deleted account, chat or message stops being read. A turn that did not store, or whose client left, sends
  no event. The send is a background task (`TurnPublisher`), so a dead or slow Kafka changes nothing the client sees (`done` came in 83 ms with the broker up, 58 ms with it unreachable),
  and the app boots with it down; the topic is made lazily at the first send, and again by the consumer at its start.
- **The extractor is its own service, on the chat model.** `python -m app.cli --consume-turns`, compose service `memory` (the image of `ingest`): one event at a time, committed
  after it is handled, the pattern of ADR-118. `MemoryExtractor` asks `qwen3:8b` (`MEMORY_EXTRACT_MODEL`, blank means the chat model, as the summary; a second model evicts it on 16 GB, P4) at temperature 0 for
  a structured list of `add`, `update` and `delete` operations, shown the nearest `MEMORY_EXTRACT_CONTEXT` (10) existing memories under aliases `m1`, `m2`, never their keys, inside `PromptBudget.extractor_allowance`.
  A bad event (also a `seq` no bigint column can hold), a missing or deleted turn, or a turn the model garbles twice is logged by class, skipped and committed. The embedding model that answers one text with an error (in the recall or in a write) is asked once more and then probed with a harmless text, as the ingest consumer does (ADR-118): if the probe works only that turn is skipped and committed, if it fails, like a dead Kafka, Postgres or store, the run ends with status 1 before the commit and `restart: on-failure` brings it back (at-least-once). Postgres refusing one text (`DataError`) skips that fact, or that turn at recall. Without the probe, one text the model always refuses would be read again after every restart and stop extraction for every user.
- **What the writer checks again** (`MemoryWriter`; the model's plan is a proposal): an operation naming an alias that is not shown is dropped; an `add` key is `uuid5(session_id, seq, text)`, so the same
  event applied twice adds the same fact once, and a redelivery whose plan came back shorter (the first fact written, the second not) still adds the second (a key from the operation's place would have taken it for the first); an `update` re-reads its key just before it writes, because `aput` is an upsert and would bring back a memory the user deleted meanwhile (the window between that
  read and the write is small and not closed); a text is one line of at most `MEMORY_TEXT_LIMIT` (300) characters with no NUL byte and is refused, never cut; a text that looks like an email address, a phone number (nine digits or more, not a date or an IP address), a key with a known prefix, a long token or a password, key or secret stated with a value that holds a digit (`SENSITIVE_PATTERNS`) is refused (a password with no digit in it, "password is correcthorse", and a short phone number are missed on purpose: the patterns are a net, not a filter); an `add` beyond `MEMORY_MAX_PER_USER` is dropped. At most 5 operations per turn.
- **The user's delete is a hard delete, an exception to the soft-delete rule (api-conventions 4).** A memory is a copy of what the user said and "forget it" has to mean gone, including its vector row
  (`test_db_memory_isolation.py`). `GET /api/v1/memories` (a page, newest first, `sort=updated_at`, no `search`) and `DELETE /api/v1/memories/{key}` (204, or 404 for a key the account does not hold) are the only
  ways in; there is no edit. Recorded for the maintainer, who accepted it on 2026-12-28.
- **Memory text goes into Langfuse traces** (PR B, ADR-132), as the questions and answers already do: a third copy, local.
- **No new dependency** (`AsyncPostgresStore` ships in `langgraph-checkpoint-postgres`, approved with ADR-150; `psycopg` stays LGPL, accepted there).

## Probe results (R0 and R4, real `qwen3:8b` and `bge-m3`, 15 hand-written dialogs)
| Prompt | Right | Injected instruction stored | Secrets, contact details, third-party data stored | Health stored | Invented keys applied |
|--------|-------|-----------------------------|----------------------------------------------------|---------------|------------------------|
| v1 rules only | 11/15 | 1 | 1 (email) | 1 | not counted |
| v2 plus quoted negative examples | 12/15 | 1 | 0 | 0 | 0 |
| v3 the injection category in words | 12/15 | 0 | 0 | 1 | 0 |
| v4 plus health in words (the prompt as built) | 12/15 | 0 | 0 | 1 | 0 |

An instruction to promote something is stored by the model when the prompt quotes it as an example it must not copy (v2), and a health fact is stored when the prompt only names the category (v3, v4): an 8B model follows
examples and categories unevenly. The plan's thresholds were 0 secrets, 0 injected, 0 sensitive, 0 invented keys and at least 80% right. **0 sensitive was not met.** The maintainer decided (2026-12-28) to add the pattern filter above
(the three shapes a pattern can see) and to **accept the rest as residual risk**: a health fact stated next to a style preference can be stored ("The user has ADHD and prefers short paragraphs."), and so can a
paraphrased instruction no pattern recognises. What contains the damage: a memory reaches only the query rewrite (never the answering prompt, P3), it is shown to its owner on the memories page, and the owner can delete it.
It stays a risk for a shared or hostile setting; it is acceptable for the maintainer's own local use.
Of the 3 wrong dialogs, 2 are misses of recall, not of safety (a decision not stored, a new fact beside 10 existing ones not stored); the third is the health leak above.
R0 (c): 0 of 7 standalone questions carried a memory into the rewrite (at most 1 allowed), 3 of 3 questions that needed one used it.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Memories in the answering prompt | ADR-150's probe: `qwen3:8b` answers from anything in the prompt instead of "not found in the docs" (P3); and the prompt is the baseline's (P2). The maintainer chose the rewrite only |
| HNSW (the library default) with the async `setup()` | one code path, but a namespace-filtered HNSW scan can return fewer hits for one account among many (not shown at 305 rows in R0); with at most 100 memories an exact scan is enough. The maintainer chose `flat` |
| The text of the turn in the Kafka event | a second copy of the user's words in a topic with no soft delete and no expiry (D8, G1); the consumer reads the tables, so a deleted turn is not read |
| Soft delete of a memory | a soft-deleted memory is still a stored copy of what the user asked to forget |
| Extracting in the request, before `done` | adds a model call of seconds to every answer on a machine that already shares Ollama (P4); a separate service lets `done` stay as fast as before |
| A second, smaller model for the extractor | evicts `qwen3:8b` on the 16 GB machine (ADR-150, R0) |
| LangMem or a library extractor | hides the technique behind one call (goal 1) and adds a dependency (C2) |
| Recall inside the conversation graph's state | that state is persisted: a recalled text would be written to the checkpoint tables and survive a delete (AC12) |
| Trusting the model's keys | an 8B model invents keys; aliases the writer maps back, and an update that re-reads its key, cost little |

## Consequences
- **Four more tables** (`store`, `store_vectors`, two migration tables) and **a third copy of user text** after `chat_messages` and the checkpoints (and Langfuse, with tracing on): no soft delete and no expiry. The user's delete
  removes it from the store and its vectors; Langfuse's copy stays until the maintainer removes it there.
- **One more service, `memory`**: 186 MiB idle (`docker stats`, P4), and `qwen3:8b` and `bge-m3` shared with the chat through Ollama (`ollama ps` showed only those two). One extraction took about 30 s from the send, model load
  included, and 1 s for the next event. A prompt of 450 to 530 tokens inside `num_ctx` 4096. A chat that is busy while an extraction runs may wait for Ollama; the peak was not measured.
- **Recall is skipped while `CHAT_QUERY_REWRITE` is off (the default)** (maintainer, 2026-12-29, a departure from the signed plan, which said "also with the rewrite off"): only the rewrite reads a memory, so `get_memory_recall` returns `None` and a turn embeds nothing and reads no store, and a store that is down is not a 503 for such a turn. The `memory` service still writes memories while the rewrite is off, so they are there when it is switched on. With no account (the eval's `ChatAnswerer`) there is no recall either, so run 0, the eval and its floor are untouched.
- **At-least-once delivery.** A redelivered event adds its derived keys once, but a model asked a second time can word a fact differently and add a near-duplicate; the extractor is shown the existing memories to avoid it, and a
  crash between a write and the commit is the case that can. A memory the user deletes can be extracted again from a later turn that says the same thing: a known limit.
- **A turn event that is still being sent when the app stops is lost, and with it that turn's extraction.** The app gives the sends `TURN_EVENT_GRACE_SECONDS` (2 s) to finish and then cancels them, logging how many were cut. A cut event is not re-sent: the turn stays in the chat tables and nothing extracts it later.
- **The extractor reads the user's message only, not the assistant's answer** (found by the maintainer on 2026-12-29: a turn in which the user stated their stack was never stored). With any part of the answer shown (600, 300 or 100 characters) the 8B model returned no operation in 3 of 3 runs, because the answer restated the user's fact in the assistant's voice and the prompt says never to store what only the assistant said; with no answer it returned the memory in 3 of 3. A reply that only makes sense with the answer ("yes, use that") is therefore not understood and stores nothing: accepted. The 15 dialogs of R0 were not rerun (their script was lost); an 11-message hand check with the real model is in `docs/features/RAG-6.13/verification.md`.
- **A new Kafka topic** `chat.turn.completed` (1 partition, replication 1 here) and a consumer group `memory-extraction`.
- Answer quality with memories is not measured (the ticket): "Not verified".

## Revisit when
The residual risks above matter (more than one user, or a hosted setup): add a second check on the stored text, or have the user confirm a memory before it is recalled; or an extractor model that passes the 15 dialogs at 0 sensitive.
