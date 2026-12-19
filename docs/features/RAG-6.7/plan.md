# RAG-6.7 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Pattern followed: `docs/features/RAG-6.6/plan.md` (self-query): one technique in its own folder under `api/app/services/retrievals/`, chosen by a
factory, off by default, recorded in `RunSettings`, measured by a separate ticket. The stage is `Reranking` (`strategies.py`), as
`reranking/cross_encoder.py`: it reorders a finished pool and keeps the best `k`. Database reads follow `self_query/sections_extractor.py`.
Branch: `feat/RAG-6.7-mmr`, from `main`.

## Contract changes
- boundary: none for clients; `api/openapi.json` unchanged.
- data: none. No migration, no re-ingestion. No new dependency; the similarity is plain Python.
- config: `RETRIEVAL_MMR` (bool, false), `RETRIEVAL_MMR_LAMBDA` (0 to 1, 0.5; 0.7 until R0), `RETRIEVAL_MMR_CANDIDATES` (1 to 100, 20); refused with
  `RETRIEVAL_RERANK`; none in run 0's frozen list.
- signatures (internal): `RetrievalService.__init__` gains `mmr_lambda: float | None = None` (None is off) and `mmr_candidates: int = 20`;
  `from_settings` passes them, so `main.py`, `dependencies.py` and the eval fixtures do not change (no external client to own). The `Reranking`
  protocol is unchanged. `RunSettings` gains `mmr`, `mmr_lambda`, `mmr_candidates`, left out of the JSON while off.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before code (S)
- files: `docs/features/RAG-6.7/verification.md`; a throwaway script in the scratchpad.
- executed how: in the `api` container, `main` code, on the 5 RAG-3.6 sample questions (not the golden dataset): pool of 20 in `vector` and `hybrid`;
  pairwise cosine similarities (spread); the top 5 under the formula at λ 0.5, 0.7, 0.9; time of the embedding read and the selection. Capture on
  `main` the `chunk_id` lists in all mode/rerank/multi-query/HyDE/self-query combinations (AC1, the script of RAG-6.6 extended).
- gate: at 0.7 no top 5 changes, or the step takes over 0.5 s: stop and report. λ is not otherwise chosen from these results.

### R1 — Selection and embedding read (M)
- files: new `api/app/services/retrievals/mmr/__init__.py`, `selection.py` (`MmrSelection.order(similarity, lam, k) -> list[int]`, pure),
  `embeddings_reader.py` (`ChunkEmbeddingsReader(session_factory).read(ids) -> dict[str, list[float]]`, own short session, database down is 503),
  `reranking.py` (`MmrReranking`: `pool(k)`, `rerank(question, chunks, k)`); a missing embedding raises (D5).
- layer: service.
- test: `api/tests/unit/test_mmr_reranking.py` (AC2, AC3, AC4, AC6, λ 0, pool of 0/1, k above pool, fake reader; no read when not needed);
  `api/tests/integration/db/test_db_chunk_embeddings_reader.py` (Docker: the vectors by id, AC7 database down).
- executed how: unit and db tests; the real reader and reranking on R0's pools, same picks as R0.

### R2 — Settings, factory, service (M)
- files: `api/app/config.py` (three settings; a validator for MMR with rerank), `api/.env.example`, `api/.env.development.example`;
  new `api/app/services/retrievals/reranking_factory.py` (cross-encoder, or MMR with a λ; both given raises), `retrievals/service.py`
  (parameters, properties `mmr_lambda`, `mmr_candidates`, factory call, `from_settings`).
- layer: config, service.
- test: `test_config.py` (defaults, bounds, AC8); `test_retrieval_planning.py` or a new `test_reranking_factory.py` (factory choice);
  `test_db_retrieval_service.py` (AC2, AC3, AC5 end to end); `test_feature_layout.py` stays green.
- executed how: rebuilt `api` image with MMR off: R0's id lists byte-identical (AC1).

### R3 — Recording and live run (M)
- files: `api/app/schemas/eval/score_history.py` (fields, `TECHNIQUE_KEYS`, "only what applies", not with `rerank`),
  `api/tests/utils/eval/run_settings.py` (values and the report line).
- layer: schema, test utils.
- test: `test_eval_run_settings.py`, the `RunSettings` schema tests; `test_committed_scores.py`, `test_baseline_file.py` pass on the real files (AC9).
- executed how: one-off `api` container with `RETRIEVAL_MMR=true`, `RETRIEVAL_RERANK=false`: `POST /api/v1/search` on and off for the samples; one
  covered and one off-topic chat question; boot with rerank also on fails; time per search. Request and response in `verification.md` (B5).

## Docs to update in this PR
- [ ] docs/features/RAG-6.7/spec.md (criteria checked off), verification.md
- [ ] docs/ARCHITECTURE.md (sub-folder list, `reranking_factory.py` in the top-level file list, flow 5 and 6), docs/DOMAIN_GLOSSARY.md (MMR; "Reranking" and "Retrieval strategy" rows)
- [ ] docs/decisions/ADR-144 (rank relevance instead of cosine, the reranking stage, exclusivity, no fallback, λ 0.7)
- [ ] docs/RUNBOOK.md (switching on), docs/EVALUATION.md (built, not measured)
- [ ] `.claude/rules/api-project-structure.md` (`mmr/`, `reranking_factory.py`); an ask-first path, so the human confirms that edit

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| λ on rank relevance is too weak or too strong for bge-m3 similarities | the run measures almost nothing, or breaks the ranking | R0 spread and picks |
| A dropped near copy was the chunk that holds the excerpt | recall@5 or MRR@5 below the previous best | measured in 6.7.a, not here |
| Moving the choice of the last stage into a factory disturbs reranking | P2: reranked results move | R2 id lists (AC1) |
| `hybrid`: the nearest chunk is dropped and the chat refuses | more "not found" answers | R0: how often the nearest is not picked |

## Assumptions
- **After R0 (maintainer, 2026-12-19):** the default `λ` is 0.5, not 0.7: at 0.7 no top 5 of the samples changed its chunks (`verification.md`).
- Relevance is `1 − position / pool size` (maintainer chose first-stage rank; the linear form is mine). Pool size is the number of chunks actually
  returned (`len(chunks)`), not the configured one; a unit test covers a pool shorter than asked for.
- Similarity between chunks is the cosine similarity of their stored bge-m3 embeddings; nothing is embedded again.
- The returned order is the order of picking.
- Which previous best 6.7.a runs on (hybrid, or hybrid with self-query) is decided there, not here.
- Estimate: R0 S, R1 M, R2 M, R3 M, docs S.
