# Domain glossary

> One meaning per term. A new user-facing noun means a line here, in the same PR (rule E1).
> Drafted from the code and the scope breakdown; not yet confirmed term by term.

| Term | Code identifier | Means exactly | Not to be confused with |
|------|-----------------|---------------|-------------------------|
| Account | `Account` | a person who can sign in | the profile |
| Profile | `AccountProfile` | name, email and phone of an account | the account |
| Identity | `AccountIdentity` | password and refresh token hashes of an account | the profile |
| Admin | `AccountRoleType.ADMIN` | may (later) upload documents | |
| Client (user) | `AccountRoleType.CLIENT` | a user who asks questions | `client/`, the Next.js app |
| File | `File` | an uploaded image stored in Postgres | a corpus document |
| Corpus | folder `api/assets/corpus/` | the pinned NestJS docs Markdown that gets ingested: 193 `.md` files fetched by `fetch-corpus.sh` | the `documents` and `chunks` tables, which hold what was ingested from it |
| Document-added event | `DocumentAdded`, topic `document.added` | the Kafka message that says one corpus file is ready to ingest: its `source_path` and the sha256 `content_hash` of its bytes | a `Document` row, which the consumer writes |
| Document | `Document` (table `documents`) | one Markdown file of the corpus, identified by its path in the corpus folder and a content hash | `File` |
| Chunk | `Chunk` (table `chunks`); before it is stored, `ChunkDraft` | a piece of a document with its embedding; the heading path is in its `metadata` as `{"headings": [...]}` (outermost first), `chunk_index` counts from 0 in reading order, an optional `parent_id` points at the bigger chunk it was cut from. Cut at headings first, then by `CHUNK_SIZE` characters with `CHUNK_OVERLAP` of overlap (ADR-118). When its file changes it is soft-deleted and new chunks take its place (ADR-121) | the database chunk of a file upload |
| Ingestion consumer | `DocumentConsumerService`, `python -m app.cli --consume-documents`, compose service `ingest` | the process that reads `document.added` events, chunks each file, embeds the chunks and stores them (`DocumentStore`) | the arq `worker`, which runs Redis jobs |
| Chat session | `ChatSession` (table `chat_sessions`) | one conversation of an account, read and added to only by that account (ADR-124); its title is the start of its first question | the database session |
| Message | `ChatMessage` (table `chat_messages`) | one turn of a chat session: a question or its answer, ordered by `seq` | a Kafka message |
| Source | `ChatMessageSource` (table `chat_message_sources`) | one chunk an answer was built from, with its rank; an answer with none is a "not found in the docs" answer | the file of a document |
| Source entry | `SourceEntry`, `SourceItem`; the `sources` event | one file and heading path of the chunks given to the model for an answer, listed once however many chunks share it (ADR-122); none for a "not found in the docs" answer | a Source, which is one chunk |
| Chat stream | `POST /api/v1/chat/stream`, events `token`, `sources`, `done`, `error` | the answer to one question, sent as server-sent events while the model generates it; `token` carries a piece of text, `sources` lists the source entries of a complete answer, `done` ends a complete answer and carries the `session_id` it was stored in, `error` ends a failed one, which is not stored | a stored `ChatMessage`: one turn of it, written when the answer is complete |
| Search | `POST /api/v1/search`, `routers/search.py` | the chunks that best answer one question (the nearest, or in `hybrid` mode the best by fusion), returned as they are, with their distance; the chat model is not asked | the answer of the chat stream |
| Distance | `RetrievedChunk.distance` | cosine distance between the question's and a chunk's embedding: 0 is the same direction, larger is a weaker match. The chat answers "not found in the docs" when even the nearest of the returned chunks (the smallest distance of the list, ADR-134) is beyond `RETRIEVAL_MAX_DISTANCE` (ADR-123); search shows every chunk | a relevance score |
| Retrieval mode | `RETRIEVAL_MODE`, `RetrievalMode` | `vector` (the default, the baseline of run 0) or `hybrid`: how `RetrievalService.search` ranks the chunks of a question; `/search` and the chat both follow it (ADR-134) | the chat model or the embedding model |
| Keyword search | `chunks.content_tsv` | Postgres full-text search: the chunks that hold any word of the question, ranked by `ts_rank_cd` over a stored `english` `tsvector` with a GIN index; not BM25, which has an inverse document frequency and a length normalisation this ranking lacks (ADR-134) | vector search, which compares meaning, not words |
| Hybrid search | `RETRIEVAL_MODE=hybrid`, `RetrievalService.fuse` | the vector ranking and the keyword ranking merged by reciprocal rank fusion; each chunk keeps its cosine distance, and the list is in fused order, so its first chunk is not always its nearest (ADR-134) | the baseline search of run 0 |
| Reciprocal rank fusion (RRF) | `RetrievalService.fuse`, `RETRIEVAL_RRF_K` | a chunk gets `1 / (RETRIEVAL_RRF_K + rank)` from each ranking that holds it, the scores add up, the chunk id breaks a tie; `RETRIEVAL_CANDIDATES` chunks of each ranking take part (ADR-134) | the cosine distance, which is a property of one chunk and one question |
| Chat page | `/` in `client/`, `ChatView` | the signed-in page: the list of chat sessions, the open one and the box for a question | the chat stream, which is the API route |
| Session cookies | `rag_access`, `rag_refresh` | the two httpOnly cookies the web client sets after sign-in, holding the access and the refresh token; both are replaced when the session is renewed (ADR-126) | the database session, or `ChatSession` |
| Golden dataset | `api/eval/golden_dataset.json`, `GoldenDataset` | the fixed list of questions with expected answers that every evaluation run reads: 40 answerable and 6 not-answerable cases, drafted by the local model (RAG-5.1) and `reviewed: true` since the hand review of 5.2; one JSON file, never changed silently (P2, ADR-127) | the corpus, which is the docs text |
| Case | `GoldenCase` | one question of the golden dataset: its expected answer and, when the docs answer it, one source; a not-answerable case has none and expects "not found in the docs" | a Chunk |
| Excerpt | `GoldenSource.excerpt` | one line of 80 to 300 characters of the source passage; a retrieved chunk is right when it contains it (ADR-127) | a chunk, or a Source of a chat answer |
| Review sheet | `python -m app.cli --review-golden-dataset`, `DatasetReviewer` | the Markdown the command prints for the hand review: each case with its source passage and a `PROBLEM` line when its excerpt cannot be found the way 5.3 will look for it; printed, never stored | the golden dataset file, which is the stored input of the runs |
| Rank (of a case) | `CaseScore.rank` | the 1-based position of the first right chunk among the top 5 the search returned for the case's question, or none; a chunk is right when it has the case's `source_path` and contains the excerpt (ADR-127, ADR-128) | `ChatMessageSource` rank, the order of the sources of an answer |
| Recall@5 | `RetrievalReport.recall` | the share of answerable cases that have a rank (ADR-128) | recall of the answer text |
| MRR@5 | `RetrievalReport.mrr` | the mean over answerable cases of 1 / rank, 0 for a case with no rank (ADR-128) | a score of the chat's answers (5.4) |
| Precision@5 | `RetrievalReport.precision` | the mean over answerable cases of (right chunks among the 5 retrieved / 5); capped near 0.2 because a case has one source (ADR-128) | recall@5, which asks only whether one right chunk is there |
| Eval test | `api/tests/eval/`, `pytest tests/eval` | a test of the `eval` level that ingests the corpus into its own database with the real embedding model and prints the retrieval scores (recall@5, MRR@5, precision@5) and, since RAG-5.4, the answer scores (faithfulness, answer relevancy, context precision); collected only on its path, sets no floor (ADR-129) | a unit or integration test |
| Faithfulness | `AnswerMarks.faithfulness` | Ragas: the share of the claims in an answer that the retrieved chunks support, 0 to 1 (ADR-130) | recall@5, which is about the search, not the answer |
| Answer relevancy | `AnswerMarks.answer_relevancy` | Ragas: how well the answer fits the question, measured by the cosine similarity of the question to questions the judge writes from the answer, 0 to 1 (ADR-130) | a correct answer: a true answer to another question scores low |
| Context precision | `AnswerMarks.context_precision` | Ragas, with the expected answer as reference: whether the chunks given to the model are useful for it, weighted so that useful ones ranked first score higher, 0 to 1 (ADR-130) | precision@5, which asks whether a chunk holds the labelled excerpt |
| Judge | `AnswerJudge`, `RagasJudge` | the local model (`qwen3:8b`, temperature 0) that gives an answer its three marks; the same model that wrote the answer | the chat model answering a user |
| Refused case | `Answer.refused`, `AnswerReport.refused` | an answerable question the chat answers with "not found in the docs"; it is not judged, is left out of the three means, and is counted and listed (ADR-130) | a not-answerable case, which is never asked |
| Eval group | dependency group `eval` in `api/pyproject.toml` | the uv group that holds Ragas; not in `default-groups`, so `uv sync`, CI and the images skip it; `uv run --group eval` adds it | the `dev` group |
| Score history | `api/eval/scores.json`, `ScoreHistory` | the committed list of full eval runs, oldest first, with their settings and six scores (ADR-131) | the log tables of `EVALUATION.md`, typed for reading |
| Mean score | `ScoreEntry.mean_score` | the plain average of the six scores of one run | the mean of one metric over the cases |
| New baseline entry | `ScoreEntry.new_baseline_reason` | an entry that is not compared with the one before because settings or dataset were changed on purpose; it starts a new series | run 0, the frozen baseline |
| Trace | `ChatTrace`, a Langfuse trace named `chat` | the record of one chat request that reached retrieval: its steps, their text and durations (ADR-132) | a stored `ChatMessage`, which the app keeps and shows to the user |
| Observation | `retrieval`, `generation` | one timed step inside a trace | a Kafka event |
| Run 0 (baseline) | `Baseline`, `api/eval/baseline.json`, `python -m app.cli --freeze-baseline` | the mean of each of the six scores over three full runs on one clean commit, with the settings and dataset they shared, their spread and the source runs; the fixed point every technique is compared with (ADR-133) | an entry of the score history, which is one run |
| Spread | `Baseline.low`, `Baseline.high` | the lowest and the highest each score took in the three runs of run 0: how far a run of the same code can differ | a score floor |
| Floor | `ScoreRegression.below_baseline` | run 0 minus the allowed drop (0 for the search scores, 0.05 for the answer scores, 0.025 for the mean; no more refused answers than the most any source run had); a committed run of run 0's series below it fails a unit test; a series starts at an entry with a new-baseline reason | the retrieval cutoff `RETRIEVAL_MAX_DISTANCE` |

## Status/enum vocabularies
| Enum | Values | Meaning of each |
|------|--------|-----------------|
| `AccountRoleType` | `ADMIN`, `CLIENT` | administrator; ordinary user |
| `ChatMessageRole` | `user`, `assistant` | a question; an answer. `system` is never stored |
