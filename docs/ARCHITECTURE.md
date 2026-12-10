# Architecture

> What the system **is** and where code belongs. Update in the same PR as any structural change (rule E1).

## Repo layout
| Path | What lives here | Deployable? | Owner |
|------|-----------------|-------------|-------|
| `api/app/` | FastAPI app: `routers/`, `schemas/`, `services/`, `models/`, `core/`, `cli/` (one module per command), `seeds/`, `workers/` | yes (API, arq worker and the `ingest` consumer: the same image, three commands) | developer |
| `api/migrations/` | Alembic revisions | with the API | developer |
| `api/tests/` | `unit/`, `integration/`, `e2e/` | no | developer |
| `client/` | Next.js app (App Router, Tailwind): the sign-in page, a home page and the session cookies (RAG-4.1, ADR-116); no chat yet | yes | developer |
| `api/assets/corpus/` | The NestJS docs Markdown (193 files, commit `520d3b0`), fetched by `fetch-corpus.sh`, git-ignored, never edited by hand (ADR-114) | no | developer |
| `docs/` | These documents and ADRs | no | developer |
| `docker-compose.yml`, `set-ports.sh`, `move-env.sh`, `fetch-corpus.sh` | the development stack and its helper scripts (ADR-106, ADR-108, ADR-109, ADR-114) | no | developer |

## Where data truth lives
Postgres is authoritative for accounts, roles, profiles, uploaded files (file bytes are stored in the database) and, since RAG-2.2, the corpus: `documents` and their `chunks` with embeddings (`vector(1024)`, HNSW index on cosine distance, ADR-112) and, since RAG-2.3, the chat: `chat_sessions` of an account, their `chat_messages` (ordered by an identity column `seq`) and `chat_message_sources`, the chunks each answer was built from, with a rank (ADR-113). The text itself comes from the `api/assets/corpus/` folder (not in Postgres or git; `documents.source_path` is relative to it). Nothing writes to the corpus or the chat tables yet. Redis holds the arq job queue and nothing authoritative; today the only job is `ping`. Kafka runs in the stack for ingestion events: since RAG-3.2 the topic `document.added` carries one event per corpus file (ADR-115), sent by `python -m app.cli --publish-corpus`. Since RAG-3.3 the `ingest` service reads it and cuts each file into chunks (ADR-118); it stores nothing yet, so the corpus tables stay empty until 3.4.

## Boundaries and contracts
| Boundary | Format | Source of truth | Generated output (never hand-edited) | Regeneration command |
|----------|--------|-----------------|--------------------------------------|----------------------|
| client to API | REST, JSON, `/api/v1`; called from the Next.js server through `API_URL`, never from the browser (ADR-116) | routers and Pydantic schemas | `api/openapi.json` | `uv --directory api run python -m app.cli --export-openapi` |
| API to worker | arq jobs over Redis | `api/app/core/queue.py` | none | none |
| API to database | SQLAlchemy async (asyncpg); vectors through `pgvector` (ADR-112) | `api/app/models/` and `api/migrations/` | none | none |
| API to Ollama | HTTP, `host.docker.internal:11434` | `OLLAMA_*` settings and `api/app/core/llm.py` (ADR-108, ADR-110) | none | none |
| API to Kafka | Kafka protocol, `KAFKA_BOOTSTRAP_SERVERS`; topic `document.added`, key `source_path`, JSON `{source_path, content_hash}` (ADR-115) | `api/app/core/events/` and `api/app/schemas/document_events.py`; the health probe is in `api/app/core/health.py` | none | none |
| Kafka to the `ingest` consumer | the same events, read in consumer group `KAFKA_INGEST_GROUP_ID`, offsets committed after each event; the file comes from `CORPUS_DIR`, mounted read-only (ADR-118) | `api/app/core/events/` (`EventConsumer`), `api/app/services/document_consumer.py`, `api/app/services/chunking.py` | none | none |

## Environments
| Env | URL | Database | Who may touch it |
|-----|-----|----------|------------------|
| local | API `localhost:3001`, client `localhost:3000` | Postgres with pgvector from `docker-compose.yml`; Kafka on `localhost:9092`; Ollama on the host | anyone |
| staging | none | | |
| production | none (out of scope) | | **not the agent** (rule C5) |

## Key flows
### 1. Sign-in
`POST /api/v1/auth/sign-in` (email and password, ADR-107) returns an access and a refresh token. There is no sign-up: users are seeded in development environments. `/auth/refresh` takes the refresh token in the `x-refresh-token` header. The database stores a sha256 of the refresh token. In the web client the sign-in page posts to a Server Action, which calls the API from the Next.js server and keeps both tokens in httpOnly cookies; the access cookie lasts 15 minutes and there is no refresh yet (ADR-116).

### 2. Boot
The API container waits for Postgres, runs migrations and seeds, then serves. The worker never migrates. A failed seed stops the boot.

### 3. Health
`GET /api/v1/health` asks Postgres, Redis, Kafka and Ollama at once: 200, or 503 naming each that is down. `GET /api/v1/health/live` only says the process is up (ADR-110).

### 4. Ingestion
`python -m app.cli --publish-corpus` (on the host) sends one `document.added` event per corpus file. The `ingest` service (`--consume-documents`) reads them from the earliest offset: it checks that the file's sha256 is the one in the event, cuts it at `#` to `####` headings and then by length (`CHUNK_SIZE` 1000, `CHUNK_OVERLAP` 200 characters), logs the chunk count, and commits the offset. A bad event or file is logged by path, skipped and committed. A chunk keeps its source file, its `chunk_index` and its heading path; 3.4 will embed and store them. A stop (SIGTERM) ends it with status 0, a dead broker with status 1 and a restart (ADR-118).

## Planned, not built yet
From the scope breakdown: embedding and storing the chunks in the same consumer (3.4; the producer RAG-3.2 and the chunking consumer RAG-3.3 are built), LangChain retrieval, SSE chat, Ragas and Langfuse evaluation, Neo4j for GraphRAG only. None of these is in the code today; the `vector` extension, the `documents`, `chunks` and chat tables, a Kafka broker and the LangChain Ollama clients (`api/app/core/llm.py`, not used by a route yet) are in place.

## External integrations
None outside this machine at runtime. At setup only, `fetch-corpus.sh` fetches the pinned NestJS docs from github.com with `git` (ADR-114). Ollama runs on the host (ADR-108). LangSmith is installed with LangChain and must stay off: the app refuses to start otherwise.

## Known constraints and landmines
- `CORS_ORIGINS` names one client origin. The client calls the API from its server, so CORS matters only for a direct call from a browser. After changing ports with `set-ports.sh`, restart the stack so the API reads the new one.
- The database image is named in two places that must stay equal: `docker-compose.yml` and `api/tests/utils/db.py`.
- To ask "is the API up", use `/api/v1/health/live`; `/api/v1/health` fails when any dependency does.
