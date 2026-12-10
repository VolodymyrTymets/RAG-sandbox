# RAG-4.5 — verification

Run on 2026-12-10: this branch's API on the host (port 3101), host Ollama (bge-m3, qwen3:8b), and a throwaway Postgres
holding a copy of the dev database's `documents` and `chunks` (193 live documents, 6489 live chunks), migrated and seeded
by this branch. The container was removed afterwards. The plan named the running dev database; this checkout's `api/.env`
password does not match it, so a copy was used and the dev database was only read.

## `POST /api/v1/chat/stream` as `client+d1@example.com`
| Question | Limit 0.55 (default) | Limit 2 (off) |
|----------|----------------------|---------------|
| What is the capital of Australia? | "not found in the docs", 0 sources, `done`; nearest 0.595 | "The capital of Australia is Canberra.", 4 sources |
| Write me a poem about the sea. | "not found in the docs", 0 sources, `done`; nearest 0.578 | a poem, 5 sources |
| What is CQRS? | answered, 5 sources | not run |
| How do I create a guard? | answered, 3 sources | not run |
| hello | "not found in the docs." from the model (under the limit) | not run |

- The server log had one `nothing relevant: the nearest chunk is at …` line for each of the two refused questions, and
  no line with the text of a question (AC6).
- `POST /api/v1/search` for the Australia question gave the same 5 distances (0.5949 to 0.6435) with the limit on and off
  (AC4).

## Not verified
- Retrieval quality of the limit beyond the questions in `spec.md`: the golden dataset (5.1) does not exist yet.
- The change inside the compose `api` container: the running stack belongs to the main checkout and was not rebuilt.
