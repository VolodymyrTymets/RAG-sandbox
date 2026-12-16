# RAG-5.5 — Local Langfuse traces and p95 latency for the chat

## Problem
A chat answer leaves no record of what happened on the way to it: which chunks were found, at what distance, what the
model was asked, and how long each step took. There is no latency figure for run 0 (5.6).

## Goal / business value
Goal 2 (measured quality): the results log has a "p95 latency" column. Goal 1: a trace shows each step of the RAG.

## Scope
- in: a Langfuse server in `docker-compose.yml`, off unless asked for; one trace per chat request of
  `POST /api/v1/chat/stream` with a retrieval step and a generation step; p95 latency read in the Langfuse UI; docs.
- **out (explicit):** tracing of `/search`, ingestion, the eval run and the dataset drafting; token counts and costs;
  scores sent to Langfuse; a p95 computed by our code or added to `eval/scores.json`; filling the results log (5.6);
  data retention or deletion of traces; any client (`client/`) change.

## Acceptance criteria
- [ ] AC1 With tracing configured, each chat request of a live account that reaches retrieval appears in Langfuse as one trace.
- [ ] AC2 The trace holds the question, the retrieved chunks with their distances, the prompt, the answer and the duration of each step.
- [ ] AC3 The Langfuse UI shows p95 latency of the chat traces.
- [ ] AC4 With tracing not configured (the default), the chat behaves as before and nothing is sent anywhere.
- [ ] AC5 With Langfuse configured but down, the chat answers as before.
- [ ] AC6 The API refuses to boot with a Langfuse address that is not local (P1), and Langfuse's own telemetry is off.
- [ ] AC7 The memory the Langfuse services use is measured and written down (P4).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| "Not found in the docs" (no chunk near enough) | trace with the retrieval step, no generation step, the fixed text as output | ADR-123 |
| Retrieval fails (503) | trace marked as error | assumption |
| Model or store fails during the stream (`error` event) | trace marked as error, with the partial answer | assumption |
| Client disconnects mid-answer | trace ends, marked as cancelled | assumption |
| 401, 404 (chat of another account), 422 | no trace: no chat turn happened | assumption |
| Some of the three `LANGFUSE_*` settings set, not all | boot fails, naming the settings, never their values | assumption |

## Decisions already taken (maintainer, 2026-12-16)
- Current Langfuse (server v4), opt-in; if it does not fit the machine, stop and report.
- New runtime dependency: the `langfuse` SDK.
- Traces hold full text. They stay on this machine; the Langfuse login is what guards users' questions.

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | How is p95 recorded for run 0? | read from the Langfuse UI by hand; 5.6 decides over which questions | no (5.6) |
