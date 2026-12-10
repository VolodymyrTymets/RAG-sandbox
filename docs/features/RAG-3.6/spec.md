# RAG-3.6 — Vector search endpoint (top-k)

## Problem
The only way to see which chunks a question finds is to ask the chat, which shows the answer and not the chunks. Phase 3
ends when a vector query returns the right chunks, and nothing lets a person look.

## Goal / business value
Goals 1 and 2 (`docs/BUSINESS_MODEL.md`): see what retrieval returns, with its distance, before any technique changes it.
Done when (scope breakdown): "5 sample questions return relevant chunks".

## Scope
- in: `POST /api/v1/search`, which returns the nearest chunks of the corpus for one question, over the same
  `RetrievalService` the chat uses (ADR-117: "3.6 will expose the same service as an endpoint").
- in: the cosine distance of each chunk, and a record of the 5 sample questions run on the ingested corpus.
- **out (explicit):** a relevance threshold (4.5), sources under chat answers (4.3), the web client, the golden dataset and
  recall or MRR scores (5.1 to 5.3), any change to what is retrieved or in which order (hybrid, rerank, MMR: Phase 6),
  tuning the HNSW index, paging, filters.

## Acceptance criteria
- [x] AC1 Given a signed-in account (admin or client), when it posts `{"question"}` to `/api/v1/search`, then it gets 200 with
      `results`, nearest first, each with `chunk_id`, `source_path`, `headings`, `content` and `distance`.
- [x] AC2 Without `top_k` there are at most `RETRIEVAL_TOP_K` results; with `top_k` (1 to 20) at most that many.
- [x] AC3 Soft-deleted chunks and chunks of soft-deleted documents are never returned.
- [x] AC4 No token is 401, checked before the body and before the question is embedded. A question that is empty, only
      spaces or over 2000 characters, or a `top_k` outside 1 to 20, is 422.
- [x] AC5 Ollama or Postgres down is 503 `SERVICE_UNAVAILABLE` in the standard error body.
- [x] AC6 An empty corpus gives 200 with `results: []`.
- [x] AC7 The question and the chunk text appear in no log line.
- [x] AC8 On the ingested corpus, sample questions 1 to 4 have their expected file among the default top 5. Question 5 is
      run and recorded as a known miss for Phase 6 (maintainer's decision, 2026-12-10: 4 of 5 closes the ticket).
- [x] AC9 The chat answers from the same chunks in the same order as before.

## Sample questions (fixed before any run, so they cannot be picked to fit the results)
| # | Question | Expected file |
|---|----------|---------------|
| 1 | What is a guard and how does it decide whether a request is handled? | `guards.md` |
| 2 | How do I write an exception filter that changes the error response? | `exception-filters.md` |
| 3 | What injection scopes can a provider have? | `fundamentals/provider-scopes.md` |
| 4 | How do I resolve a circular dependency between two services? | `fundamentals/circular-dependency.md` |
| 5 | How can I limit how many requests a client sends per minute? | `security/rate-limiting.md` |

## Pre-check (2026-12-10, unchanged `RetrievalService`, top 5, 6489 live chunks)
Questions 1 to 4 have their expected file in the top 5. Question 5 does not: the first of the 23 chunks of
`security/rate-limiting.md` is at rank 32; the top 5 are from `security/authentication.md`, `tutorials/ai-chat-backend.md`
and `websockets/adapter.md`. So AC8 fails as written, with the baseline search.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A question the docs do not cover | the nearest chunks all the same, with larger distances | 4.5 owns thresholds |
| Fewer live chunks than `top_k` | all of them | existing query |
| A chunk with no heading path | `headings: []` | existing `RetrievalService` |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Who may search? | **Decided 2026-12-10:** any signed-in account, as the chat. Revisit when admins upload files (7.1) | no |
| 2 | Is the distance part of the response? | Yes: it shows how close a match is, and 4.5 needs to look at it | no |
| 3 | What if a sample question misses? | **Decided 2026-12-10:** question 5 is accepted as a miss. A miss of 1 to 4: report and stop; no tuning, no swapping | only for 1 to 4 |
