# ADR-130 — The chat's answers are scored by Ragas metrics with the local chat model as judge

- **Date:** 2026-12-15
- **Status:** accepted; amended by ADR-131 (two eval modules, session-scoped setup)
- **Deciders:** maintainer (approved the plan of RAG-5.4; chose a separate `eval` dependency group when the image build failed)
- **Ticket:** RAG-5.4

## Context
5.3 scores the search. Nothing scored what the chat says, so run 0 (5.6) and the techniques of Phase 6 could not be compared on answer quality. The ticket names Ragas. The whole stack runs locally on a 16 GB machine (P1, P4): no cloud judge, no second model.

## Decision
- **Three metrics, Ragas legacy API** (`single_turn_ascore`): `Faithfulness` (are the answer's claims supported by the contexts), `ResponseRelevancy` (reported as *answer relevancy*: the judge writes questions the answer would fit, and their embeddings are compared with the real question), and `LLMContextPrecisionWithReference` (reported as *context precision*: are the retrieved chunks useful for the expected answer, weighted by rank). Context precision uses the case's `expected_answer` as reference, because the dataset has one.
- **Answers come from the real chat path** (`ChatAnswerer`: `ChatService.retrieve` with `RETRIEVAL_MAX_DISTANCE`, then `stream_answer`), with the app's prompt, `RETRIEVAL_TOP_K` and the chat model at its default temperature: the baseline is frozen (P2). The contexts given to the judge are the texts of the chunks the model was given.
- **The judge is the chat model** (`qwen3:8b`, temperature 0, `reasoning=False`); answer relevancy uses `bge-m3`. No new model (P4), nothing leaves the machine (P1): `RAGAS_DO_NOT_TRACK=true` is set in `tests/conftest.py`, the LLM and embeddings are always passed in (Ragas' own default is a cloud model), and the cloud-tracing guard of 5.3 still runs first.
- **A refused answer is not judged.** An answerable question the chat answers with "not found in the docs" has no claims to check: Ragas scored such a sample 0 on all three in the spike, which would mix "the chat refused" into "the answer was unfaithful". The case is left out of the three means, counted and listed.
- **A mark the judge cannot give is missing, never 0.** Only an unparsable or cut-off judge reply (`RagasOutputParserException`, `LLMDidNotFinishException`) and a NaN are a missing mark for that metric and case; they are left out of that metric's mean and counted. A dead host or any other error stops the run (D5). A run in which no case got any mark raises, so "n/a" cannot pass as a result.
- **Ragas lives in test code, in its own dependency group.** `app/` imports no Ragas; the scoring and the report are `app/services/eval/answer_scorer.py` over two protocols, and `tests/utils/eval/ragas_judge.py` is the only importer. The group is `eval`, left out of `default-groups`, so `uv sync`, CI and the Docker images skip it: `ragas` needs `scikit-network`, which has no Python 3.14 wheel for Linux, and the `development` image (which installs the `dev` group) failed to build on it for lack of a compiler. The eval command is `uv --directory api run --group eval pytest tests/eval`.
- **Both eval tests share one module** (`tests/eval/test_eval_retrieval.py`): the module fixtures build the database and ingest the corpus once; a second module would ingest it again (9 minutes). No score floor (5.6 sets it from run 0).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Hand-written judge prompts, no Ragas | ADR-128 chose no library for two short formulas; an LLM judge is not one, and the ticket names Ragas. The inputs, the variants, the exclusions and the failures are kept visible instead |
| Ragas collections API (`llm_factory`) | needs an OpenAI client pointed at Ollama; the legacy wrappers take the repo's own `ChatOllama`. The deprecation warnings are accepted; the adapter is one file |
| A cloud or a second, bigger local judge | P1; P4 |
| Counting a refused answer as 0 | it mixes the chat's refusal (P3) into answer quality; the refusal count is reported beside the means |
| Turning an unscorable mark into 0 | hides judge failures as bad answers (D5) |
| Ragas in the `dev` group | breaks `docker build --target development` (above) |
| A separate test module for the answers | ingests the corpus twice |
| Making answers deterministic | would change the baseline chat (P2) |

## Consequences
- Positive: three answer scores beside the three retrieval scores in one run, and a judge whose every exclusion is counted.
- Accepted costs: the run takes about an hour (see `docs/EVALUATION.md`). The judge is the model that wrote the answers, so it may favour its own style. The answers are sampled and the judge is an 8B model, so two runs on the same settings can differ: compare techniques on differences larger than that spread. Ragas' legacy API is deprecated for 1.0. The judge's unit tests run only with the `eval` group, and mypy ignores a missing `ragas` (`WHY:` in `pyproject.toml`) because CI does not install it.
- Memory (P4): `qwen3:8b` and `bge-m3` loaded together, as the chat already needs; one more Postgres container, as in 5.3.

## Revisit when
5.6 shows the spread between runs is too large for the baseline, a second local judge fits the machine, or Ragas removes the legacy API.
