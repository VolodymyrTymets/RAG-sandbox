# RAG-6.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-17

Pattern followed: `api/app/services/chat/retrieval.py` (`RetrievalService.search`, RAG-4.2/3.6: one service, its own short
session, `ServiceUnavailableError` on a lost connection) and `api/migrations/versions/0003_chat.py` (a frozen revision that
names everything itself). A new column and index follow `0002_documents_chunks` + `app/models/embedding/chunk.py`. No new
pattern; the ADR records a technique choice (the keyword leg is not BM25), not a pattern. Branch: `feat/RAG-6.1-hybrid-search`.

## Contract changes
- boundary: none. `POST /search` and `/chat/stream` keep their shapes; `distance` stays the cosine distance. Behaviour changes
  only with `RETRIEVAL_MODE=hybrid`. `RetrievalService.__init__` gains keyword arguments with defaults, so every existing
  caller (`dependencies.py`, eval tests) is unchanged.
- data: migration `0004_chunks_fts`: `chunks.content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED`
  and `chunks_content_tsv_idx` (GIN). Postgres fills the column for existing rows (a table rewrite of about 6.5k rows; no
  re-embedding). Rollback: `alembic downgrade 0003_chat` drops the index and the column; no row is lost.
- config: `RETRIEVAL_MODE` (`vector`|`hybrid`, default `vector`), `RETRIEVAL_RRF_K` (default 60), `RETRIEVAL_CANDIDATES` (default 20).
  None is frozen by `test_baseline_frozen.py`; the defaults leave run 0's settings as they are.
- generated output: none (`api/openapi.json` must stay equal: `--export-openapi --check`).

## Requirements (ordered, each independently verifiable)

### R0 — Keyword-query experiment, before any code (S)
- files: none (a throwaway SQL run in the `db` container; the output goes to `verification.md`). It needs no new column:
  `to_tsvector('english', content) @@ query` works on today's table.
- executed how: for the 8 questions run 0 missed, the OR query (`plainto_tsquery` with `&` turned into `|`) ranked by `ts_rank_cd`;
  read the top 5 by hand. Also check with Context7 the SQLAlchemy `Computed`/`TSVECTOR` API and the `tsquery` rewrite (D4).
- gate: the OR query is noise or returns nothing for most of them: stop and report, no migration is written (B4; assumption A5).
- caveat: these 8 are golden-dataset questions, so reading them tunes on the evaluation set; ADR-134 and the `EVALUATION.md` line say so, and the follow-up run is read with that in mind.

### R1 — Full-text column and index (S)
- files: `api/migrations/versions/0004_chunks_fts.py` (new, frozen style), `api/app/models/embedding/chunk.py` (change: `content_tsv`
  as `Computed(..., persisted=True)` with `TSVECTOR`, GIN index in `__table_args__`), `api/tests/unit/test_revision_chunks_fts.py` (new,
  upgrade and downgrade SQL rendered offline, as `test_revision_chat.py`), `api/tests/unit/test_initial_revision.py`,
  `api/tests/unit/test_revision_documents_chunks.py`, `api/tests/unit/test_revision_chat.py` and `api/tests/integration/db/test_db_migrations.py`
  (change: the head check is `0004_chunks_fts`, each with a `# WHY: RAG-6.1 fourth revision` line as `test_initial_revision.py:27-29` has for
  RAG-2.2/2.3; in `test_revision_documents_chunks.py` the expected column and index sets of the 0002 range leave out `content_tsv` and
  `chunks_content_tsv_idx`, which belong to 0004 and are tested in `test_revision_chunks_fts.py`; the 0002 checks keep every other assertion;
  the existing downgrade test still ends at 0002). This narrows no check: the same objects are asserted, in the revision that creates them (B3).
- layer: migration, model.
- test: `api/tests/integration/db/test_db_migrations.py` (new tests): upgrade over rows inserted at 0003 fills `content_tsv`;
  the GIN index exists; downgrade to 0003 drops both and keeps the rows (AC1). `test_db_chunk_models.py` still passes.
- executed how: `docker compose up -d --build api` (the boot runs migrations) then `psql` in the `db` container:
  `\d chunks`, `SELECT count(*) FROM chunks WHERE content_tsv IS NULL` is 0, one `EXPLAIN` of a `@@` query uses the GIN index.
- risk: the generated column forces a rewrite on the real database; 6.5k rows, seconds.

### R2 — Keyword leg and RRF in the service (M)
- files: `api/app/services/chat/retrieval.py` (change: `search` branches on `mode`; `vector` path untouched; new private methods
  `_vector_leg`, `_keyword_leg`, and a static `fuse(ranked_lists, k, rrf_k)` for RRF, per `api-service-classes.md`),
  `api/app/config.py` (change: the three settings, validated: `Literal`, `ge=1`), `api/app/dependencies.py` (change: pass them),
  `api/.env.example`, `api/.env.development.example` (change: commented defaults).
- layer: service, config, provider.
- test: `api/tests/unit/test_retrieval_fusion.py` (new): `fuse` on made-up lists: a chunk in both lists first; a single-leg chunk
  scored `1/(rrf_k+rank)`; ties by id; output cut to `k`; an empty leg. `api/tests/integration/db/test_db_retrieval_service.py`
  (change, new tests): AC3, AC4, AC5, AC6 on real Postgres, and `RETRIEVAL_CANDIDATES` below `k` (2 and 5, more than 5 live chunks) still returns `k` with the fake embeddings; the existing vector tests pass unchanged (AC2).
- executed how: before any change, the 5 RAG-3.6 questions through `RetrievalService.search(q, 5)` in the `api` container, the
  `chunk_id` lists saved in the scratchpad; after, the same in `vector` mode (identical, AC2), then in `hybrid` mode.
- risk: A5, removed by R0 before this step.

### R3 — The chat gate and `/search` under hybrid (S)
- files: `api/app/services/chat/chat.py` (change, line 52: `ChatService.retrieve` judges `min(c.distance for c in chunks)` instead of
  `chunks[0].distance`; in `vector` mode the list is sorted by distance, so the two are equal and run 0 and the eval chat path do
  not move), `api/tests/unit/test_chat_service.py` (change: new cases), `api/tests/integration/http/test_http_search.py` (only if it builds the service by position).
- layer: service.
- test: `api/tests/unit/test_chat_service.py`, written failing first (B5): fused order where `chunks[0].distance` is above the
  limit and a later chunk is within it: the chat answers (fails on today's code, passes after); every distance above the limit:
  refused with no chunk; the existing sorted-list cases pass unchanged (AC2, AC7).
- executed how: `docker compose run --rm --service-ports -e RETRIEVAL_MODE=hybrid api` (the `api` service reads only
  `api/.env.development`, which the agent never edits, so a shell variable would not reach it; stop the running `api` first and
  `docker compose up -d api` after). Proof of the mode: print `get_settings().retrieval_mode` in that container, and show one
  keyword-only hit in the `/search` response that `vector` mode does not return. Then sign in as the seeded client;
  `POST /api/v1/search` with 2 corpus questions and 1 off-topic one; `POST /api/v1/chat/stream` with the off-topic one: "not found
  in the docs", no model call (AC7).
- risk: the gate changes for `hybrid` only; in `vector` mode it is the same value.

### R4 — Docs and ADR (S)
- files: `docs/decisions/ADR-134-hybrid-search-postgres-fts.md` (new), `docs/decisions/ADR-123-*.md` (one line: refined by ADR-134), `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`,
  `docs/RUNBOOK.md`, `docs/EVALUATION.md` (a "Technique built, not yet measured" line only; no score row), the spec's criteria.
- test: none. executed how: the RUNBOOK commands are the ones R3 ran.

## Docs to update in this PR
- [ ] docs/features/RAG-6.1/spec.md (criteria checked off) and `verification.md` (the evidence of R1 to R3, tokens `<redacted>`)
- [ ] docs/ARCHITECTURE.md — data truth (`content_tsv`), chat flow 5 and search flow 6 (two legs, RRF), config
- [ ] docs/DOMAIN_GLOSSARY.md — Hybrid search, Keyword leg, RRF, Retrieval mode
- [ ] docs/decisions/ADR-134 — keyword leg is Postgres FTS with `ts_rank_cd`, not BM25; OR query; `english` config; RRF 60/20; default stays `vector`; refines ADR-123: the gate judges the nearest of the returned chunks, which in hybrid mode may be farther than the nearest chunk overall; the query form was checked on the 8 missed golden questions
- [ ] docs/RUNBOOK.md — switching `RETRIEVAL_MODE`, reading a keyword-only hit
- [ ] docs/EVALUATION.md — one line: hybrid exists, unmeasured, follow-up run; the follow-up PR adds `retrieval_mode`, `rrf_k` and `candidates` to `RunSettings` and the report header, so `scores.json` can tell a hybrid run from run 0 (also in ADR-134)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| OR-of-lexemes keyword query is noisy, or an AND query is empty | the keyword leg adds nothing or hurts | R0: the 8 missed questions by hand, before the migration |
| `chunks[0].distance` is no longer the nearest once the list is in fused order | a covered question is refused although a returned chunk is within the limit | R3's failing-first test; the gate reads the minimum (ADR-134 refines ADR-123's "nearest") |
| `ts_rank_cd` is not BM25 (no IDF, no length saturation), so "hybrid BM25" in the scope doc overstates it | the later eval compares something other than the plan names | ADR and glossary say so; the follow-up eval log row names it |

## Assumptions
- A2 `english` config; A3 distance computed for keyword hits; A4 `RRF_K` 60, pool 20; A5 OR query; A6 `/search` follows the setting (spec).
- The eval tests build `RetrievalService` with the defaults, so they stay on `vector` until the follow-up PR sets the mode (P2).
- A new migration is allowed for a column the model gains; the frozen `0002` is untouched.
- Memory (P4): no new service, model or dependency; the GIN index and the tsvector add a few MB for 6.5k chunks (measured in R1 with `pg_total_relation_size`).
- Estimate: R0 S, R1 S, R2 M, R3 S, R4 S.
- R2's "before" run of the 5 sample questions (AC2) is done on `main` before R1 is applied.
