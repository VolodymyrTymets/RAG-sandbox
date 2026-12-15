# RAG-5.4 — Answer metrics with Ragas: faithfulness, answer relevance, context precision

## Problem
5.3 scores the search (recall@5, MRR@5, precision@5) but nothing scores what the chat *says*. A technique of Phase 6 can find the right chunk and still produce an answer that invents facts, drifts off the question, or is built on irrelevant context. There is no number for that, so run 0 (5.6) would compare retrieval only.

## Goal / business value
Goal 2 (measured quality, every technique against the baseline) and goal 1 (learn each technique: Ragas hides an LLM-as-judge behind one call, so the plan keeps the judge, its inputs and its failure cases visible, and the score aggregation is our own short code). The scores are inputs of run 0, so their definitions are frozen with it (P2). Everything stays local (P1): the judge is the local chat model.

## Scope
- in: the eval test (`pytest tests/eval`) also asks the real chat path (`ChatService.retrieve` with `RETRIEVAL_MAX_DISTANCE`, then `stream_answer`, the baseline prompt and model, unchanged) the 40 answerable golden questions, and has Ragas score each answer: **faithfulness**, **answer relevancy**, **context precision** (the variant with the case's `expected_answer` as reference).
- in: the judge is `qwen3:8b` through Ollama (temperature 0), the embeddings for answer relevancy are `bge-m3`; Ragas telemetry off; the report prints the means, how many answers were refused, how many were not scorable, and the settings the scores were measured under.
- in: Ragas as a dependency of its own `eval` group (needs explicit approval, C2; not in the default sync, CI or the images), behind a small `AnswerJudge` protocol so scoring code and unit tests import no Ragas.
- in: an ADR for the choices (metric variants, judge model, refused and NaN handling), the glossary, `EVALUATION.md`, the runbook.
- **out (explicit):** run 0 and a score floor (5.6), Langfuse and latency (5.5), a different or bigger judge model, scoring the 6 not-answerable cases or the share the chat refuses correctly (own ticket, P3), Ragas test-set generation, a CLI command, an HTTP route, any change to retrieval, chunking, prompt, settings, model or dataset, the GitHub Action (T4), making answers deterministic.

## Acceptance criteria
- [x] AC1 Given Docker, Ollama with `qwen3:8b` and `bge-m3`, and the corpus, when `pytest tests/eval` runs, it prints the 5.3 retrieval report unchanged, then faithfulness, answer relevancy and context precision (means over scored cases), the counts scored / refused / not scorable per metric, and passes.
- [x] AC2 Answers come from the real chat path with the app's settings (`RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE`, the baseline prompt, the chat model at its default temperature). The contexts handed to Ragas are the texts of the chunks the model was given.
- [x] AC3 An answerable case the chat refuses ("not found in the docs") is not given to the judge, is left out of the three means, and is counted and listed (id and question).
- [x] AC4 A metric Ragas cannot score for a case (NaN or an unparsable judge reply) is left out of that metric's mean and counted per metric, never turned into 0 (D5). A connection or other error from the judge fails the run naming the host (met for the shared `OLLAMA_LLM` host by the preflight; a dead judge host on its own fails with a bare `ConnectError`, see verification.md). When no case gets any score, the run raises, as `NothingToScoreError` does.
- [x] AC5 Local only (P1): no call to a host other than Ollama, `RAGAS_DO_NOT_TRACK=true` is in force during the run, the LLM and embeddings are always passed explicitly (Ragas' default is OpenAI), and the cloud-tracing guard still refuses to start.
- [x] AC6 The report header adds the chat model, judge model and temperature, embedding model for relevancy, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE` and the Ragas version.
- [x] AC7 No score floor; the scores are recorded as test properties (`faithfulness`, `answer_relevancy`, `context_precision`, `answers_refused`).
- [x] AC8 A plain `pytest`, `-m db`, `-m "not e2e"` and the unit command do not collect it (5.3 AC6 still holds), and the unit tests of the scorer run without Ollama, Docker or network (the judge adapter tests need `--group eval`, ADR-130).
- [x] AC9 The 5.3 numbers (recall, MRR, precision, misses) are the same as run 4 in `EVALUATION.md`.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The chat refuses an answerable question | not judged, excluded from the means, listed | ADR (this ticket); P3 |
| Judge returns NaN or an unparsable reply for one metric of one case | excluded from that metric only, counted | AC4 |
| Ollama (chat or judge host) down or the model missing | the test fails with the host named, never skips, never prints n/a | 5.3 AC5, AC4 |
| The chat model returns an empty stream | `stream_answer` yields the "not found" text, so it is a refusal | `chat.py` |
| Two runs on the same settings | numbers may differ (sampled answers, an 8B judge); both runs are reported | limit, `EVALUATION.md` |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Ragas is a new dependency (C2) and drags in pandas, scipy, openai, langchain-community; where does it live? | first dev group; the `development` image build then failed (scikit-network has no Python 3.14 Linux wheel, no g++), so the maintainer chose a separate `eval` group that `uv sync`, CI and the images skip. Eval command: `uv --directory api run --group eval pytest tests/eval` | **yes: explicit approval** |
| 2 | Which model judges? | `qwen3:8b`, the only chat model on the 16 GB machine (P4). It judges its own answers (self-preference bias), stated as a limit | yes, at approval |
| 3 | Context precision with or without a reference? | with `expected_answer` (the dataset has one per case) | no |
| 4 | Ragas API: legacy `single_turn_ascore` (deprecated in 0.4, removed in 1.0) or the collections API with `llm_factory`? | decided by the R1 spike; legacy wrappers fit `ChatOllama` already in the repo, pin `ragas>=0.4.4,<0.5` | no |
| 5 | What if the answer scoring takes over 45 minutes? | stop after the spike and ask: no case-limit switch is added silently, it would break comparability (P2) | yes, if the spike says so |
