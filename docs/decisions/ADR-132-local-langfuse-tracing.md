# ADR-132 — The chat is traced to a Langfuse on this machine, off unless asked for

- **Date:** 2026-12-16
- **Status:** accepted
- **Deciders:** maintainer (chose the current Langfuse as opt-in, the `langfuse` SDK and full-text traces; approved the plan of RAG-5.5)
- **Ticket:** RAG-5.5

## Context
A chat answer left no record of which chunks were found, at what distance, what the model was asked and how long each step took, and run 0 (5.6) needs a p95 latency. Everything runs locally (P1) on a 16 GB machine (P4).

## Decision
- **Langfuse server v4 in `docker-compose.yml`, under the profile `tracing`:** web, worker and their own Postgres, ClickHouse, Redis and MinIO, with pinned images (Redis only to its major version; MinIO by digest: the image upstream uses publishes no free version tags). Only the web UI is published, on `127.0.0.1`; the other five are on an `internal: true` network. Telemetry and sign-up are off. Its secrets come from the git-ignored `.env.langfuse`.
- **Opt-in twice:** the services start only with `--profile tracing`, and the API traces only when `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are all set. Some of the three stops the boot.
- **Only a local address:** `localhost`, `127.0.0.1`, `host.docker.internal` or `langfuse-web`, without credentials in the URL. Anything else stops the boot, because the SDK's own default is the cloud.
- **The `langfuse` SDK behind our own seam** (`app/core/tracing.py`: `ChatTracer`, `ChatTrace`), with its own OpenTelemetry provider. Without one the SDK takes the global provider, and other libraries' spans would go to Langfuse.
- **Spans written by hand, no LangChain callback:** `chat` with `retrieval` and, when the model is asked, `generation`. The route shows each step, and the callback would also need the `langchain` package.
- **The route traces, the service does not.** `ChatService` and the eval run behave as before, so scores cannot move (P2). A trace starts with retrieval, so 401, 404 and 422 leave none, and a `yield` dependency ends it after the stream on every path (`error` or `cancelled` when it did not finish).
- **Full text** of the question, chunks, prompt and answer, with the account and chat ids.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Langfuse v2 (one container and Postgres) | the maintainer chose the current one; it was to be reported back if it did not fit |
| Langfuse Cloud | P1 |
| LangChain `CallbackHandler` | hides the steps, needs `langchain`, and does not cover the retrieval, which is our own code |
| OpenTelemetry instrumentation of the whole API | the ticket asks for chat traces; other requests would fill Langfuse |
| Traces in our own Postgres, p95 in code | rebuilds the tool the ticket names |

## Consequences
- Positive: each chat request can be read step by step, and Langfuse gives latency percentiles.
- **Users' questions and answers are kept in Langfuse without expiry**, outside the app's soft delete. The Langfuse login guards them. Accepted by the maintainer.
- Memory (P4): about 2.4 GiB idle and 3.1 GiB after chats, ClickHouse alone 1.9 GiB. Model speed about 3% lower. The machine was already swapping heavily (`docs/features/RAG-5.5/measurements.md`). Stop the profile when it is not needed, above all for an eval run.
- With Langfuse down the chat answers as before; those traces are lost and the API logs export warnings.
- The web container must publish a port, so it can reach the internet. Langfuse checks for updates when a signed-in user loads the UI, and no setting was found to turn that off.

## Status note (RAG-6.13, ADR-151)
Two steps were added without changing the rest: a `recall` observation in the `chat` trace when memories were found, and a `memory-extract` trace per turn handled by the `memory` service. Memory text is traced, as the maintainer decided, and so is the text of an operation the extractor proposed, even one the writer then refused (a text that looked like a secret or a contact detail): it is local (P1), without expiry, and a third copy of what the user said.

## Revisit when
The machine cannot hold it beside an eval run, traces need to expire, or a second request type is worth tracing.
