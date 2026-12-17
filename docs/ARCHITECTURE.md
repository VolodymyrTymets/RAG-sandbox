# Architecture

> What the system **is** and where code belongs. Update in the same PR as any structural change (rule E1).

## Repo layout
| Path | What lives here | Deployable? | Owner |
|------|-----------------|-------------|-------|
| `api/app/` | FastAPI app: `routers/`, `schemas/`, `services/`, `models/` (these three split into `auth/`, `files/`, `embedding/`, `chat/`, ADR-119), `core/`, `cli/` (one module per command), `seeds/`, `workers/` | yes (API, arq worker and the `ingest` consumer: the same image, three commands) | developer |
| `api/migrations/` | Alembic revisions | with the API | developer |
| `api/tests/` | `unit/`, `integration/`, `e2e/`, and `eval/` (RAG-5.3, RAG-5.4, ADR-129: collected only on its path; needs the `eval` dependency group, ADR-130) | no | developer |
| `client/` | Next.js app (App Router, Tailwind): the sign-in page and the session cookies (RAG-4.1, ADR-116), and the chat page at `/` with the stream route `app/api/chat/stream` and the session renewal in `proxy.ts` (RAG-4.6, ADR-125, ADR-126) | yes | developer |
| `api/assets/corpus/` | The NestJS docs Markdown (193 files, commit `520d3b0`), fetched by `fetch-corpus.sh`, git-ignored, never edited by hand (ADR-114) | no | developer |
| `api/eval/` | The golden dataset, `golden_dataset.json`, committed; drafted by `python -m app.cli --draft-golden-dataset` from the corpus with the local chat model (RAG-5.1, ADR-127), `scores.json` (the score history, ADR-131) and `baseline.json` (run 0, ADR-133; both committed). `eval/` is the fifth feature folder of `services/`, `schemas/` and `models/` (no model yet) | no | developer |
| `docs/` | These documents and ADRs | no | developer |
| `docker-compose.yml`, `set-ports.sh`, `move-env.sh`, `fetch-corpus.sh` | the development stack and its helper scripts (ADR-106, ADR-108, ADR-109, ADR-114) | no | developer |

## Where data truth lives
With tracing on, Langfuse also keeps a copy of each traced question, its chunks, the prompt and the answer, in its own volumes, without expiry and outside the soft delete (ADR-132). Nothing reads it back into the app.

Postgres is authoritative for accounts, roles, profiles, uploaded files (file bytes are stored in the database) and, since RAG-2.2, the corpus: `documents` and their `chunks` with embeddings (`vector(1024)`, HNSW index on cosine distance, ADR-112) and, since RAG-2.3, the chat: `chat_sessions` of an account, their `chat_messages` (ordered by an identity column `seq`) and `chat_message_sources`, the chunks each answer was built from, with a rank (ADR-113); since RAG-4.4 each finished turn of the chat is stored there (ADR-124). The text itself comes from the `api/assets/corpus/` folder (not in git; `documents.source_path` is relative to it; Postgres holds it cut into chunks). Since RAG-3.4 the `ingest` consumer writes the corpus tables (ADR-120, ADR-121); the chat stream writes the chat tables. Redis holds the arq job queue and nothing authoritative; today the only job is `ping`. Kafka runs in the stack for ingestion events: since RAG-3.2 the topic `document.added` carries one event per corpus file (ADR-115), sent by `python -m app.cli --publish-corpus`. The `ingest` service reads it, cuts each file into chunks (ADR-118), embeds them and stores them (ADR-120).

## Boundaries and contracts
| Boundary | Format | Source of truth | Generated output (never hand-edited) | Regeneration command |
|----------|--------|-----------------|--------------------------------------|----------------------|
| client to API | REST, JSON, `/api/v1` (with `POST /search`, RAG-3.6, and the two `GET /chat/sessions` routes, RAG-4.4), and one server-sent-events stream, `POST /chat/stream` (ADR-117); called from the Next.js server through `API_URL`, never from the browser (ADR-116) | routers and Pydantic schemas | `api/openapi.json` | `uv --directory api run python -m app.cli --export-openapi` |
| browser to the Next.js server | `POST /api/chat/stream`, same origin only, body `{question, session_id?}`, answered with the API's event stream unchanged; 401, 403, 404, 422, 502, 503 without a body (ADR-125) | `client/app/api/chat/stream/route.ts` and `client/lib/chat-request.ts` | none | none |
| API to worker | arq jobs over Redis | `api/app/core/queue.py` | none | none |
| API to database | SQLAlchemy async (asyncpg); vectors through `pgvector` (ADR-112) | `api/app/models/` and `api/migrations/` | none | none |
| API to Ollama | HTTP, `host.docker.internal:11434`; the chat model is streamed token by token; the embeddings are one question at a time for the chat and in batches for ingestion | `OLLAMA_*` settings and `api/app/core/llm.py` (ADR-108, ADR-110, ADR-117) | none | none |
| API to Langfuse (optional) | OTLP over HTTP from the SDK's own threads, to a local address only; one trace per chat request (ADR-132) | `LANGFUSE_*` settings and `api/app/core/tracing.py` | none | none |
| API to Kafka | Kafka protocol, `KAFKA_BOOTSTRAP_SERVERS`; topic `document.added`, key `source_path`, JSON `{source_path, content_hash}` (ADR-115) | `api/app/core/events/` and `api/app/schemas/embedding/document_events.py`; the health probe is in `api/app/core/health.py` | none | none |
| Kafka to the `ingest` consumer | the same events, read in consumer group `KAFKA_INGEST_GROUP_ID`, offsets committed after each event; the file comes from `CORPUS_DIR`, mounted read-only (ADR-118); the chunks are embedded by Ollama in batches and written to Postgres (ADR-120) | `api/app/core/events/` (`EventConsumer`), `api/app/services/embedding/document_consumer.py`, `chunking.py` and `document_store.py` | none | none |

## Environments
| Env | URL | Database | Who may touch it |
|-----|-----|----------|------------------|
| local | API `localhost:3001`, client `localhost:3000` | Postgres with pgvector from `docker-compose.yml`; Kafka on `localhost:9092`; Ollama on the host | anyone |
| staging | none | | |
| production | none (out of scope) | | **not the agent** (rule C5) |

## Key flows
### 1. Sign-in
`POST /api/v1/auth/sign-in` (email and password, ADR-107) returns an access and a refresh token. There is no sign-up: users are seeded in development environments. `/auth/refresh` takes the refresh token in the `x-refresh-token` header. The database stores a sha256 of the refresh token. In the web client the sign-in page posts to a Server Action, which calls the API from the Next.js server and keeps both tokens in httpOnly cookies (ADR-116). The access cookie lasts 14 minutes; when it is gone, `client/proxy.ts` exchanges the refresh token for a new pair, one call per token (ADR-126).

### 2. Boot
The API container waits for Postgres, runs migrations and seeds, then serves. The worker never migrates. A failed seed stops the boot.

### 3. Health
`GET /api/v1/health` asks Postgres, Redis, Kafka and Ollama at once: 200, or 503 naming each that is down. `GET /api/v1/health/live` only says the process is up (ADR-110).

### 4. Ingestion
`python -m app.cli --publish-corpus` (on the host) sends one `document.added` event per corpus file. The `ingest` service (`--consume-documents`) reads them from the earliest offset: it checks that the file's sha256 is the one in the event, cuts it at `#` to `####` headings and then by length (`CHUNK_SIZE` 1000, `CHUNK_OVERLAP` 200 characters), embeds the text of each chunk with bge-m3, writes the document and its chunks in one transaction, and commits the offset. A stored file with the same hash is neither embedded nor changed; with another hash its old chunks are soft-deleted and the new ones stored in one transaction (ADR-121). A soft-deleted document is left alone. A bad event or file, or a file whose data Ollama or Postgres keeps refusing, is logged by path, skipped and committed. A chunk keeps its source file, its `chunk_index` and its heading path. A stop (SIGTERM) ends it with status 0; a dead broker, Ollama or Postgres with status 1 and a restart, the event uncommitted (ADR-118, ADR-120).

### 5. Chat
`POST /api/v1/chat/stream` (a signed-in account, ADR-117): `RetrievalService` embeds the question with bge-m3 and reads the nearest `RETRIEVAL_TOP_K` live chunks from Postgres on its own short session; when even the nearest is farther than `RETRIEVAL_MAX_DISTANCE` (0.55) none of them is used (ADR-123); `ChatService` builds the prompt and streams qwen3:8b's tokens; the route sends them as `token` events, then one `sources` event with the file and heading path of each chunk given to the model (empty for a "not found" answer, ADR-122), then `done` with the chat's `session_id` (or one `error` if the model or the store fails after the start; a failure before it is a 503). With no chunk the answer is "not found in the docs" and the model is not called. The turn is stored after the last token and before `sources` (ADR-124): `ChatHistoryService` writes the question, the answer and one row per chunk in one transaction, in the chat named by the request's `session_id` or in a new one. The chat routes refuse a deleted account, and a chat of another account is a 404. `GET /chat/sessions` and `GET /chat/sessions/{session_id}/messages` read them back. When `LANGFUSE_*` is set, the route also writes one trace per request (ADR-132): `chat` with `retrieval` and `generation`, started when retrieval starts and ended after the stream. Earlier turns are not put in the prompt. In the web client the chat page at `/` loads the account's chats and, with `?chat=<id>`, that chat's messages on the Next.js server; a question goes to `POST /api/chat/stream`, and the browser draws the events as they arrive, the answer as Markdown (ADR-125).

### 6. Search
`POST /api/v1/search` (any signed-in account) is the retrieval step of the chat on its own: the same `RetrievalService`, up to `top_k` (1 to 20, default `RETRIEVAL_TOP_K`) chunks with their file, heading path, text and cosine distance, nearest first. No chat model and no distance limit: that one is the chat's (ADR-123). It hands out stored text to every account, which is right for the public docs only: revisit with admin uploads (7.1).

### 7. Golden dataset
`python -m app.cli --draft-golden-dataset` (on the host, needs Ollama and the corpus folder, not Postgres or Kafka): `PassagePicker` cuts the corpus with the same chunker, picks one passage in each of 40 files by a seeded hash order, and `DatasetDrafter` asks `qwen3:8b` (temperature 0, structured reply) for a question and an answer for each, then for six fixed topics the docs do not cover. The file is written once, after every case is valid, and an existing one is not replaced without `--force` (P2, ADR-127). `python -m app.cli --review-golden-dataset` (RAG-5.2, read-only, needs neither Ollama nor Postgres) checks every source of the file against the corpus folder, with the same chunker, and prints a Markdown review sheet: a source is found when its excerpt is in the file and in a chunk of it, and the corpus digest must equal the one in `meta`; exit 1 on a problem or a warning. The hand review is done (46 cases kept, `reviewed: true`, `docs/features/RAG-5.2/review.md`). A full run of the eval tests adds its six scores and their mean to `api/eval/scores.json`, and a unit test fails when the newest run is worse than the one before (RAG-5.4.a, ADR-131). `uv --directory api run --group eval pytest tests/eval` (RAG-5.3, ADR-128, ADR-129; needs the `eval` group, ADR-130, and Docker, Ollama with bge-m3 and the corpus folder) copies a migrated database, ingests the corpus into it with the real `DocumentConsumerService`, and `RetrievalScorer` asks `RetrievalService.search` for the top 5 chunks of each answerable case: it prints recall@5, MRR@5 and precision@5 with the settings they were measured under (metrics and the log of runs: `docs/EVALUATION.md`), and records them as test properties. It scores raw retrieval (no `RETRIEVAL_MAX_DISTANCE`), sets no floor, and is never collected by a plain `pytest`. In the same run and on the same database (RAG-5.4, ADR-130; the command is `uv --directory api run --group eval pytest tests/eval`, because Ragas is in a dependency group that `uv sync`, CI and the images skip), `AnswerScorer` asks the real chat path (`ChatAnswerer`: `ChatService.retrieve` with `RETRIEVAL_MAX_DISTANCE`, then `stream_answer`, the baseline prompt and model) each answerable question and has a judge give the answer its marks: `RagasJudge` (`tests/utils/eval/ragas_judge.py`, the only code that imports Ragas) runs faithfulness, answer relevancy and context precision on `qwen3:8b` at temperature 0 with `bge-m3`, locally. A refused answer is not judged, and a mark the judge cannot give is left out of its mean and counted (ADR-130).

Run 0 (RAG-5.6, ADR-133): `python -m app.cli --freeze-baseline` (read-only on the history, needs no Docker or Ollama) takes the last three entries of `scores.json`, which must share one clean commit, settings and dataset (only the first may carry `EVAL_NEW_BASELINE`), and writes `api/eval/baseline.json` (their mean, spread and source runs), refusing to replace it without `--force`. `tests/unit/test_baseline_frozen.py` fails when the golden dataset or a frozen default of `app/config.py` differs from it, and `test_committed_scores.py` holds every committed run of run 0's series (the entries from its marker to the next one, `ScoreRegression.baseline_series`) to it (the floor, `ScoreRegression.below_baseline`).

## Planned, not built yet
From the scope breakdown: Neo4j for GraphRAG only. The Ragas answer scores (5.4) and the retrieval scores (5.3) exist. None of these is in the code today; the `vector` extension, the `documents`, `chunks` and chat tables, a Kafka broker and the LangChain Ollama clients (`api/app/core/llm.py`) and the streaming chat route (RAG-4.2) with its stored history (RAG-4.4) are in place.

## External integrations
None outside this machine at runtime, except the update check of the optional Langfuse web UI (ADR-132). At setup only, `fetch-corpus.sh` fetches the pinned NestJS docs from github.com with `git` (ADR-114). Ollama runs on the host (ADR-108). LangSmith is installed with LangChain and must stay off: the app refuses to start otherwise. Langfuse is the optional `tracing` profile of the compose file, on this machine; its update check runs when a signed-in user loads the UI.

## Known constraints and landmines
- `CORS_ORIGINS` names one client origin. The client calls the API from its server, so CORS matters only for a direct call from a browser. After changing ports with `set-ports.sh`, restart the stack so the API reads the new one.
- The database image is named in two places that must stay equal: `docker-compose.yml` and `api/tests/utils/db.py`.
- To ask "is the API up", use `/api/v1/health/live`; `/api/v1/health` fails when any dependency does.
