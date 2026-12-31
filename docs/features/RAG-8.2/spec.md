# RAG-8.2 — Cloud settings

## Problem
Phase 8 ends when the same code runs locally (Ollama, Kafka, corpus folder) and in AWS (Bedrock, SQS, S3), "picked by settings". No setting says which one. The ticket row: "`LLM_PROVIDER` (ollama, bedrock), `EVENTS_BACKEND` (kafka, sqs), `CORPUS_STORE` (local, s3), AWS region, bucket, queue URL, model IDs"; done when "the local stack works unchanged with defaults; a missing cloud value stops the boot with a named error".

## Goal / business value
The switches the later tickets read: 8.3 (chat model), 8.4 (embeddings), 8.6 (events), 8.7 (corpus). Code only, nothing on AWS. Every default stays local, so P1 holds for anyone who sets nothing, and no eval score moves (P2: run 0's frozen defaults are not touched).

## Scope
- in: eight new fields in `api/app/config.py` (`Settings`): `llm_provider`, `events_backend`, `corpus_store`, `aws_region`, `aws_s3_bucket`, `aws_sqs_queue_url`, `bedrock_llm_model_id`, `bedrock_embedding_model_id`; a validator that, for each cloud provider chosen, lists the cloud values still missing; a unit test file; commented entries in the two env templates that hold app settings (`.env.example`, `.env.development.example`); RUNBOOK, glossary, ARCHITECTURE and one ADR.
- **out (explicit):** reading any of the new values (Bedrock, SQS and S3 clients are 8.3, 8.4, 8.6, 8.7); a new dependency (`boto3`, `langchain-aws`: C2); AWS credentials or profile settings (the default boto chain, SSO profile, is 8.3's); `/health` changes (8.10); secrets in SSM (8.11); a format check of the region, bucket or queue URL; Terraform, CI; editing `CLAUDE.md` (see open question 1).

## Acceptance criteria
- [x] AC1 Given no new variable set, then `Settings()` has `llm_provider="ollama"`, `events_backend="kafka"`, `corpus_store="local"`, all five cloud values `None`, and every other field as before.
- [x] AC2 Given `LLM_PROVIDER=bedrock` with `AWS_REGION`, `BEDROCK_LLM_MODEL_ID` and `BEDROCK_EMBEDDING_MODEL_ID` set, then `Settings()` builds.
- [x] AC3 Given `LLM_PROVIDER=bedrock` with any of those three missing or blank, then the boot error names each missing setting and no value.
- [x] AC4 The same for `EVENTS_BACKEND=sqs` (needs `AWS_REGION`, `AWS_SQS_QUEUE_URL`) and `CORPUS_STORE=s3` (needs `AWS_REGION`, `AWS_S3_BUCKET`); when several providers are cloud, one error names those providers and lists every missing setting once, `aws_region` included.
- [x] AC5 An unknown provider (`LLM_PROVIDER=openai`, `Bedrock`) fails and names the field.
- [x] AC6 Cloud values set while all three providers are local are accepted and change nothing.
- [x] AC7 The local stack (`docker compose up -d --build`) still starts and `GET /api/v1/health/live` is 200; `test_baseline_frozen.py` and the suite pass.
- [x] AC8 Docs in the same PR (E1): ADR-156, RUNBOOK settings table, glossary rows, ARCHITECTURE line. The env templates (`api/.env.example`, `api/.env.development.example`) are edited but pending: the guard hook blocks the agent staging any `.env*` file (A6), so the maintainer commits them.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| `AWS_REGION=` (blank line in `.env`) | the same as unset | `_blank_to_none` (existing) |
| Cloud provider chosen, value missing | boot stops in `get_settings()`, not on first use | existing `Settings` validators |
| A provider is cloud but no code reads it yet | boots, and the app still uses the local one: the safe direction (P1); the RUNBOOK says which ticket makes each switch live | this plan |
| Secrets | none of the new values is a secret (region, names, an ID); no credentials are read | A6 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | P1 ("no cloud model, no document to a cloud service") and BUSINESS_MODEL's non-negotiables conflict with Phase 8 as a whole. ADR-155 reworded only the images. | This ticket only adds switches that default to local. ADR-156 records that a cloud provider is allowed only when its setting is chosen on purpose. `CLAUDE.md` P1 is the maintainer's: I do not edit it, and the PR asks them to. BUSINESS_MODEL's line is reworded in this PR. | Answered yes by the maintainer, 2026-12-30 (see `Decision:` in the plan) |
| 2 | Is there a separate switch for the embeddings? | No: the ticket lists one `LLM_PROVIDER`, and 8.4 swaps bge-m3 for Titan with no switch of its own. `bedrock` means chat and embeddings, hence two model IDs. | Only if 8.4 wants them apart |
| 3 | Names not in the ticket | `AWS_REGION` (the boto3 name), `AWS_S3_BUCKET`, `AWS_SQS_QUEUE_URL`, `BEDROCK_LLM_MODEL_ID`, `BEDROCK_EMBEDDING_MODEL_ID`. The one bucket is for the corpus; 8.9 may use a prefix of it. | No |
| 4 | Defaults for the model IDs | None: a default would let the boot pass with a model nobody chose, and the done-criterion wants a missing value to stop it. 8.3 and 8.4 name the IDs in the runbook. | No |
