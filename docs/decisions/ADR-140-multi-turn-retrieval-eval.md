# ADR-140 — Evaluating query rewriting: two arms on a separate multi-turn set, run by file, nothing in `scores.json`

- **Date:** 2026-12-18
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.4.a)
- **Ticket:** RAG-6.4.a
- **Amends:** ADR-139 (two lines, below)

## Context
Query rewriting (ADR-139) only has an effect on a follow-up that depends on earlier turns. The golden dataset is frozen (P2) and all its questions stand alone, so it cannot measure the technique. The scope doc asks for a retrieval-only run of 6.4.a on the multi-turn questions, one run, and a technique stays only if it beats the previous best. No technique had ever been run on the multi-turn set, so there is no earlier score for it.

## Decision
- **Two arms in one run, on one database.** `MultiTurnScorer` searches each follow-up as the user wrote it (the control) and as `QueryRewriter.rewrite` makes it from the case's history (the technique), with the same `RetrievalService`, the same k (5) and the matching rule of ADR-128 (`RetrievalScorer.rank_of`, one rule for both scorers). The two differ by the rewrite only (P2). For this set, the control is the previous best.
- **The rewriter is the app's own** (`QueryRewriter.from_settings` with the technique on): its model, temperature, prompt and history length are what the chat uses. A rewriter that reads no history is refused (the arm would equal the control), and one that cannot answer fails the run, with no fallback (ADR-139).
- **The verdict rule is fixed before the run:** kept when recall@5 and MRR@5 are both above the control's and precision@5 is not below it; otherwise dropped. Kept means the setting stays, and stays off; making it the default is a new baseline (own PR, ADR, answer scores). With 12 cases, one case is 0.0833 of recall and the record says so.
- **Nothing is written to `scores.json` or `baseline.json`**, and no `RunSettings` field is added: the run is not on the golden dataset and is not a series of run 0 (ADR-131, ADR-133). The record is `docs/features/RAG-6.4.a/verification.md` and a row of `docs/EVALUATION.md`.
- **The module is run by naming its file,** with the retrieval settings given on the command line so `api/.env` cannot change the control (`RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py`). `tests/eval/test_eval_multi_turn.py` is collected only when a command-line argument names it (`BY_FILE_ONLY` in `tests/conftest.py`, `file_requested` in `tests/utils/markers.py`); a plain `pytest tests/eval` stays the two modules of ADR-131. Otherwise one failure of it (an unread set, or one `QueryRewriteUnavailable`) would cost a full run, an hour long, its score entry (`ScoreSheet.missing`).
- **The set must have been read by a person:** the `multi_turn_dataset` fixture fails on `reviewed: false` or a corpus digest that differs from the folder's, before the ingestion, as the golden dataset does.
- **Amends ADR-139:** its lines "Not in `RunSettings` (6.4.a adds it when it measures)" and "6.4.a gives the eval a history-aware path" are not built: the run needs neither (the eval calls the rewriter itself, and no answer is generated).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Compare with the golden-set scores of hybrid | another dataset: its questions stand alone, so the numbers say nothing about follow-ups |
| Rewrite the golden questions with a made-up history | changes the frozen dataset's meaning (P2) and measures a different thing |
| A `RunSettings` field and a `scores.json` entry | the entry would sit beside runs on the golden set, and run 0's floor and series would have to learn a second dataset |
| Keep the module in the full `pytest tests/eval` | an hour-long run would lose its entry to a failure of an unrelated module |

## Consequences
- Each later technique that needs history (none planned) can reuse the scorer and the set.
- The first result (RAG-6.4.a): recall@5 0.4167 to 0.6667, MRR@5 0.2319 to 0.5417, precision@5 0.0833 to 0.1333, 7 cases better, 2 worse, 3 the same: kept, off by default (`docs/features/RAG-6.4.a/verification.md`).
- The set was written by the agent and read by the maintainer; a real chat mixes follow-ups with questions that stand alone, which this set does not.

**Later:** RAG-6.10.a added a second module collected only when its own file is named, `test_eval_graph_search.py`, through the same `BY_FILE_ONLY` list.
