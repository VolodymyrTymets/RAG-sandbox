# Business model

> Why this project exists. This file is the **tie-breaker** the agent uses when two technically valid options collide.

## What this product is
A test project for learning and practising RAG (Retrieval-Augmented Generation): a local RAG over the NestJS docs (docs.nestjs.com, Markdown). It measures a simple baseline and then improves search one technique at a time. The users are its developer, and the two seeded roles, admin and client.

## Ranked goals
1. Learn and practise RAG: understand each technique that is applied.
2. Measured search quality: every technique is compared with the baseline.
3. Delivery speed.

## Non-negotiables (never trade these for speed)
- Everything runs locally (LLM, embeddings, reranker, evaluation, tracing). No cloud model or tracing calls. The one exception is the Phase 8 AWS stand: Bedrock, SQS and S3 are used only when a setting chooses them on purpose (`LLM_PROVIDER`, `EVENTS_BACKEND`, `CORPUS_STORE`, ADR-156); every default is local, and evaluation and tracing stay local.
- Eval runs stay comparable: the golden dataset and baseline settings never change silently; one change per run.
- No guessed answers: when the docs do not cover a question, the chat says "not found in the docs".
- The whole stack runs on a 16 GB machine.

## Explicitly out of scope (first phase)
- Production deployment of the app (the images are built in Phase 8, RAG-8.1, ADR-155), multi-tenancy, model fine-tuning, non-Markdown formats (PDF, HTML).
- Admin document upload until search works (Phase 7 follows Phase 6).

## Judgement examples
| Situation | Decide this way | Because |
|-----------|-----------------|---------|
| A library hides a technique behind one call, or writing it takes longer but shows how it works | Choose the one that shows how it works | goal 1 |
| A quick change would speed delivery but mixes two changes into one eval run | Split them | goal 2 ranks above goal 3 |
| A better model exists only as a cloud API | Do not use it, unless it is the Bedrock model of Phase 8 chosen by `LLM_PROVIDER` | non-negotiable |

## Plan
The task list, done criteria and open questions live in the "RAG - test project: Scope breakdown" doc (https://claude.ai/artifact/C1KD66JAK5974gWzvTtdcm). Task IDs there give ticket IDs: `RAG-<id>`.
