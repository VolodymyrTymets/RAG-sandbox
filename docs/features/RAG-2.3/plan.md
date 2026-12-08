# RAG-2.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Signing also approves updating three existing tests for a third revision, nothing removed or loosened, each changed
line marked `# WHY: RAG-2.3 third revision`: `tests/unit/test_initial_revision.py` and
`tests/unit/test_revision_documents_chunks.py` (head assertion only; the chat tables are excluded from the comparison
in `test_initial_revision.py` through `LATER_TABLES`), and `tests/integration/db/test_db_migrations.py` (versions, AC2 test of 2.2 steps down
with chat tables present). Same method as RAG-2.2.

Pattern followed: `api/app/models/chunk.py` and `document.py` (snake_case table, `IdMixin` + `SoftDeleteMixin`, own
`created_at`, FK with `RESTRICT`/`CASCADE`, indexes in `__table_args__`), `api/migrations/versions/0002_documents_chunks.py`
(frozen, names written out, rollback docstring), `tests/integration/db/test_db_chunk_models.py` (real Postgres) and
`tests/unit/test_document_models.py` / `test_revision_documents_chunks.py` (offline shape tests). No new pattern, so no
new dependency and no ADR for the pattern; ADR-113 records the choices (join table, text role).
Branch: `feat/RAG-2.3-chat-schema`.

## Contract changes
- data: three new tables in revision `0003_chat` (additive; `alembic upgrade head`, no reset). Rollback
  `downgrade 0002_documents_chunks` drops them and all stored conversations.
- boundary: none. No route or Pydantic schema, so `api/openapi.json` is not regenerated; `test_openapi_stale.py` in the unit gate
  shows it is current.
- dependency: none.

## Tables (what R1 builds)
- `chat_sessions`: `id`, `account_id` (FK `"Account".id`, RESTRICT), `title` (null), `deleted`, `created_at`,
  `updated_at`; index `chat_sessions_account_id_idx`.
- `chat_messages`: `id`, `seq` (bigint, generated always as identity: the order, see ADR-113), `session_id` (FK RESTRICT), `role` (text, CHECK `chat_messages_role_check`), `content`,
  `deleted`, `created_at`; index `chat_messages_session_id_seq_idx`.
- `chat_message_sources`: `id`, `message_id` (FK RESTRICT), `chunk_id` (FK `chunks.id` RESTRICT), `rank` (int),
  `deleted`, `created_at`; unique `chat_message_sources_message_id_chunk_id_key`, index `chat_message_sources_chunk_id_idx`.

## Requirements (ordered, one commit each, the gate is green after each)

### R1 — Models and revision `0003_chat` (M)
One commit: models without a revision make `alembic check` red.
- files: `api/app/models/chat_session.py` (`ChatSession`), `api/app/models/chat_message.py` (`ChatMessage`,
  `ChatMessageSource`, `ChatMessageRole` StrEnum, used only to build the CHECK list; `role` is a plain `Text` column with one explicit named `CheckConstraint("role IN ('user','assistant')", name="chat_messages_role_check")`, never `Enum(..., native_enum=False)`, so Python does not reject the value before Postgres does), `api/app/models/__init__.py` (export, docstring),
  `api/migrations/versions/0003_chat.py` (frozen, imports nothing from `app`, rollback note), the three test files above
- layer: model and migration. Relationships: `ChatSession.messages` ordered by `seq`, `ChatMessage.sources` ordered by `rank`
- test (written first, fail, then pass): `tests/unit/test_chat_models.py` (snake_case names, FK `RESTRICT`, CHECK and
  unique index names, `role` values equal the CHECK in the revision), `tests/unit/test_revision_chat.py` (renders
  `0002_documents_chunks:0003_chat` offline, compares tables, columns, indexes, FKs with the models; downgrade drops
  the three tables and nothing else; frozen and imports nothing from `app`)
- new test in `test_db_migrations.py`, `test_stepping_down_to_0002_drops_only_the_chat_tables_and_keeps_rows` (AC6): insert
  an account, a document and a chunk; downgrade to `0002_documents_chunks`; assert tables, enums and indexes equal the
  head set minus the three `chat_` tables and their `chat_*` indexes, the three rows are still there and
  `alembic_version` is `0002_documents_chunks`; upgrade to head again and run `check`. It also asserts `foreign_keys` equal the head set minus those starting with
  `chat_` (so `chat_sessions_account_id_fkey` is gone and no other key). A new test needs no `# WHY`
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_migrations.py` (fresh container):
  upgrade and `alembic check` clean (AC1, AC5), and the new test above (AC6)
- risk: model and revision disagree on a name; caught by `alembic check` and the offline comparison

### R2 — Behaviour on real Postgres (S)
- files: `tests/integration/db/test_db_chat_models.py` (new; no app code)
- test: an account, a session, a user and an assistant message; two chunks linked with ranks 2 and 1; reading
  `message.sources` gives the chunk ids in rank order (AC2); an assistant message with no sources reads back with `[]`
  (AC3); parametrized (`ids=`) `IntegrityError` for unknown session, message, chunk, account, role `system` (sent as raw `text()` SQL so Postgres refuses it; assert the error names `chat_messages_role_check`), a
  `DELETE FROM chunks` of a linked chunk (`RESTRICT`), and the same chunk twice (AC4); a soft-deleted chunk keeps its source row (edge case); a user and an assistant message flushed in one transaction read
  back as `[user, assistant]` through `session.messages` (AC2b)
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_chat_models.py`. This is the
  "message row stores its source chunk ids" of the scope breakdown. The dev stack on the maintainer's persistent
  database is not started by the agent while `0003` can still change in review; the PR body gives the maintainer
  `docker compose up -d --build`, `\d chat_messages` and the way back (`alembic downgrade 0002_documents_chunks`).
  `pytest -m e2e` boots the image on a fresh database through `0003`

### R3 — Docs and ADR (S)
- files: `docs/decisions/ADR-113-chat-tables-and-message-sources.md` (join table over array/jsonb, text role with CHECK,
  message order by an identity column `seq` (not `created_at`: one transaction, one timestamp), soft delete on all three, account ownership, rejected alternatives, rollback cost), `docs/DOMAIN_GLOSSARY.md` (Chat
  session and message lose "planned": `ChatSession`, `ChatMessage`, `ChatMessageSource`; a `ChatMessageRole` row in
  the enum table: `user` = a question, `assistant` = an answer, `system` is never stored), `docs/ARCHITECTURE.md` (data
  truth lists the chat tables; "Planned" drops them), `docs/features/RAG-2.3/spec.md` (tick ACs)
- test: none; check is glossary terms equal the class names
- executed how: not applicable; read against the merged code

## Verification and evidence
- After each requirement and at the end: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`,
  `pytest -m "not db and not redis"`; then `pytest -m db` and `pytest -m e2e`.
- PR evidence: R1 model tests failing then passing, `alembic check` and up/down/up output; R2 the sources read back
  in rank order and the refused inserts; the AC6 test output (down to `0002`, rows kept, up again).
- Not verified, stated in the PR: the maintainer's persistent dev volume; query performance on large histories (no index
  beyond the foreign keys and `(session_id, seq)`); who may read a session (4.4).

## Docs to update in this PR
- [x] docs/features/RAG-2.3/spec.md (acceptance criteria)
- [x] docs/ARCHITECTURE.md (chat tables in Postgres; planned list)
- [x] docs/DOMAIN_GLOSSARY.md (Chat session, Message, source)
- [x] docs/decisions/ADR-113 (new)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| FK from `chat_sessions.account_id` to the PascalCase `"Account"` table needs quoting in the revision and in the offline comparison | R1 stalls | write `tests/unit/test_revision_chat.py` first and run `uv --directory api run pytest tests/unit/test_revision_chat.py`; it renders the revision offline |
| Three existing tests assume a fixed head; missing one leaves a red gate | R1 not green | run the full unit and db suites after R1 and fix by the `# WHY` pattern only |
| Join table reads awkward for 4.3, or scores are wanted per source for eval | 4.3/5.x need a new revision | accepted: additive columns later are cheap; ADR-113 says so |

## Deviations found while implementing
- Three more existing tests are closed lists of every table, foreign key or index, so they gained the chat names
  (additive, each line marked `# WHY: RAG-2.3`): `tests/unit/test_db_base.py`, `tests/unit/test_account_models.py`,
  `tests/integration/db/test_db_account_models.py`. The signature named three other test files; this is reported in the PR.

## Assumptions
- Message order is by `seq` (answered by the maintainer after the second gate round).
- Spec open questions 2 and 3 (text role with CHECK, session owned by an account) stand unless the human changes them at approval.
- Complexity: R1 M, R2 S, R3 S. One PR, one requirement (the ticket), opened as a draft.
