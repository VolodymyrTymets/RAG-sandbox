# RAG-6.3 — verification

## R0 — experiment before code (2026-12-18)
Host: Ollama with `qwen3:8b`, `ChatOllama(temperature=0, reasoning=False).with_structured_output(<pydantic: queries: list[str]>)`, the 5 RAG-3.6 sample
questions (not the golden dataset), run from `api/` with a scratch script outside the repo.

| Check | Result |
|-------|--------|
| unusable replies (not parsed, or no non-blank query) in 10 calls | 0 of 10 |
| time of one call | 2.4 to 7.3 s (the first call includes loading the model), mostly about 3 s |
| copies of the model in memory after a temperature-0 client and a default-temperature client | one: `ollama ps` shows a single `qwen3:8b`, 5.6 GB, 100% GPU (P4: no added memory) |
| variants with a neutral prompt | drift off the corpus: "exception filter ... in C#", "injection scopes ... a healthcare provider", "medical provider" |
| variants with a prompt that says the question is about the NestJS docs | all 15 stay on topic, each worded differently from the question |

Finding for R2: the prompt names the NestJS documentation (a class constant of `QueryExpander`); the neutral prompt would add off-corpus queries.
The gate (more than 2 unusable in 10, or a second model copy) did not trip.
