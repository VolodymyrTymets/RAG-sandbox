# ADR-156 — Pick the cloud or the local provider by settings, with local as the default

- **Date:** 2026-12-30
- **Status:** accepted
- **Deciders:** maintainer (answered the P1 question of the RAG-8.2 plan on 2026-12-30)
- **Ticket:** RAG-8.2
- **Narrows:** the row "Cloud model or tracing APIs" of ADR-105

## Context
Phase 8 ends when the same code runs on this machine (Ollama, Kafka, the corpus folder) and in the AWS learning stand (Bedrock, SQS, S3), "picked by settings". ADR-105 rejected cloud model APIs because the project is a local RAG, and P1 of `CLAUDE.md` says no document, question or trace goes to a cloud service. Without a switch, the later tickets 8.3, 8.4, 8.6 and 8.7 would have nothing to read.

## Decision
- Three settings in `api/app/config.py`: `LLM_PROVIDER` (`ollama`, `bedrock`), `EVENTS_BACKEND` (`kafka`, `sqs`), `CORPUS_STORE` (`local`, `s3`). **Every default is local**, so a stack that sets nothing is the stack of run 0 (P1, P2).
- Five values only a cloud choice needs: `AWS_REGION`, `AWS_S3_BUCKET`, `AWS_SQS_QUEUE_URL`, `BEDROCK_LLM_MODEL_ID`, `BEDROCK_EMBEDDING_MODEL_ID`. Unset means `None`, and a blank line in `.env` is unset. **No defaults for the model IDs**: a default would let the boot pass with a model nobody chose.
- A cloud choice with a missing value stops the boot in `get_settings()` with one error that names the chosen cloud providers and each missing setting once, in field order. Names only: a queue URL carries an account id.
- The embeddings follow `LLM_PROVIDER`: `bedrock` means the chat model and the embeddings, hence two model IDs. There is no switch of its own.
- This ticket reads none of the values. A cloud choice therefore boots and the app still uses Ollama, Kafka and the corpus folder: the safe direction for P1.
- No AWS credential is a setting; the SDK's own chain is used from 8.3 on. No dependency is added (C2).
- P1 is narrowed, not dropped: a cloud provider is used only when a setting chooses it on purpose, and evaluation and tracing stay local. `docs/BUSINESS_MODEL.md` carries that wording. **`CLAUDE.md` P1 is the maintainer's to edit**; the edit lands before or with the merge of this ticket, so `CLAUDE.md` and `BUSINESS_MODEL.md` never disagree on `main`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A default for the model IDs (`qwen.qwen3-32b-v1:0`, the Titan ID) | the done-criterion wants a missing cloud value to stop the boot; with a default nothing is ever missing |
| A separate `EMBEDDING_PROVIDER` | the ticket lists one switch, and a chat on Bedrock with embeddings on Ollama would put two vector spaces in one corpus (8.4 records the model per document) |
| Refusing a cloud choice until its ticket lands | the values could not be tried, and a cloud-only boot check could not be tested |
| Checking the shape of the region, bucket or queue URL | not asked; the SDK reports a wrong one at its first call |

## Consequences
- Positive: the later Phase 8 tickets read settings that exist, are documented and stop the boot with a name when a value is missing.
- Accepted cost: until 8.3, 8.4, 8.6 and 8.7 land, a cloud choice is silently ignored. The RUNBOOK names the ticket that makes each switch live.
- Follow-ups for the tickets that read the switches: record the provider in `RunSettings` (`api/app/schemas/eval/score_history.py` has no field for it) before any eval run uses it (P2), and keep the eval on Ollama or refuse to run it with a cloud provider.
- 8.6 must decide what `EVENTS_BACKEND=sqs` means for `chat.turn.completed`: there is one queue URL here, the switch covers `document.added`, and the API publishes finished turns to Kafka for the `memory` service. On a stand without Kafka each turn would log a failed send and no long-term memory would be stored.
- 8.4 may want the embeddings apart from the chat model; that is a new field defaulting to "follow `llm_provider`".
- No eval score moves: no search or prompt code changed, and the frozen settings of run 0 are untouched.
