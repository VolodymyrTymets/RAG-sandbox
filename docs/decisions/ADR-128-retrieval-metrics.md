# ADR-128 — Retrieval is scored by recall@5, MRR@5 and precision@5 on raw search results

- **Date:** 2026-12-15
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-5.3

## Context
Run 0 (5.6) and every technique of Phase 6 are compared by the same numbers, so their definitions are frozen with the baseline (P2). ADR-127 fixed what "a retrieved chunk is right" means and left open how the 3 excerpts that sit in two neighbouring chunks are counted.

## Decision
- **Right chunk:** the rule of ADR-127: same `source_path`, and the chunk text contains the excerpt, after the trailing spaces of each line are trimmed. It lives in `RetrievalScorer.contains_excerpt`, used by the scores and by the review command (5.2).
- **Rank:** the 1-based position of the first right chunk among the top 5 chunks `RetrievalService.search` returns. When the excerpt is in two chunks of the top 5, the first one counts.
- **recall@5:** answerable cases with a rank / answerable cases. **MRR@5:** the mean of 1/rank over the answerable cases, 0 for a case with no rank. A list shorter than 5 is ranked over what came back.
- **precision@5:** for each answerable case, the number of right chunks among the 5 retrieved / 5; the mean over cases. A list shorter than 5 counts its missing places as not right. Every right chunk counts here (a neighbour holding the same excerpt too), unlike rank. With one source per case it is at most 0.2 for nearly every case, so read it as "how much of the top 5 is the source", not as a share that can reach 1; it is added at the maintainer's request and does not replace recall@5 and MRR@5.
- **Raw retrieval:** the scores read `RetrievalService.search` as `POST /search` does. `RETRIEVAL_MAX_DISTANCE` (ADR-123) is not applied, so a hit can be a question the chat still answers "not found in the docs".
- **Not answerable cases** (6 of 46) are not searched and are in neither score; the report says how many were left out.
- **k is the constant 5**, not `RETRIEVAL_TOP_K`: a chat setting must not move the metric.
- **No floor:** nothing fails because a score is low. The floor from run 0 is in the unit tests, not in the eval (ADR-133).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Apply `RETRIEVAL_MAX_DISTANCE`, so a refused case is a miss | mixes the chat's threshold into the retrieval score; "does the chat refuse the right questions" is its own measure (P3) |
| Make precision the headline score | with one source per case it is capped near 0.2 and mostly repeats recall@5 divided by 5; it is reported beside the other two, not instead of them |
| MRR over a longer list | a different list than recall@5 reads; a longer list is a different run (P2) |
| A score floor now | no baseline exists, so any number would be arbitrary |
| An evaluation library | goal 1: two short formulas are the point of the exercise |

## Consequences
- Positive: three numbers anyone can recompute by hand from the report; one matching rule for the review and the scores.
- Accepted cost: raw retrieval can overstate what the chat answers; a regression of search quality passes the eval test; the floor of ADR-133 catches it in the committed history.
- Memory (P4): no new service or model.

## Revisit when
Phase 6 needs questions with several sources, or the baseline (5.6) shows `k=5` hides differences.
