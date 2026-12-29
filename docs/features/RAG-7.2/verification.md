# RAG-7.2 — verification

Run on 2026-12-29 against the compose stack (`docker compose up -d --build api ingest`, client in dev mode with `docker compose restart client`), Ollama with `bge-m3`, the seeded `admin+d1@example.com` and `client+d1@example.com`, in Chrome.

## Checks (each run on its own)
- `uv --directory api run ruff check .` → All checks passed!
- `uv --directory api run ruff format --check .` → 503 files already formatted
- `uv --directory api run mypy` → Success: no issues found in 499 source files
- `uv --directory api run pytest -q -m "not db and not redis"` → 2366 passed, 590 deselected
- `uv --directory api run pytest -q tests/integration/http` → 361 passed
- `uv --directory api run pytest tests/integration/http/test_http_account.py tests/unit/test_openapi_stale.py -q` → 11 passed (run earlier, after R1)
- `pnpm --dir client lint` → eslint, no output
- `pnpm --dir client exec tsc --noEmit` → no output
- `pnpm --dir client test` → 135 tests, 135 pass
- after the self-review fixes, lint, `tsc --noEmit`, test (135 pass) and `pnpm --dir client build` were run again with the same results
- `pnpm --dir client build` → compiled; `/upload` listed as a partially prerendered route

## Executed
- R1: `GET /api/v1/account` as the seeded admin → 200 with `"roles":["ADMIN"]`; as the seeded client → `"roles":["CLIENT"]`.
- AC1: admin: the chat page's sidebar has "Documents" with an admin badge (it read "Add a document" until the design check); client: 0 links to `/upload` in the DOM (`addDocLinks: 0`).
- AC2: admin picks `rag-7-2-check-small.md` → "Accepted as uploads/rag-7-2-check-small.md"; ingest logged `stored uploads/rag-7-2-check-small.md: chunks=1`; `POST /api/v1/search` as a client returned it first with `plovercrest-small`.
- Boundary: a 1,048,576-byte file → accepted and ingested (`chunks=1311`); a 1,048,577-byte file → "The file is over 1 MiB." (from the page check, and from the action's own check when the page check is bypassed).
- AC3: client opens `/upload` → "Only admins can add documents." with no form; the action posted by hand with the client's cookies (hidden action id and a valid file) → `?notice=not-admin`; `select … from "File" where name like 'uploads/rag-7-2-check%'` shows no row for it and the ingest log has no line for it.
- AC4: signed out → `/upload` lands on `/sign-in`; a request with an invalid access cookie → the streamed redirect `NEXT_REDIRECT;replace;/session/expired;307`.
- AC5: `.txt` and a name with spaces → the name message; blank file → "The file has no text." (API `document_empty`); non-UTF-8 → "The file must be UTF-8 text without NUL characters." (API `document_not_utf8`).
- Over the Server Action limit, JavaScript on and the page check skipped (the file swapped after the page had read the small one): a 3.2 MB file → `error.tsx`, "The file could not be sent. It may be larger than 1 MiB."
- Over the limit with a form that posts without JavaScript (a listener-free clone of the form): 1,048,577 bytes → `?notice=too-large` from the action; 3.2 MB → Next's own "Body exceeded 2mb limit" error (the dev overlay with a call stack, in development mode; no file text in it).
- AC6: Kafka stopped, upload → "The server could not finish the upload. Try again in a moment: sending the same file again is safe."; Kafka started, same upload → accepted, ingest logged `stored uploads/rag-7-2-check-kafka.md: chunks=1` and then `already stored …` (at-least-once, as in RAG-7.1). API stopped, sending from the open page → "The server is not reachable." After the self-review the notice was lengthened and the run repeated: the page now says "The server is not reachable. Try again in a moment: sending the same file again is safe." (the upload page uses this text for its own unreachable screen too, because with the API down the page reload cannot reach it either).

## Drag-and-drop and several files (added after the design check)
- Two valid files and one with a bad name, chosen through the input: both valid files "Accepted", the bad name refused in the list and never sent; ingest logged `stored uploads/rag-7-2-multi-a.md: chunks=1` and `…-b…`; `select … from "File"` showed both rows.
- A drop event (a `DataTransfer` dispatched on the zone, not a real mouse drag) with a third file and an empty one: both added to the list, the empty one refused ("The file has no text."), the zone border highlighted during the drag-over and back after the drag-leave; sending then took the third file to "Accepted" (`stored uploads/rag-7-2-multi-c.md: chunks=1`).
- `pnpm --dir client lint`, `exec tsc --noEmit`, `test` (135 pass) and `build` all clean. No new unit test: the new code is the list component and one action that calls the same `send` as before; the rules it uses (`checkNameAndSize`) are covered.
- Not run: a real mouse drag from the desktop, a failure in the middle of a batch from the API, the form without JavaScript after this change, many files at once.

## Not verified
- The 3 MB cases were run on the development server, not on `next start` after a build (which the plan preferred): the response with JavaScript off in production may differ from the dev overlay (no stack trace is expected there).
- "JavaScript off" was simulated with a clone of the form that has no listeners, not with a browser that has JavaScript disabled.
- The client replay used the action id read from the dev server's manifest; a production build has other ids.
- A real demotion (an admin losing the role while the page is open) was not run; the 403 path was run with a client.
- Tab order, screen reader text and small screens were not checked.
- The `e2e` tests, the database tests outside `tests/integration/http` and the Redis health probe test were not run; no code they cover changed.
- The upload page does not show whether the chunks exist (no API route for it).

## Left in the dev database
No delete route exists and a soft-deleted name is never ingested again (ADR-152), so these were left and are searchable by every account: `uploads/rag-7-2-check-limit.md` (1 MiB, 1311 chunks), `uploads/rag-7-2-check-small.md`, `uploads/rag-7-2-check-kafka.md`, plus RAG-7.1's `uploads/zebrafinch-notes.md`, `uploads/retry-notes.md` and `uploads/after-review.md`. The 1 MiB one can crowd search results for "heron" or "plovercrest"; soft-deleting its `File`, `documents` and `chunks` rows by hand needs the maintainer's yes.
