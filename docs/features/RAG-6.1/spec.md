# RAG-6.1 — Hybrid search (vector + keyword, RRF)

## Problem
Retrieval is vector-only: `RetrievalService.search` returns the chunks nearest to the question's bge-m3 embedding. Run 0
missed 8 of 40 questions (recall@5 0.80), seven of them how-to questions whose wording the docs share with the question
(`@Resource()`, "RabbitMQ", "guard", "WebSocket gateway"). A keyword leg finds a chunk by the words it holds; the two
rankings can be merged by reciprocal rank fusion (RRF).

## Goal / business value
Goal 1 (learn each technique) and goal 2 (measured search quality: a technique compared with run 0). This ticket builds the
technique and makes it switchable. It does not measure it (see out of scope).

## Scope
- in: a generated `tsvector` column and a GIN index on `chunks` (new migration); a keyword leg (Postgres full-text search,
  `ts_rank_cd`); RRF of the two legs inside `RetrievalService`; a `RETRIEVAL_MODE` setting (`vector` default, `hybrid`);
  an ADR that names what the keyword leg is and is not.
- **out (explicit):**
  - The eval run comparing hybrid with run 0, its row in `EVALUATION.md` and `scores.json`: a follow-up PR (P2, one change per run).
  - True BM25 (IDF, length normalisation, pg_search/ParadeDB, a Python BM25 index): not built, not a new dependency (C2, P4).
  - Changing any frozen baseline setting, the golden dataset, the prompt, `RETRIEVAL_MAX_DISTANCE` or `RETRIEVAL_TOP_K` defaults.
  - Re-ingestion of the corpus; a reranker (6.2); changing the `/search` request or response shape; client changes.

## Acceptance criteria
- [ ] AC1 Given the migration is applied to a database that holds chunks, then every chunk has a `content_tsv` value without
      re-ingestion, a GIN index exists on it, and `alembic downgrade` removes both and keeps the rows.
- [ ] AC2 Given `RETRIEVAL_MODE=vector` (the default), then `RetrievalService.search` returns exactly what it returns today:
      the same `chunk_id` lists for the 5 sample questions of RAG-3.6 before and after the change.
- [ ] AC3 Given `hybrid`, when a question's rare word is in only one chunk that the vector leg ranks low, then that chunk is
      in the top `k`; and a chunk both legs rank high is first.
- [ ] AC4 Given `hybrid`, then each result still carries its cosine distance, the list has at most `k` chunks, each once,
      soft-deleted chunks and documents never appear, and ties break by chunk id (same order every call).
- [ ] AC5 Given `hybrid` and a question with no word in the vocabulary of any chunk (empty keyword match), then the result
      is the vector leg alone, no error.
- [ ] AC5b Given the keyword experiment of R0 (the 8 missed questions of run 0), then it is recorded and read before any migration is written.
- [ ] AC6 Given `hybrid`, when Ollama or Postgres is unreachable, then 503 as today; the question is never logged (D8).
- [ ] AC7 Given `hybrid` and an off-topic question, then the chat still answers "not found in the docs" (P3): the gate
      reads the nearest cosine distance among the returned chunks, as before.
- [ ] AC8 `ruff`, `mypy`, the unit suite and the affected integration tests pass; `api/openapi.json` unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Question made only of stop words or punctuation | keyword leg empty; vector leg alone | AC5 |
| Question with code tokens (`@Injectable()`) | tokenised by the `english` config; may match less than literally | assumption A2 |
| A chunk only the keyword leg found | its cosine distance is still computed, so `RetrievedChunk.distance` is always set | A3 |
| `k` larger than the candidate pool | pool is `max(k, RETRIEVAL_CANDIDATES)` per leg | A4 |
| Soft-deleted chunk/document | excluded in both legs | rule P6, as today |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| A1 | Which keyword leg? | Answered: Postgres FTS (`tsvector` + GIN, `ts_rank_cd`), not BM25; the ADR says so | no |
| A2 | Text-search config? | `english` (docs are English prose); a `simple` config is a later one-change run | no |
| A3 | Distance for a keyword-only hit? | computed in SQL with the same `cosine_distance` expression | no |
| A4 | RRF constants? | `RRF_K=60` (the usual value), pool 20 per leg; settings `RETRIEVAL_RRF_K`, `RETRIEVAL_CANDIDATES` | no |
| A5 | Keyword query semantics? | OR of the question's lexemes (`plainto_tsquery` with `&` turned into `\|`), because an AND of a whole sentence matches almost nothing | yes, if the experiment in R0 says otherwise |
| A6 | Is `/search` switched too? | yes: it uses the same service and setting; its shape is unchanged, `distance` stays cosine | no |
