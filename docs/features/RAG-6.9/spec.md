# RAG-6.9 — Contextual retrieval

Task 6.9 of the scope breakdown ("Contextual retrieval", needs a full re-ingestion). Measuring it is 6.9.a, a separate ticket.

## Problem
A chunk is embedded and keyword-indexed on its own text. A chunk that says "set this option to false" does not say which module or page it
belongs to, so a question naming them can miss it. Contextual retrieval has a model write a short context for each chunk from its whole file and
indexes the context together with the chunk.

## Decided with the maintainer (2026-12-20)
- The context is written by the local `qwen3:8b` (not a title-and-headings prefix).
- The contextual text and its embeddings live in their own table, switched on by a setting; `chunks` is not re-ingested. The "full re-ingestion"
  of the scope row is met by re-indexing every chunk of the corpus.
- Both rankings of hybrid search read the contextual text: vector and keyword.

## Scope
In: the table, the command that builds it, a local cache of the written contexts, the search over it, the setting, eval recording, docs.
Out: measuring the technique (6.9.a); putting the context into the prompt, the sources or the API responses; contexts written during ingestion;
reranking or MMR reading the context; another context model; changing chunking, `top_k` or `RETRIEVAL_MAX_DISTANCE`; making it a default.

## Acceptance criteria
- [ ] AC1 With `RETRIEVAL_CONTEXTUAL=false` (the default) every search returns the same chunk ids in the same order as before the change, and run 0's frozen settings are unchanged.
- [ ] AC2 `python -m app.cli --build-contextual-chunks` gives every live chunk of a live document one row: the context, the context plus the chunk text, and its embedding. A second run builds nothing.
- [ ] AC3 A stopped or failed build leaves only whole rows, and the next run continues; no context already written is generated again.
- [ ] AC4 Written contexts are cached on disk; building into an empty database with a full cache calls the chat model zero times.
- [ ] AC5 A file too long for the model's context is shown to it as the fixed window that holds the chunk; no prompt is silently cut by Ollama.
- [ ] AC6 With the setting on, the vector ranking reads the contextual embeddings and, in `hybrid` mode, the keyword ranking reads the contextual text. The section filter of self-query still applies.
- [ ] AC7 A returned chunk carries its original text and its original distance to the question.
- [ ] AC8 With the setting on, a live chunk without a contextual row is a 503, and the log names the command.
- [ ] AC9 The setting together with `RETRIEVAL_SMALL_TO_BIG` is refused at boot.
- [ ] AC10 An eval run records the technique in its settings; with it off `scores.json` and `baseline.json` keep their bytes.

## Edge cases
- A chunk soft-deleted by a changed file: its row stays and is filtered by the join; the new chunks need the command again (AC8).
- A corpus file whose hash differs from `documents.content_hash`: the build stops and names the file.
- An empty or refused reply of the model: retried once, then the build stops with the file path; no row with an empty context is stored.

## Open questions, with the assumed answer
- Should the contexts cache be committed? Assumed no: `api/assets/` is git-ignored. Cost: another machine rebuilds it, with slightly other wording.
- Which previous best does 6.9.a compare with? Left to 6.9.a.
