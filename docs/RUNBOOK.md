# Runbook

> How to run this project, and what goes wrong. Commands run from the repo root.

## First run
Prerequisites: Docker, and [Ollama](https://ollama.com) running on the host (it is not part of the stack, ADR-108) with `ollama pull qwen3:8b` and `ollama pull bge-m3`. For work outside the containers: uv (fetches Python 3.14), Node 24 with pnpm 12.4.2.

```bash
cp api/.env.development.example api/.env.development
cp client/.env.development.example client/.env.development   # API_URL for the client container (ADR-116)
# set JWT_SECRET and JWT_REFRESH_TOKEN_SECRET to two different 32+ character values, e.g. `openssl rand -hex 32`
docker compose up -d --build           # db, redis, kafka, api, worker, client
docker compose ps                      # db, redis and kafka show (healthy)
curl localhost:3001/api/v1/health      # {"status":"ok","checks":{...}}, or 503 naming what is down
curl localhost:3001/api/v1/health/live # {"status":"ok"} whenever the API process is up
open http://localhost:3000             # the client dev server; source edits reload
```

Stop with `docker compose down`. Adding `-v` deletes the database.

Dependencies for editor, lint and tests on the host:
```bash
uv --directory api sync
pnpm --dir client install --frozen-lockfile
```

In both development env files, `OLLAMA_LLM` and `OLLAMA_EMB` are `http://host.docker.internal:11434` for containers (`api/.env.development`) and `http://localhost:11434` for a run on the host (`api/.env`). `KAFKA_BOOTSTRAP_SERVERS` is `kafka:19092` for containers and `localhost:9092` for a run on the host. `/api/v1/health` checks Ollama and the models named by `OLLAMA_LLM_MODEL` and `OLLAMA_EMB_MODEL`. A change to an env file needs `docker compose up -d` to reach the containers.

## Signing in
The seeds create `admin+d1@example.com` and `client+d1@example.com` to `client+d3@example.com`. All four use `DEV_SEED_PASSWORD` from `api/app/seeds/items/init_admin.py`. They exist in development environments only. In the browser, open `http://localhost:3000`: it redirects to `/sign-in`; after signing in, `/` is the chat page, and "Sign out" there ends the session. The session is renewed by itself (ADR-126); you sign in again after 7 days, or after the same account signs in somewhere else, which replaces its refresh token.

## Asking a question from the command line
With the stack up, Ollama running with `qwen3:8b` and `bge-m3`, and the corpus ingested ("To ingest the corpus" below; with no chunks every answer is "not found in the docs"):
```bash
TOKEN=$(curl -s localhost:3001/api/v1/auth/sign-in -H 'content-type: application/json' \
  -d '{"email":"client+d1@example.com","password":"<DEV_SEED_PASSWORD>"}' | sed -E 's/.*"accessToken":"([^"]*)".*/\1/')
curl -N localhost:3001/api/v1/chat/stream -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"question":"How do I create a guard in Nest?"}'
```
`-N` turns off curl's buffering so the `token` events appear as they arrive. After the last one, a `sources` event lists the files and heading paths given to the model (empty when the answer is "not found in the docs", ADR-122), then `done` with `{"session_id"}`: send it as `session_id` with the next question to continue the chat (ADR-124). A 503 before any event means Postgres or the embedding model is unreachable; an `error` event inside the stream means the chat model or storing the turn failed (ADR-117, ADR-124). The first request after a pause is slow while Ollama loads the models.

## Reading stored chats from the command line
With `TOKEN` from the sign-in call above. A chat is visible to the account that asked only:
```bash
curl -s localhost:3001/api/v1/chat/sessions -H "authorization: Bearer $TOKEN"
curl -s localhost:3001/api/v1/chat/sessions/<session_id>/messages -H "authorization: Bearer $TOKEN"
```
Both take `limit` (20 by default, 100 at most) and `offset`; `total` counts all rows.

## Adding a document as an admin (RAG-7.1, ADR-152; the page RAG-7.2, ADR-153)
In the browser: sign in as an admin (the seeded `admin+d1@example.com`), open "Documents" in the chat page's sidebar (or `/upload`), pick a `<name>.md` file and press Upload. The page says "Accepted as uploads/<name>" on a 202; the chunks come later (see the log below). A client sees no link and "Only admins can add documents." on `/upload`. If a file near 1 MiB gets Next's error page instead of a message, `experimental.serverActions.bodySizeLimit` in `client/next.config.ts` is below it (it is `2mb`); a file over 2 MB gets that page with JavaScript off. Both ways need the stack up, `ingest` rebuilt (`docker compose up -d --build`: an old image skips an event with a `file_id`, and the page still says "Accepted") and Ollama with `bge-m3`. The same call without the page, with an admin's token (`TOKEN`, from the sign-in call above with a seeded admin):
```bash
curl -s -X POST localhost:3001/api/v1/documents -H "authorization: Bearer $TOKEN" -F 'file=@notes.md'
```
- 202 with `sourcePath` (`uploads/notes.md`), `contentHash` and `size`: stored and queued. The chunks come a moment later; `docker compose logs ingest` shows `stored uploads/notes.md: chunks=N` (or `replaced`, `already stored`, `skipped … : <why>`), and `POST /api/v1/search` then finds it.
- 403 for a client, 401 with no token or for a deleted account, 422 for a name that is not a plain `<name>.md`, or text that is not UTF-8 or is only white space, 413 over `DOCUMENT_UPLOAD_MAX_SIZE` (1 MiB).
- A file with headings and no body text is accepted but has no chunk (the chunker drops it): the log says `stored … chunks=0`, and re-uploading a name that way removes the earlier text from the search.
- 503 means the bytes are stored and the event was not sent (Kafka down): start Kafka and upload the same file again.
- The same name again replaces the text (the old chunks are soft-deleted, ADR-121). Every signed-in account can search an upload.
- No route deletes an upload. Removing one by hand (soft-deleting its `File` and `documents` rows) is for good: a soft-deleted document is never revived, so that name is never ingested again and the route still answers 202.
- An upload has no child chunks, context or graph entities. `RETRIEVAL_SMALL_TO_BIG` or `RETRIEVAL_CONTEXTUAL` on makes search a 503 once an upload is live (both are off and dropped), and `--build-contextual-chunks` stops at the first upload because it reads the corpus folder. Not fixed in 7.1.

## Searching from the command line
Same needs as above, except the chat model. With `TOKEN` from the sign-in call above:
```bash
curl -s localhost:3001/api/v1/search -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"question":"How do I create a guard in Nest?","top_k":3}'
```
`results` holds the nearest chunks, nearest first, each with `source_path`, `headings`, `content` and `distance` (cosine, 0 is closest). `top_k` is optional (1 to 20). Search has no distance limit, so an off-topic question returns chunks too, with larger distances. The chat does: when the nearest chunk is farther than `RETRIEVAL_MAX_DISTANCE` (0.55) it answers "not found in the docs" without the model and logs `nothing relevant: the nearest chunk is at …` (ADR-123). If a question the docs cover is refused, check its distance here first.

**Scoring query rewriting (RAG-6.4.a, ADR-140).** Needs what "Scoring retrieval" needs (Docker, Ollama with `bge-m3` and `qwen3:8b`, the corpus folder, the `eval` group) and a multi-turn set a person has read (`--review-multi-turn-dataset`, then `"reviewed": true` in `api/eval/multi_turn_dataset.json`). `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py -q`: about 9 minutes, it prints both arms' scores and, for each follow-up, the two ranks and the rewrite, and writes nothing to the repository. Name the file: a plain `pytest tests/eval` does not collect it. A failure at the `multi_turn_dataset` fixture is an unread set or a corpus that is not the one it was written on, and comes before any embedding; a `QueryRewriteUnavailable` is Ollama's chat model, with no fallback.

**Hybrid search (RAG-6.1, ADR-134).** `RETRIEVAL_MODE` is `vector` unless set (the baseline of run 0); `hybrid` merges the vector ranking with a Postgres full-text one by reciprocal rank fusion, for `/search` and the chat alike. `RETRIEVAL_RRF_K` (60) and `RETRIEVAL_CANDIDATES` (20) tune it. Set it in `api/.env.development` (a person edits that file) and restart `api`; to try it once without editing a file, stop `api` and run `docker compose run -d --rm --service-ports -e RETRIEVAL_MODE=hybrid --name api-hybrid api`, then `docker stop api-hybrid` and `docker compose up -d api` afterwards (a shell variable before `docker compose up` does not reach the container, which reads only the env file). To prove which mode runs: `docker exec api-hybrid python -c "from app.config import get_settings as g; print(g().retrieval_mode)"`. In `hybrid` mode the results come in fused order, so their distances need not rise, and a chunk with a large distance near the top is a keyword hit (it holds a word of the question); the chat refuses by the smallest distance of the list. The keyword leg reads `chunks.content_tsv` (`english` text search, an OR of the question's words); to see what it finds for one question, run the `@@` query in `psql`. This is not BM25. The compose database in a volume made before `POSTGRES_DB=rag` may have no `rag` database: `docker compose exec db psql -U postgres -d postgres -c 'create database rag'` once, and `docker compose up -d` migrates it.

**Reranking (RAG-6.2, ADR-135).** Off unless `RETRIEVAL_RERANK=true`; it needs a cross-encoder server on the host, started by hand (it is not in `docker-compose.yml`). Once:
```bash
brew install llama.cpp          # 1.2.0 was installed
mkdir -p ~/.cache/rag-sandbox/models && cd ~/.cache/rag-sandbox/models
curl -L --fail -o bge-reranker-v2-m3-Q8_0.gguf https://huggingface.co/gpustack/bge-reranker-v2-m3-GGUF/resolve/main/bge-reranker-v2-m3-Q8_0.gguf
ls -l bge-reranker-v2-m3-Q8_0.gguf   # 635676416 bytes
shasum -a 256 bge-reranker-v2-m3-Q8_0.gguf   # a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3
```
Run it (about 0.7 GB; keep it running while the API serves):
```bash
llama-server -m ~/.cache/rag-sandbox/models/bge-reranker-v2-m3-Q8_0.gguf --reranking --host 127.0.0.1 --port 8081 -c 2048 --ubatch-size 2048 -np 1
curl -s localhost:8081/health   # {"status":"ok"}
curl -s localhost:8081/rerank -H 'content-type: application/json' -d '{"query":"capital of France?","documents":["pandas live in China","Paris is the capital of France"]}'   # the second has the higher relevance_score
```
In `api/.env.development` (yours, not in git) set `RETRIEVAL_RERANK=true` and `RERANK_URL=http://host.docker.internal:8081` (from a container, `localhost` is the container itself), then `docker compose up -d --build api`. `RETRIEVAL_RERANK_CANDIDATES` (20) is the pool. A search then takes 1.4 to 1.8 s instead of 0.05 s, and the host swaps more with `qwen3:8b` loaded (P4). The reranker being down is a 503 `SERVICE_UNAVAILABLE` on `/search` and `/chat/stream` (the log says `reranker unreachable: ConnectError` or `reranker refused the call with status N`, never the question): start it, or set `RETRIEVAL_RERANK=false`. A pair that does not fit `--ubatch-size` is an error status from the server (not observed: the longest chunks of the corpus fit), also a 503; raise the size.

**MMR (RAG-6.7, ADR-144).** Off unless `RETRIEVAL_MMR=true`; it needs nothing new on the host, and the app refuses to start with `RETRIEVAL_RERANK=true` as well. `RETRIEVAL_MMR_LAMBDA` (0.5, 0 to 1) weighs the place in the pool against likeness, `RETRIEVAL_MMR_CANDIDATES` (20, 1 to 100) is the pool. A search takes a few milliseconds longer. To try it once without editing the env file: `docker compose run -d --rm --no-deps -e RETRIEVAL_MMR=true -e RETRIEVAL_RERANK=false -p 127.0.0.1:3011:3001 --name api-mmr api`, then `docker stop api-mmr`. The results come in picking order, so their distances need not rise. The eval run of it is RAG-6.7.a.

**Small-to-big (RAG-6.8, ADR-145).** Off unless `RETRIEVAL_SMALL_TO_BIG=true`. Build the child chunks first: `docker compose exec api python -m app.cli --build-child-chunks` (needs Ollama with `bge-m3`; about 12 minutes for the corpus; it prints `built N child chunks for M chunks`, and a second run builds nothing). After a file is re-ingested run it again: while any live chunk has no child, every search with the setting on is a 503 and the log says `chunks without child chunks`. `CHILD_CHUNK_SIZE` (300) and `CHILD_CHUNK_OVERLAP` (50) are read when building; after changing them empty the table (`truncate chunk_children;`) and build again. The eval run of it is RAG-6.8.a; the eval builds its own children.

**Contextual retrieval (RAG-6.9, ADR-146).** Off unless `RETRIEVAL_CONTEXTUAL=true`; not with small-to-big. Build first, with the stack up and nothing heavy running: `docker compose run --rm -v "$PWD/api/assets:/app/assets" api python -m app.cli --build-contextual-chunks` (the mount gives the container the corpus and keeps the context cache on the host; needs Ollama with `qwen3:8b` and `bge-m3`, about 8 GB of model memory). A first build takes many hours (`docs/features/RAG-6.9/verification.md`); it can be stopped and started again, and no context is written twice. Run it under `caffeinate -i` so the Mac does not sleep. It prints `built N contextual chunks: …`. It stops with the file's path when a file changed since ingestion, when the model answers nothing twice, or when a prompt does not fit. After a file is re-ingested run it again, or every search with the setting on is a 503 (`chunks without a context` in the log). To write all contexts anew, delete `api/assets/contexts/` and empty the table (`truncate chunk_contexts;`). The eval run of it is RAG-6.9.a; the eval fills its own database from the cache and fails if a context is missing.

**GraphRAG (RAG-6.11, ADR-149).** Off unless `RETRIEVAL_GRAPH=true`; not with multi-query, HyDE or self-query. It needs a Neo4j, which is not part of a plain `docker compose up` (the `graph` profile, about 0.8 GB resident: stop it when you do not use it). First time: `cp .env.neo4j.example .env.neo4j` and replace the placeholder (`NEO4J_AUTH=neo4j/<password>`, at least 8 characters; the file is git-ignored), put the same password in `NEO4J_PASSWORD` of `api/.env` and `api/.env.development`, and set `NEO4J_URI` (`bolt://localhost:7687` in `api/.env` for a run on the host, `bolt://neo4j:7687` in `api/.env.development` for the containers; `./set-ports.sh <BASE>` writes the host one for BASE+6). Then `docker compose --profile graph up -d neo4j`; it is healthy in about 45 s. `NEO4J_URI` must be a local address even with the setting off (P1); the app refuses to start otherwise, and with `RETRIEVAL_GRAPH=true` also without the URI or the password.

Build the graph, on the host, with `ingest` and `kafka` stopped (they and the model together swapped the machine) and Ollama with `qwen3:8b`: `caffeinate -i uv --directory api run python -m app.cli --build-graph --skip-failed`. One model call per live chunk, 11 to 13 s each: about 21 hours for the corpus (`docs/features/RAG-6.11/verification.md`). It can be stopped and started again: each extraction is appended to `api/assets/graph/entities.jsonl` (git-ignored) before its chunk is written to Neo4j, and a chunk already in the graph is not asked again. It prints `graph: N chunks written, M extracted by the model, K failed and left out, R dead chunks removed`. A reply the model cannot give in the schema twice stops the build with `<file>, chunk <index>`; `--skip-failed` leaves that chunk out of the graph, remembers it as failed (a later plain run does not ask again), names it on stderr (`<file>, chunk <index>`) and makes the run exit 1, so a build with holes is never reported clean, and `--retry-failed` asks the model again for the chunks so marked. After a file is re-ingested run it again: nodes of chunks that are no longer live are removed, the new chunks are extracted, and until then a search ignores what Postgres no longer holds. The log names a failure by its error class (`neo4j call failed: ServiceUnavailable`, `graph extraction: ...`), never the chunk, the question or a Cypher statement.

With the setting on a question first costs one chat-model call for its entities (about 1 s) and one Neo4j read; a model or a Neo4j that does not answer is a 503, with no fallback. To empty the graph and rebuild it without the model: stop and remove the `neo4j` container, delete its volume `<project>_neo4jdata` (`docker volume ls` shows the name), start it again and run the build: every chunk is in the cache, so it takes minutes. The eval run of it is RAG-6.11.a (the settings validator wants `NEO4J_URI` and `NEO4J_PASSWORD` in the environment even then; the run replaces them with its container's, so a throwaway password on the command line is enough): it starts its own Neo4j container, builds it from the cache only and fails at once, naming `--build-graph`, when a chunk has no entry; a chunk marked failed is accepted and its count is recorded as `graph_failed_chunks`.

**Corrective loop (RAG-6.10, ADR-148).** Off unless `CHAT_CORRECTIVE=true`; it needs only Ollama with `qwen3:8b`, no second copy of the model. With it on, a search is graded by the local chat model and, when the chunks do not answer the question, the question is reformulated and searched again, at most `CHAT_CORRECTIVE_MAX_RETRIES` times (2, 1 to 3), before the fixed "not found in the docs" answer. Each attempt costs one grading call (about 2 s) and a retry one more call. A search that returns no chunk is not graded. A 503 with the setting on and Ollama down is this step failing, not the search: the log has `chunk grading: ...` or `query reformulation: ...` with an error class, never the question; there is no fallback to an ungraded answer. Whatever the setting, every chat turn runs through the graph of `app/graph/`; the setting only turns the grading and the retries on. A chat model that is down before its first token is a 503 for every request (it was a 200 and an `error` event before RAG-6.10); to see the attempts of a turn, open its `retrieval` step in Langfuse (`attempts` in the metadata).

**Scoring corrective RAG (RAG-6.10.a, ADR-148).** Needs what "Scoring retrieval" needs (Docker, Ollama with `bge-m3` and `qwen3:8b`, the corpus folder, the `eval` group). Retrieval only, one side per run: `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false CHAT_QUERY_REWRITE=false CHAT_CORRECTIVE=true uv --directory api run --group eval pytest tests/eval/test_eval_graph_search.py -s` (about 13 minutes; 8 with `CHAT_CORRECTIVE=false`, the control). It prints the scores of the chunks the turn graph ends with and how many not-answerable questions ended with no chunk, and writes nothing to the repository; the full run (`pytest tests/eval`) is what writes `scores.json`. Name the file: a plain `pytest tests/eval` does not collect it. A `ServiceUnavailableError` is the grader or the reformulator (the chat model on the host) not answering, with no fallback; the log says which, never the question. Compare only runs through the graph, not with the raw-retrieval rows.

**Query rewriting (RAG-6.4, ADR-139).** Off unless `CHAT_QUERY_REWRITE=true`; it needs only Ollama with `qwen3:8b`. With it on, a follow-up in a chat that has earlier turns (the request has a `session_id`) is rewritten into a standalone question from the last `CHAT_REWRITE_HISTORY_TURNS` (3, 1 to 5) turns, and only the search uses the rewrite: the sources follow it, the answer and the stored chat keep your words. A first question is not rewritten. It costs one extra chat-model call per follow-up (1 to 2 s warm) and no second copy of the model. To try it once without editing the env file: `docker compose run -d --rm --no-deps -e RETRIEVAL_RERANK=false -e CHAT_QUERY_REWRITE=true -p 127.0.0.1:3011:3001 --name api-rewrite api` (drop `RETRIEVAL_RERANK=false` when the host `llama-server` runs), send a first question, then a follow-up with the `session_id` of the first `done` event, and `docker stop api-rewrite`. A 503 on a follow-up with the setting on and Ollama's chat model unreachable is this step failing, not the search: the log has `query rewrite: the chat model is down: <error class>` (or `the reply is not usable`), never the question. There is no fallback to the raw question. To check the test set of follow-ups against the corpus: `uv --directory api run python -m app.cli --review-multi-turn-dataset` (needs the corpus folder, no Ollama, no Postgres; exit 0 when every source is found; `reviewed` stays false until a person reads the sheet). Its eval run is RAG-6.4.a.

**Short-term memory (RAG-6.12, ADR-150).** Always on. Each chat session is a thread of the LangGraph checkpointer (tables `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`, made by `--setup-checkpointer`, which `migrate` runs; on a host database run it once after `alembic upgrade head`). It holds the chat's last 20 turns and a summary, and only the query rewrite reads them, so the visible effect needs `CHAT_QUERY_REWRITE=true`; the summary is written only then, in the background after `done`, with `qwen3:8b` (`CHAT_SUMMARY_MODEL` blank means the chat model; a second model would evict it from memory). `CHAT_NUM_CTX` (4096, run 0's value), `CHAT_ANSWER_RESERVE`, `CHAT_HISTORY_BUDGET`, `CHAT_SUMMARY_MAX_TOKENS` and `CHAT_SUMMARY_ABOVE` are in `api/.env.example`; the app refuses to start when the budget does not fit `CHAT_NUM_CTX`. A log line `the chat prompt is about N tokens ... does not fit the context` means the answering prompt is cut by Ollama: lower `RETRIEVAL_TOP_K` or `CHUNK_SIZE`, never raise `CHAT_NUM_CTX` without a new baseline. To see a thread: `docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select thread_id, count(*) from checkpoints group by 1"'`. A thread that is lost or disagrees with the stored turns is rebuilt from `chat_messages` on the next turn (the log says `the conversation state is rebuilt from N of M stored turns`; the summary is lost). Checkpoints are never deleted, with their chat or otherwise: `delete from checkpoint_writes; delete from checkpoint_blobs; delete from checkpoints;` forgets every chat's memory without harming the chats. A `503` on `POST /chat/stream` with Postgres up and `checkpoint store does not answer` in the log: the class named beside it says why (`UndefinedTable` means the tables are missing: run `--setup-checkpointer`; the pool re-checks a connection on checkout, so a restarted Postgres recovers by itself).

**Multi-query (RAG-6.3, ADR-137).** Off unless `RETRIEVAL_MULTI_QUERY=true`; it needs only Ollama with `qwen3:8b`, nothing new on the host. `RETRIEVAL_MULTI_QUERY_VARIANTS` (3, 1 to 5) is the count of rewordings. Every search then makes one chat-model call and `N + 1` rankings: measured 3 to 4 s per `/search` instead of 0.1 s, and no second copy of the model in memory (`ollama ps`). To try it once without editing the env file: stop `api`, run `docker compose run -d --rm --service-ports -e RETRIEVAL_MULTI_QUERY=true --name api-mq api` (add `-e RETRIEVAL_RERANK=false` when your env file turns reranking on and the host `llama-server` is not running), prove it with `docker exec api-mq python -c "from app.config import get_settings as g; print(g().retrieval_multi_query)"`, then `docker stop api-mq` and `docker compose up -d api`. The results come in fused order, so their distances need not rise. A wording is never logged; a failure logs `query expansion: ...` with the error class only. The eval run of it is RAG-6.3.a (`docs/EVALUATION.md`).

**HyDE (RAG-6.5, ADR-142).** Off unless `RETRIEVAL_HYDE=true`; it needs only Ollama with `qwen3:8b`, and the app refuses to start with `RETRIEVAL_MULTI_QUERY=true` as well. Every search then makes one chat-model call for a passage: measured 5 to 6 s per `/search` instead of 0.1 s. To try it once without editing the env file: `docker compose run -d --rm --no-deps -e RETRIEVAL_HYDE=true -e RETRIEVAL_RERANK=false -p 127.0.0.1:3011:3001 --name api-hyde api`, then `docker stop api-hyde`. The results come in fused order, so their distances need not rise. The passage is never logged; a failure logs `hypothetical passage: ...` with the error class only. In a Langfuse trace the `retrieval` time includes writing the passage, so do not compare it with runs without HyDE.

## Drafting the golden dataset
Needs Ollama on the host with `qwen3:8b` pulled and the corpus folder (`./fetch-corpus.sh`); no Postgres, Kafka or API. About 3 to 4 minutes.
```bash
uv --directory api run python -m app.cli --draft-golden-dataset
```
It writes `api/eval/golden_dataset.json` (40 answerable and 6 not-answerable cases, `reviewed: false`) and prints the counts. It refuses to replace an existing file: pass `--force` on purpose (P2), or `--out PATH` to write elsewhere. `--seed N` picks other passages. A model server that is down, a missing corpus or three unusable replies for one passage is one line on stderr, exit 1, and no file. The drafts are reviewed by hand in 5.2.

## Tracing the chat with Langfuse
Optional and off by default (RAG-5.5, ADR-132). Six more containers, about 2.4 to 3.1 GiB: stop them when you are not using them, and before an eval run.

First time:
1. `cp .env.langfuse.example .env.langfuse` and replace every placeholder; the comments in the file say how. It is git-ignored. The `LANGFUSE_INIT_*` values create the project, its keys and your login on the first start.
2. In `api/.env.development` set all three, with the project keys of step 1:
   ```
   LANGFUSE_BASE_URL=http://langfuse-web:3000
   LANGFUSE_PUBLIC_KEY=<LANGFUSE_INIT_PROJECT_PUBLIC_KEY>
   LANGFUSE_SECRET_KEY=<LANGFUSE_INIT_PROJECT_SECRET_KEY>
   ```
   `localhost:3030` is right only for your browser and for an API run on the host (`api/.env`); inside the API container `localhost` is the container itself.
3. `docker compose --profile tracing up -d --build`, then `docker compose --profile tracing ps` until the `langfuse-*` services are up The UI is on port 3030 until `./set-ports.sh <BASE>` is run, which puts it at BASE+5 (`EXPOSE_LANGFUSE_PORT` in `.env`). That script does not edit `LANGFUSE_BASE_URL` in `api/.env`: for an API run on the host, change its port by hand.

Open `http://localhost:3030` and sign in. Each chat question that reaches retrieval is a trace named `chat`: `retrieval` (the chunks and their distances) and `generation` (the prompt, the answer, time to first token). A question with no chunk near enough has no `generation`. A failed answer is marked `ERROR`, an abandoned one `WARNING`.

**p95 latency:** Dashboards, the latency dashboard. "P 95 Latency by Use Case" is one value per time bucket, not one figure for the whole period; for that, use the latency percentiles table by trace name. The time is the whole request, retrieval and the full streamed answer.

Stop only Langfuse (the traces stay): `docker compose --profile tracing stop langfuse-web langfuse-worker langfuse-db langfuse-clickhouse langfuse-redis langfuse-minio`. Comment out the three API settings to stop tracing too, or the API logs `Failed to export spans` for each chat.

**Delete all traces and Langfuse data.** Name the volumes: the `-v` flag of `down` is for the whole stack and takes the database. The volume names start with the compose project (the folder name; `docker compose ls`):
```bash
docker compose --profile tracing rm -sf langfuse-web langfuse-worker langfuse-db langfuse-clickhouse langfuse-redis langfuse-minio
docker volume rm <project>_langfuse_pgdata <project>_langfuse_clickhousedata <project>_langfuse_clickhouselogs <project>_langfuse_redisdata <project>_langfuse_miniodata
```

**Memories in traces (RAG-6.13, ADR-151):** a `chat` trace of a user who has memories also has a `recall` step (the memories found, their keys and text, and `duration_ms` in its metadata; it sits under `chat`, not inside `retrieval`, because the rewrite runs before the trace starts, ADR-139). The `memory` service writes one `memory-extract` trace per turn: its input is the question, its `write` step shows the memories the extractor was shown, the operations it proposed and how many the writer applied or dropped; a turn that ended without a plan has level ERROR and a `note`. The `memory` service needs the same three `LANGFUSE_*` settings (it reads `api/.env.development`); with none, nothing is traced. This text is a third copy of what the user said: delete the traces with the data above.

| Symptom | Cause | Fix |
|---------|-------|-----|
| No trace, and the API logs `Failed to export spans` | Langfuse is stopped, or `LANGFUSE_BASE_URL` says `localhost` inside the container | start the services; use `http://langfuse-web:3000`, then `docker compose up -d api` |
| No trace and no warning | the three settings are unset, or the container was not recreated after editing the env file | set them; `docker compose up -d api` |
| API exits: `must be an http:// or https:// URL of a local Langfuse` | the address is not one of the allowed local hosts (P1) | use a local one |
| API exits: `tracing needs all three Langfuse settings or none` | one or two are set | set all or none |

## Long-term memory (RAG-6.13)
The compose service `memory` (`python -m app.cli --consume-turns`) reads `chat.turn.completed`, asks the local `qwen3:8b` what a finished turn tells about its user and writes the user's memories to the store (`store`, `store_vectors`). It needs Ollama with `qwen3:8b` and `bge-m3`, like `ingest`. The tables come from `--setup-memory-store` (part of `migrate`).
- Is it running: `docker compose ps memory`; what it did: `docker compose logs memory` (one line per turn with counts, never a text).
- A stop (SIGTERM) ends it with status 0; a dead Kafka, Postgres or Ollama ends it with status 1 and `restart: on-failure` brings it back, the event uncommitted, so it is read again.
- A turn it cannot read, or whose chat, message or account was deleted, is logged and skipped. A model that refuses one turn but answers a harmless text skips that turn only.
- The chat does not wait for it: with the service stopped the chat answers as usual and the events wait in Kafka.

## Scoring retrieval and answers
Needs Docker, Ollama on the host with `bge-m3` and `qwen3:8b` pulled, the corpus folder (`./fetch-corpus.sh`) and the `eval` dependency group; no compose stack and not the development database. About 1 hour 3 minutes (1h02m46s measured): about 9 minutes to embed the 6489 chunks and score the retrieval, then about 52 minutes for 40 answers and their judging (about 80 to 100 seconds a case). `qwen3:8b` and `bge-m3` are loaded together, as for the chat, plus one Postgres container.

```
uv --directory api run --group eval pytest tests/eval
```
`--group eval` installs Ragas (ADR-130). It is not in the default sync because `ragas` needs `scikit-network`, which has no Python 3.14 wheel for Linux: adding it to `dev` made `docker build --target development` fail with `/usr/bin/g++: No such file or directory`. Without the flag the run stops at collection with `No module named 'ragas'`.

The tests (`test_eval_search.py`, `test_eval_answer.py`, shared setup in `tests/eval/conftest.py`) start their own pgvector container, ingest the 193 files into it with the real model, and print the settings they ran under (k, chunk size and overlap, embedding model and its address, stored documents and chunks, corpus digest), `recall@5`, `MRR@5`, `precision@5` and each question whose source was not in the top 5. Then, for the answers, the chat model and judge settings, the means of faithfulness, answer relevancy and context precision with how many answers each rests on, the answerable questions the chat refused (not judged) and any case the judge could not mark. One line per 5 cases shows how far the answers are (`answers: 15/40 cases asked and judged`). A dead or model-less Ollama fails the answer test, naming the host (`Ollama at localhost:1 is not answering`), before or after the ingestion depending on which module runs first; a dead host does not turn into "n/a". While it runs it writes one line per phase to the terminal (`[eval +12.5s] ingestion: 40/193 files`: settings, the database name and address, the dataset check, ingestion about every tenth of the files, search), never text of the docs or a password. It records the scores as test properties, so `--junitxml=report.xml` carries them. It sets no floor itself: the floor against run 0 is in the unit tests (ADR-133, P2). It fails, never skips, when the dataset is not `reviewed`, the corpus digest is not the dataset's, Docker or Ollama is down, or the stored documents are not the corpus files. A plain `pytest` never collects it; only a path into `api/tests/eval` does. Settings come from `api/.env` and the environment, so `CHUNK_SIZE=500 uv --directory api run --group eval pytest tests/eval` is a different run, printed as such.

**Self-query (RAG-6.6, ADR-143).** Off unless `RETRIEVAL_SELF_QUERY=true`; it needs only Ollama with `qwen3:8b`, and the app refuses to start with `RETRIEVAL_MULTI_QUERY=true` or `RETRIEVAL_HYDE=true` as well, so turn those off in your env file first. Every search then makes one chat-model call to pick a docs section: about 0.6 s warm. To try it once without editing the env file: `docker compose run -d --rm --no-deps -e RETRIEVAL_SELF_QUERY=true -e RETRIEVAL_HYDE=false -e RETRIEVAL_MULTI_QUERY=false -e RETRIEVAL_RERANK=false -p 127.0.0.1:3011:3001 --name api-selfquery api`, then `docker stop api-selfquery` (in zsh, do not put the `-e` flags in a plain variable: it is not split). The results come in fused order. Neither the question nor the reply is logged; a failure logs `self-query: ...`.

**Techniques (ADR-136, ADR-137).** `RETRIEVAL_MODE=hybrid`, `RETRIEVAL_RERANK=true`, `RETRIEVAL_MULTI_QUERY=true`, `RETRIEVAL_HYDE=true` or `RETRIEVAL_SELF_QUERY=true` in the environment of the command reaches the run; the report header says `retrieval vector · no reranker`, or what ran. A reranked run needs the host `llama-server` ("Reranking") and `RERANK_URL=http://localhost:8081`, not `host.docker.internal`: pytest runs on the host. With the server down or running another file, the run fails at the start naming the host. The first entry of a technique needs `EVAL_NEW_BASELINE="why"` (its settings differ from run 0's).

**Score history (ADR-131).** A run in which both eval tests pass adds one entry to `api/eval/scores.json` and prints the mean score; commit it with any change that can move a score. A run of one module, or with a failed test, writes nothing and says why. `uv --directory api run pytest -m "not db and not redis"` (and CI) compares the newest entry with the one before (`test_committed_scores.py`): a search score must not drop, an answer score by at most 0.05, the mean by at most 0.025, and refused answers must not exceed the most any earlier run of the same series refused (3, 2, 3 passes). After a deliberate change of settings or dataset, run with `EVAL_NEW_BASELINE="why"`. If the check fails on a run you do not want to keep, `git checkout -- api/eval/scores.json`.

**Run 0 (ADR-133).** `api/eval/baseline.json` is the mean of three full runs and the floor of the unit tests. To see it: `cat api/eval/baseline.json`. If `test_baseline_frozen.py` fails, a setting default or the dataset no longer equals run 0: undo the change, or make it a new baseline in its own PR with an ADR. To make a new run 0, run the eval three times on one clean commit (`-dirty` is refused), the **first** with `EVAL_NEW_BASELINE="why"` (it starts the series; a mark on the second or third is refused), then `uv --directory api run python -m app.cli --freeze-baseline --force`. Without `--force` the command refuses to touch an existing file, and it writes nothing when the builder refuses (fewer than three runs, other settings, dataset or commit). The chat is sampled: expect the refused count to be 2 or 3 and faithfulness to move by about 0.05.

## Ports and a second checkout
`./set-ports.sh <BASE>` sets client BASE, API BASE+1, Postgres BASE+2, Redis BASE+3, Kafka BASE+4 (for example `3000` here, `4000` in a second checkout). It writes `.env`, `api/.env`, `client/.env` (`API_URL` for a client run on the host, on the new API port) and, if the development env file exists, its `CORS_ORIGINS` line. `client/.env.development` keeps `http://api:3001`: the container port never changes. Restart the stack afterwards.

`./move-env.sh [--force] <other checkout>` copies the gitignored env files (root, `api/` and `client/`). Run it before `set-ports.sh` in the new checkout.

Compose names a stack after its directory. If two checkouts have the same directory name, set `COMPOSE_PROJECT_NAME`.

## The client outside Docker
`pnpm --dir client dev --port <BASE>`. Stop the `client` container first, or use another port. Outside compose the client needs `API_URL` for the API: copy `client/.env.example` to `client/.env` (`http://localhost:3001`; `set-ports.sh` rewrites the port). Next.js reads `.env.development` before `.env`, so on the host do not keep `client/.env.development` with the container address (`http://api:3001`), or put the override in `client/.env.local` (ADR-116).

## Commands
See the command map in `CLAUDE.md`. The full backend suite is `uv --directory api run pytest` (needs Docker, about 2 minutes). The client logic tests (`lib/**/*.test.ts`, `node:test`) run with `pnpm --dir client test`; pages, components, routes, the proxy and Server Actions have no automated test (ADR-116, ADR-125).

**Ingestion on a real Kafka broker (RAG-7.4).** `uv --directory api run pytest tests/e2e/test_ingestion_real_kafka.py` starts one `apache/kafka:4.3.2` container (the image of `docker-compose.yml`, pinned by `tests/unit/test_kafka_image.py`; it is on the machine already if the stack has run) next to the Postgres container (or on `TEST_DATABASE_URL`, which must then be up), publishes corpus files and an admin upload with the real clients, runs the real consumer service, and reads `documents` and `chunks`. It needs Docker and nothing else: the embeddings are a fake (`WordEmbeddings`), so no Ollama and no compose stack, and it never touches the development broker. About 5 seconds in all, about 3 of them the broker start; the 6 tests take about 1 second. Each test has its own topic and consumer group. With Docker down or a broker that does not start in 60 seconds the fixture fails with `no Kafka for the e2e tests: the broker did not start (...)`; it never skips. A plain `pytest` collects these tests, so CI starts the broker too; `pytest -m "not db and not redis"` does not.

## Undocumented steps
- To announce the corpus to Kafka (RAG-3.2, ADR-115): `./fetch-corpus.sh` once, `docker compose up -d kafka`, then `uv --directory api run python -m app.cli --publish-corpus`. It runs on the host and reads `api/.env`, so `KAFKA_BOOTSTRAP_SERVERS` there must be the port compose publishes for Kafka (`localhost:9092` by default). It prints `published N events to document.added`. Each run sends a full set again; to try it without touching the real topic set `KAFKA_DOCUMENT_ADDED_TOPIC=<other name>`.
- To ingest the corpus (RAG-3.3 to RAG-3.5): `./fetch-corpus.sh` once, start Ollama with `bge-m3` pulled, `docker compose up -d --build api ingest` (`migrate` runs first and migrates the database; both start Postgres), then `uv --directory api run python -m app.cli --publish-corpus` on the host. `docker compose logs ingest` shows one `stored <path>: chunks=<n>`, `replaced <path>: chunks=<n>` or `already stored <path>` line per event, and after `docker compose stop ingest` the last line of that log is `consumed N events, M chunks, A already stored, K skipped`. The corpus takes a few minutes to embed. To count what is stored: `docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select count(distinct d.id), count(c.id) from documents d join chunks c on c.document_id = d.id where not d.deleted and not c.deleted"'`. A `skipped <path>` warning means that file is not stored; after fixing the cause, publish again. Publishing again refreshes only the files whose content changed (ADR-121); a removed file stays stored. An unchanged file is never re-chunked, so clear the corpus tables first after changing `CHUNK_SIZE`, `CHUNK_OVERLAP` or the embedding model, and before freezing an eval baseline on a database where files were replaced (their soft-deleted vectors stay in the search index). **This deletes every ingested row** (and any chat sources that point at them): `truncate chat_message_sources, chunk_children, chunk_contexts, chunks, documents;` in the same `psql`, then publish again (and rebuild the child chunks if small-to-big is used, and the contextual chunks if contextual retrieval is; for GraphRAG run `--build-graph` again, which removes the old chunks' nodes and builds the new ones from the entity cache without the model). A new consumer group starts at the earliest offset, so it also reads the events of earlier `--publish-corpus` runs. To read the topic again with the same group: `docker compose stop ingest`, then `docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:19092 --group document-ingestion --topic document.added --reset-offsets --to-earliest --execute`, then `docker compose up -d ingest`. The same command runs on the host (it also reads `DATABASE_URL` and `OLLAMA_EMB` from `api/.env`) with `uv --directory api run python -m app.cli --consume-documents` (Ctrl-C ends it).
- After a route or schema change: `uv --directory api run python -m app.cli --export-openapi` (a unit test fails on a stale file).
- After a change to the client's dependencies: `docker compose up -d --build --renew-anon-volumes client`, or the container keeps the old `node_modules`. It replaces only the client's `node_modules` and `.next` volumes. Do not run `pnpm install` inside the running container instead: Turbopack's cache then reports packages as missing.
- The client dev server can miss a source change on the mounted folder (for example "... is not a function" for a function that is there): `docker compose restart client`.

## Migrations and seeds
The one-off `migrate` service does both, and since RAG-6.12 makes the four checkpoint tables of the chat's memory in between (`python -m app.cli --setup-checkpointer`, ADR-150; safe to run again), and since RAG-6.13 the four tables of the long-term memory store (`python -m app.cli --setup-memory-store`, ADR-151; safe to run again) (ADR-147); `docker compose up` runs it before `api` and `ingest`. To run it alone, for example after adding a revision: `docker compose up --build migrate`. `docker compose restart api` does not migrate. A failed run keeps `api`, `ingest` and `memory` from starting: `docker compose logs migrate` says why.

## Resetting the database
`docker compose down -v` deletes the database and the queue; the next start migrates and seeds again. A database seeded before RAG-1.1 needs this: its sample users have no password.

Since RAG-1.3 the database lives in the `pgvectordata` volume and has a new migration history, so the next start seeds a fresh database. The old `pgdata` volume is not read or deleted; `docker volume ls` shows it. A host database still at revision `0003_drop_unused` fails to migrate (`Can't locate revision`): drop and recreate it.

Before RAG-1.1 the stack was started from `api/`, as compose project `api`. Its volumes are not reused and not deleted; remove them yourself when you no longer need the data.

## Common failures
| Symptom | Cause | Fix |
|---------|-------|-----|
| API container exits: `jwt_secret must be at least 32 characters` | placeholder secrets in the development env file | set both secrets |
| `port is already allocated` | another Postgres, Redis, Kafka or stack on 3000, 3001, 5432, 6379 or 9092 | `./set-ports.sh <BASE_PORT>` |
| Seeded user gets 401 with the development password | database seeded before RAG-1.1 | reset the database |
| Seeded client gets 401, or the seed fails on the role enum | database built before RAG-2.1 (old role name, ADR-111) | the maintainer resets the database (see "Resetting the database") |
| Database tests fail with `extension "vector" is not available` | the test env file sets `TEST_DATABASE_URL` to a Postgres without pgvector | install pgvector on that server, or run with `TEST_DATABASE_URL=` to use a container |
| `/search` or `/chat/stream` is 503 and the log says `query expansion: the chat model is down` or `the reply is not usable` | `RETRIEVAL_MULTI_QUERY=true` and Ollama or `qwen3:8b` does not answer, or the model's structured reply held no usable wording | start Ollama and pull the model, or set `RETRIEVAL_MULTI_QUERY=false` |
| `/search` or `/chat/stream` is 503 and the log says `hypothetical passage: the chat model is down` or `the reply holds no text` | `RETRIEVAL_HYDE=true` and Ollama or `qwen3:8b` does not answer, or answers nothing | start Ollama and pull the model, or set `RETRIEVAL_HYDE=false` |
| `/search` or `/chat/stream` is 503 and the log says `self-query: the chat model is down`, `the reply is not usable` or `the reply names no listed section` | `RETRIEVAL_SELF_QUERY=true` and Ollama or `qwen3:8b` does not answer, or answers outside the list | start Ollama and pull the model, or set `RETRIEVAL_SELF_QUERY=false` |
| `/search` or `/chat/stream` is 503 and the log says `reranker unreachable` | `RETRIEVAL_RERANK=true` but no `llama-server` on port 8081, or `RERANK_URL` says `localhost` inside a container | start the server ("Reranking" above), or use `http://host.docker.internal:8081`, or set `RETRIEVAL_RERANK=false` |
| The API refuses to start: `rerank_url must be ... on this machine` | `RERANK_URL` names another host (P1) | use `localhost`, `127.0.0.1` or `host.docker.internal` |
| `/health` is 503 for `ollama` | Ollama is not running, a model is not pulled, or `OLLAMA_*` says `localhost` in a container | see the next row; `ollama list` shows the models |
| `/health` is 503 for `kafka` in the stack | `KAFKA_BOOTSTRAP_SERVERS` is missing from `api/.env.development` | set it to `kafka:19092` |
| `--publish-corpus` prints `cannot reach Kafka: ...` | Kafka is stopped, or `KAFKA_BOOTSTRAP_SERVERS` in `api/.env` is not the published port (`docker ps` shows it) | `docker compose up -d kafka`; fix the value, or set it for one run |
| `--publish-corpus` prints `no corpus folder` or `no Markdown file` | the corpus was not fetched, or `CORPUS_DIR` points elsewhere | `./fetch-corpus.sh` |
| `ingest` keeps restarting and its log says `cannot reach Kafka: ...` | Kafka is stopped or unhealthy | `docker compose up -d kafka`; it starts again by itself |
| `ingest` exits at once with `no Markdown file in ...: run ./fetch-corpus.sh` | the corpus was not fetched (the mount is an empty folder) or `CORPUS_DIR` points elsewhere | `./fetch-corpus.sh`, then `docker compose up -d ingest` |
| `ingest` logs `skipped <path>: its content hash differs from the event` | the corpus changed after `--publish-corpus` ran | run `--publish-corpus` again |
| API exits: `cloud tracing is not allowed` | a LangSmith or LangChain tracing variable is on | unset it |
| The `worker` container stays `Exited` after Redis was stopped | the service has no restart policy | `docker compose up -d worker` |
| Containers cannot reach Ollama | Ollama is not running, or the env file says `localhost` | start Ollama; use `host.docker.internal` in `api/.env.development` |
| Browser blocks API calls from the client (CORS) | `CORS_ORIGINS` names another port | set it to the client's origin, or run `./set-ports.sh` |
| Queue tests fail to connect to `localhost:6379` | the test env file sets `TEST_REDIS_URL` and no Redis runs there | start one, or run with `TEST_REDIS_URL=` to use a container |

## Network exposure
Ports are published on `127.0.0.1`. `EXPOSE_HOST=0.0.0.0` opens them to your network, including sample users whose password is public in this repo, and a Redis and a Kafka without authentication. It also lets anyone there call `/api/v1/health`, which opens connections on every call. Do not do that on a network you do not control. Kafka tells its clients to connect to `localhost`, so using it from another machine also needs a different advertised address.

## Release
Nothing is deployed. The images a deployment would run are built and tried locally: see "Production images" below (RAG-8.1, ADR-155).

## Production images
Built for the Fargate CPU (`linux/arm64`; a Mac with Apple silicon builds it natively). From the repo root:
```
docker build --platform linux/arm64 --target production -t rag-api:prod api
docker build --platform linux/arm64 -f client/Dockerfile.production -t rag-client:prod client
```
**API** (`rag-api:prod`): `APP_ENV=production` is baked in, so it needs `DATABASE_URL` (`postgresql+asyncpg://...`, a reachable Postgres with pgvector), `JWT_SECRET` and `JWT_REFRESH_TOKEN_SECRET` (distinct, 32+ characters; without them it exits at once naming the fields), `REDIS_HOST` and `REDIS_PORT` (the default is `localhost`, which inside the container is the container itself, and `/api/v1/health` would be 503), and the Ollama and Kafka settings the app uses. The schema is a one-off run of the same image: `docker run --rm <the same -e flags> rag-api:prod sh -c "alembic upgrade head && python -m app.cli --setup-checkpointer && python -m app.cli --setup-memory-store && python -m app.seeds"`; in `production` the seeds make the roles only and no account. Then `docker run -p 127.0.0.1:3001:3001 <-e flags> rag-api:prod`, and `GET /api/v1/health/live` is 200. The worker and the consumers are the same image with another command: `arq app.worker.WorkerSettings`, `python -m app.cli --consume-documents` and `python -m app.cli --consume-turns`. The corpus is not in the image (ADR-114), so `--consume-documents` needs it mounted at `/app/assets/corpus` (`-v <corpus>:/app/assets/corpus:ro`) and exits 1 with "no Markdown file" without it, even when only admin uploads are to be ingested; how the corpus reaches ECS is a later Phase 8 ticket. Not verified: the worker and the two consumers were not run from this image.
**Client** (`rag-client:prod`): `docker run -p 127.0.0.1:3000:3000 -e API_URL=http://<api host>:3001 rag-client:prod`. `API_URL` has no `/api/v1` (the client adds it) and is read at run time, so one image fits any API; without it the server starts, `/` redirects to `/sign-in` and a page that needs the API fails with "API_URL is not set". A production build starts with `node server.js`, not `pnpm start`: `next start` is unsupported with `output: "standalone"` and logs a warning. The session cookies are `secure`, so over plain http a browser may refuse them (the sign-in form was not tried in a browser here; browsers differ on `localhost`). TLS comes with the load balancer. Both images run as a non-root user and stop on SIGTERM in under a second.

## Cloud settings (RAG-8.2, ADR-156)
Three switches say where the model, the events and the corpus come from. Every default is local, so a stack with none of them set runs as before. A cloud choice is made on purpose, and it needs its own values:

| Setting | Values (default first) | A cloud choice needs | Read by |
|---------|------------------------|----------------------|---------|
| `LLM_PROVIDER` | `ollama`, `bedrock` | `AWS_REGION`, `BEDROCK_LLM_MODEL_ID`, `BEDROCK_EMBEDDING_MODEL_ID` | 8.3 (chat model), 8.4 (embeddings) |
| `EVENTS_BACKEND` | `kafka`, `sqs` | `AWS_REGION`, `AWS_SQS_QUEUE_URL` | 8.6 |
| `CORPUS_STORE` | `local`, `s3` | `AWS_REGION`, `AWS_S3_BUCKET` | 8.7 |

The embeddings follow `LLM_PROVIDER`; there is no switch of their own. The model IDs have no default, so a boot with `bedrock` and no ID stops. None of the eight values is a secret, and no AWS credentials are settings: the SDK's own chain is used from 8.3 on.

**Nothing reads these settings yet.** Until the ticket in the last column lands, a cloud choice boots and the app still uses Ollama, Kafka and the corpus folder, so no document or question leaves the machine.

A cloud choice with a missing value stops at the boot, in `get_settings()`, with one error that names the providers and each missing setting once, never a value: `events_backend=sqs needs: aws_region, aws_sqs_queue_url`; with several, `llm_provider=bedrock, events_backend=sqs need: aws_region, ...`. Set the named variables in `api/.env` (or `api/.env.development` for the stack), or choose the local provider again. A blank line (`AWS_REGION=`) counts as not set. A value that is not one of the listed ones (`LLM_PROVIDER=openai`, `Bedrock`) is refused and names the setting. The commented block in `api/.env.example` and `api/.env.development.example` lists all eight.

Cloud values set while all three providers are local are accepted and change nothing.
