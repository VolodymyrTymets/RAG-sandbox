# RAG-8.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-30

Pattern followed: `api/app/config.py` itself. Switches that default off or local and are checked at boot: `retrieval_graph` with `_require_neo4j_settings_when_graph_is_on`, and `_require_all_langfuse_settings_or_none` (a message that lists the missing fields). Optional values use `Annotated[... BeforeValidator(_blank_to_none)] = None` (`neo4j_uri`). Tests follow `api/tests/unit/test_config_graph.py` (monkeypatch env, build `Settings()`). Docs follow ADR-155. The provider switches are a new pattern only in kind, not in mechanism, so no new module: the settings stay in `config.py`.

## Contract changes
- boundary: none (no route, event or CLI change; `api/openapi.json` unchanged).
- persisted formats: none. `RunSettings` (`api/app/schemas/eval/score_history.py`) has no field for the new settings and `scores.json` is unchanged; nothing reads them yet (checked by `test_eval_run_settings.py`, `test_baseline_frozen.py`). ADR-156 lists as follow-ups: 8.3 and 8.4 must record the provider in `RunSettings` before any eval run uses it, and must keep the eval on Ollama or refuse to run it with a cloud provider.
- configuration surface: eight new environment variables, all optional with local defaults. `docker-compose.yml` and the env files in use are not touched.

## Requirements (ordered, each independently verifiable)

### R1 — The settings and their boot check (S)
- files: `api/app/config.py` (change: three `Literal` fields, five `str | None` fields, one `model_validator`), `api/tests/unit/test_config_cloud.py` (new), `api/tests/conftest.py` (change: the eight names join the list that `isolated_settings_env` clears, because `AWS_REGION` is a variable people export)
- layer: configuration (`app/config.py`, a cross-cutting module)
- shape: `llm_provider: Literal["ollama", "bedrock"] = "ollama"`, `events_backend: Literal["kafka", "sqs"] = "kafka"`, `corpus_store: Literal["local", "s3"] = "local"`; `aws_region`, `aws_s3_bucket`, `aws_sqs_queue_url`, `bedrock_llm_model_id`, `bedrock_embedding_model_id` as optional, blank means unset, each with a comment saying which ticket reads it. One validator `_require_the_cloud_settings_of_each_cloud_provider`: a map `{provider chosen -> names of the settings it needs}`; collect the chosen cloud providers and, de-duplicated and in field order, the settings missing across them; raise one `ValueError("llm_provider=bedrock, events_backend=sqs need: aws_region, aws_sqs_queue_url, ...")`. The message names settings, never values (a queue URL carries an account id).
- test: `test_config_cloud.py` — defaults (AC1); each provider with all its values builds (AC2); each provider with each one value missing, and with it blank, fails and the message holds the missing name and not the set values (AC3, AC4, parametrized); all three cloud and nothing set lists the three providers and each missing setting once, `aws_region` included (AC4); `Bedrock` and `openai` fail naming `llm_provider` (AC5); cloud values with local providers build (AC6).
- executed how: from the repo root, `uv --directory api run python -c "from app.config import get_settings; get_settings()"` with none of the eight set (the run reads the developer's `api/.env`, so this is not the pure-defaults proof; that is the unit test): exits 0. With `LLM_PROVIDER=bedrock` only: exits 1 and prints the named error. With the three Bedrock values set: exits 0. Then the real entry point, the console script `api` (`api = "app.main:run"`), on a free port because the dev stack holds 3001: `PORT=3101 EVENTS_BACKEND=sqs uv --directory api run api` exits non-zero with an error naming `aws_region` and `aws_sqs_queue_url`, and nothing listens on 3101 (AC3 at boot, not only in a unit test).
- gates: `ruff check .`, `ruff format --check .`, `mypy`, `pytest -m "not db and not redis"`, and once, because `conftest.py` is an autouse fixture every test level uses, the full `uv --directory api run pytest` (needs Docker; output in `verification.md`), with `test_baseline_frozen.py`, `test_run_settings.py` and `test_eval_run_settings.py` named in the affected run.

### R2 — Env templates (S)
- files: `api/.env.example`, `api/.env.development.example` (change: a commented block of the eight variables with their defaults and the sentence "the cloud values are read from 8.3 on"); `api/.env.test.example` left alone (tests build `Settings` from the environment)
- layer: configuration templates (committed examples; the real `.env*` files are never touched, A6)
- test: none of the existing tests reads a `.example` file, so none is claimed; the proof is the load below.
- executed how: copy each of the two edited templates to the scratchpad, uncomment the new block, and load it with `Settings(_env_file=<copy>)`: it builds with the local defaults (AC1). Once more with dummy cloud values and the providers still local: it builds and the providers are unchanged (AC6). The development copy needs throwaway JWT secrets (two distinct, 32+ characters), because `APP_ENV=development` refuses the placeholders. Then `docker compose up -d --build` and `curl localhost:3001/api/v1/health/live` is 200 (AC7).

### R3 — Docs (S)
- files: `docs/decisions/ADR-156-cloud-settings.md` (new), `docs/decisions/ADR-105-local-rag-stack.md` (status line: the row "Cloud model or tracing APIs" is narrowed by ADR-156), `docs/RUNBOOK.md` (a "Cloud settings" section: the eight variables, which ticket reads each, the named error and how it reads), `docs/DOMAIN_GLOSSARY.md` (rows: LLM provider, Events backend, Corpus store, Cloud setting), `docs/ARCHITECTURE.md` (External integrations: "switchable by settings since RAG-8.2, default local, not yet read"), `docs/BUSINESS_MODEL.md` (the two lines quoted under "Decision for the maintainer"), `docs/features/RAG-8.2/spec.md` (AC ticked), `verification.md`.
- ADR-156 says: the switches, their defaults, the embeddings following `llm_provider`, no defaults for the model IDs, P1 held by defaults and by the fact that nothing reads the values yet, P2 untouched, and that `CLAUDE.md` P1 needs the maintainer's own edit.
- executed how: not code. `grep` the new variable names across `docs/` and `api/.env*.example` and check each appears in the RUNBOOK table and the config comments with the same spelling.

## Decision for the maintainer (F2): P1 and Phase 8
**The whole plan depends on a yes.** On a no, nothing ships: the switches have no other purpose. It narrows a settled decision: the row "Cloud model or tracing APIs" of ADR-105 ("the project is a local RAG"). ADR-156 names that row and ADR-105's status line gets a pointer to it, as ADR-106's got one to ADR-155.

**R1 does not start until `Decision:` below holds the maintainer's answer, with its date.** Signing `Approved-by:` is not that answer: the approval question asks it separately, and the answer is written here before the gate is run again.

`Decision:` yes, narrow P1, answered by the maintainer (Volodymyr) on 2026-12-30 in the approval question: cloud only when a setting chooses it on purpose; defaults, evaluation and tracing stay local; the maintainer edits `CLAUDE.md` P1 before or with the merge.

ADR-156 says one thing about P1: the maintainer's `CLAUDE.md` edit lands before or with the merge, so `CLAUDE.md` and `BUSINESS_MODEL.md` never disagree on `main`; the PR body states that the merge waits for it. (The sentence "P1 still forbids" is not used.)

Proposed wording, for the maintainer to accept or change (the agent never edits `CLAUDE.md`):
- `docs/BUSINESS_MODEL.md`, first non-negotiable: "Everything runs locally (LLM, embeddings, reranker, evaluation, tracing). No cloud model or tracing calls. The one exception is the Phase 8 AWS stand: Bedrock, SQS and S3 are used only when a setting chooses them on purpose (`LLM_PROVIDER`, `EVENTS_BACKEND`, `CORPUS_STORE`, ADR-156); every default is local, and evaluation and tracing stay local."
- `docs/BUSINESS_MODEL.md`, judgement row: "A better model exists only as a cloud API | Do not use it, unless it is the Bedrock model of Phase 8 chosen by `LLM_PROVIDER` | non-negotiable".
- `CLAUDE.md` P1 needs the same sentence, edited by the maintainer before or with the merge.

## Risks and unknowns
| Risk | Cheapest experiment |
|------|---------------------|
| **P1 vs Phase 8** (F2): the plan lets a person route documents and questions to AWS by a setting. The constitution says no. | The maintainer answers in the approval question and in `Decision:` above. No code here calls a cloud service. |
| A cloud provider selected before 8.3, 8.4, 8.6, 8.7 land boots and silently stays local. | Safe direction for P1. The RUNBOOK names the ticket that makes each switch live; the settings comments say the same. A test would only pin the gap, so none is added. |
| One `llm_provider` for chat and embeddings may not fit 8.4 (a Bedrock chat with local embeddings is plausible while 8.4 is open). | Cheap to split later: a new field with a default of "follow `llm_provider`". Recorded in the ADR. |

## Docs updated in this PR (E1)
spec, ADR-156, RUNBOOK, glossary, ARCHITECTURE, BUSINESS_MODEL, ADR-105's status line, the env templates.

## Estimate
R1 S, R2 S, R3 S. One PR, three commits (`feat: RAG-8.2 ...`, `chore: RAG-8.2 ...`, `docs: RAG-8.2 ...`).

## Out of scope
See spec: no client code, no dependency, no credentials settings, no `/health`, no SSM, no Terraform or CI, no edit of `CLAUDE.md`.
