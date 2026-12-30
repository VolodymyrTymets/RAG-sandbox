# RAG-8.2 — verification

Commands run from the repo root on 2026-12-30, branch `feat/RAG-8.2-cloud-settings`. Output is what was observed.

## Gates (each run on its own)
| Command | Result |
|---------|--------|
| `uv --directory api run ruff check .` | All checks passed! |
| `uv --directory api run ruff format --check .` | 520 files already formatted (after `ruff format` on the new test file, which had one wrapped assert) |
| `uv --directory api run mypy` | Success: no issues found in 516 source files |
| `uv --directory api run pytest tests/unit/test_config_cloud.py` | 24 passed |
| `uv --directory api run pytest -m "not db and not redis"` | 2513 passed, 596 deselected (2489 before this ticket + 24 new) |
| the affected set: `test_config_cloud.py`, `test_baseline_frozen.py`, `test_run_settings.py`, `test_eval_run_settings.py` (after the last wording fix) | 137 passed |
| `uv --directory api run pytest` (full, Docker; `conftest.py` changed) | 3103 passed, 6 errors in 186 s: see below |

**The 6 errors are the machine, not the change.** They are `test_health_probes.py::test_redis_that_answers_is_up` and five tests of `test_docker_image.py` and `test_worker_arq.py`, all at fixture setup: `Connect call failed ('127.0.0.1', 6379)`. The `redis_target` fixture uses `TEST_REDIS_URL` from the developer's own `api/.env.test` (git-ignored), which points at a Redis on 6379 that is not running (the stack publishes its Redis on 3003, `set-ports.sh`). With `TEST_REDIS_URL=redis://localhost:3003` (the tests use database 15, not the queue) the same three files give: 26 passed.

## Executed
- None of the eight set (the run reads the developer's `api/.env`, so this is not the pure-defaults proof; that is `test_every_provider_is_local_and_every_cloud_value_unset_by_default`): `get_settings()` prints `ok ollama kafka local`, exit 0.
- `LLM_PROVIDER=bedrock` alone: `ValidationError ... Value error, llm_provider=bedrock need: aws_region, bedrock_llm_model_id, bedrock_embedding_model_id` (the verb was then fixed to `needs` for one provider).
- `LLM_PROVIDER=bedrock` with `AWS_REGION`, `BEDROCK_LLM_MODEL_ID`, `BEDROCK_EMBEDDING_MODEL_ID`: `ok bedrock`, exit 0.
- The real entry point, on a free port because the stack holds 3001: `PORT=3101 EVENTS_BACKEND=sqs uv --directory api run api` prints `Value error, events_backend=sqs needs: aws_region, aws_sqs_queue_url`, exits 1, and `curl localhost:3101/api/v1/health/live` gets no answer.
- The two env templates, copied to the scratchpad with the new block uncommented and loaded with `Settings(_env_file=...)` (throwaway JWT secrets for the development one): with the defaults `ollama kafka local None` for both; with dummy cloud values and the providers still local `ollama kafka local eu-central-1` for both.
- `docker compose up -d --build` rebuilt the dev images; `curl localhost:3001/api/v1/health/live` is 200 `{"status":"ok"}`; every service is Up; `docker compose exec api python -c ...` prints `ollama kafka local`.

## Not verified
- Any call to Bedrock, SQS or S3: nothing reads the new values yet, by design (8.3, 8.4, 8.6, 8.7).
- The two env templates are edited in the working tree but not committed by me: `guard-git.py` blocks staging any `.env*` file (rule A6), including the committed `.example` ones. The maintainer commits them.
- `CLAUDE.md` P1 is not edited (the maintainer's, see ADR-156).
