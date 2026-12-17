# ADR-134 — Hybrid search: a Postgres full-text keyword leg merged with the vector leg by RRF, behind a setting that defaults to the baseline

- **Date:** 2026-12-17
- **Status:** accepted; refines ADR-123 (what "the nearest chunk" means once the list is no longer sorted by distance)
- **Deciders:** maintainer (Postgres full-text search as the keyword leg, not BM25; build only, the eval run is a follow-up PR)
- **Ticket:** RAG-6.1

## Context
Run 0 (ADR-133) misses 8 of 40 golden questions with vector search alone. Task 6.1 asks for hybrid search: a keyword search merged with the vector one by reciprocal rank fusion (RRF). The scope doc names the keyword leg "BM25", but Postgres has no BM25: its full-text search ranks with `ts_rank_cd`, which has no inverse document frequency and no length normalisation. True BM25 needs the `pg_search` extension (another database image, P4), a hand-written index, or a library (C2). Every technique is measured against run 0 one change per run (P2), so the technique must be switchable and must leave the baseline untouched.

Read before building (docs/features/RAG-6.1/verification.md, R0): over the 6489 chunks, `plainto_tsquery` (words joined by AND) matched no chunk for any of the 8 questions run 0 missed. The OR form matched thousands, and ranked the right chunk in the top 5 for 3 of the 8 and in the top 20 for 5. This reads evaluation-set questions, so it tunes the query form on the eval set; the follow-up run must be read with that in mind.

## Decision
- **Keyword leg:** `chunks.content_tsv`, a stored generated `to_tsvector('english', content)` with a GIN index (revision `0004_chunks_fts`). The question becomes an OR of its lexemes (`plainto_tsquery` with `&` replaced by `|`) and chunks are ranked by `ts_rank_cd`. It is not BM25 and is called "keyword search" everywhere.
- **Fusion:** `RetrievalService.fuse`: each leg gives a chunk `1 / (RETRIEVAL_RRF_K + rank)`, the scores add up, the chunk id breaks a tie. `RETRIEVAL_RRF_K` is 60; each leg hands over `max(k, RETRIEVAL_CANDIDATES)` chunks (20).
- **Switch:** `RETRIEVAL_MODE` is `vector` (default, the baseline of run 0) or `hybrid`. `/search` and the chat both follow it. The three settings are not in run 0's frozen list; the default keeps run 0 valid.
- **Distance stays cosine:** each returned chunk carries its cosine distance, also a chunk only the keyword leg found (read with the same expression).
- **The chat gate judges the nearest chunk of the list** (`min(distance)`), not the first one. This refines ADR-123: hybrid returns chunks in fused order, so the first is not always the nearest. In `vector` mode the list is sorted by distance and the two are the same chunk, so nothing changes for run 0. In `hybrid` mode the nearest chunk overall can fall out of the top `k`, so the gate then judges the nearest of those returned, which may be farther.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| True BM25 with `pg_search` (ParadeDB) | replaces the database image: `docker-compose.yml` and `api/tests/utils/db.py` must agree, and the memory cost on the 16 GB machine is unmeasured (P4) |
| BM25 written by hand (term statistics table or in-memory index) | the most instructive option (goal 1) but much larger than this ticket; a later ticket can add it as its own measured run |
| `plainto_tsquery` AND semantics | matched no chunk for any of the 8 missed questions |
| Make `hybrid` the default and re-freeze run 0 | changes the baseline silently; a new baseline is its own PR with its own ADR (P2, ADR-133) |
| Keep judging `chunks[0].distance` | in fused order it refuses covered questions whose nearest chunk is not first |
| A separate `/search/hybrid` route | two shapes for one idea; the setting keeps the chat and `/search` on the same retrieval |

## Consequences
- Positive: the technique exists and is switchable with no change to run 0, the API shape or the client; existing chunks got `content_tsv` from the migration with no re-embedding.
- Accepted cost: `ts_rank_cd` is a weak ranking (a natural-language question shares common words with thousands of chunks); the fusion with the vector leg is what keeps it usable. The `english` configuration stems code tokens such as `@Injectable()`. The OR query is built by replacing `&` in the text of the AND query, which also changes an `&` inside a quoted lexeme (a URL with a query string loses that word from the match); no error, one word less.
- Accepted cost: the `chunks` table has one more column and a 2.6 MB index (9.7 MB table, 98 MB with all indexes); no new service or model.
- Follow-ups: the eval run with `RETRIEVAL_MODE=hybrid`. The eval tests build `RetrievalService` themselves (`tests/eval/test_eval_search.py`, `test_eval_answer.py`) without `mode`, so setting the variable alone would silently measure `vector`: the PR must pass `mode`, `rrf_k` and `candidates` from the settings into both, and add them to `RunSettings` and the report header ( or `scores.json` cannot tell a hybrid run from run 0, and `EVAL_NEW_BASELINE` is not used because the series continues); a row in `docs/EVALUATION.md`; a `simple` text-search configuration or true BM25 as separate one-change runs.

## Revisit when
The eval run shows hybrid not better than run 0 by more than its spread, a candidate keyword leg with real BM25 fits the machine, or the corpus changes language or format.
