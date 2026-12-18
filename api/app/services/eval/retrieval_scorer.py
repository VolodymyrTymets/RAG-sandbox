"""Scores the search against the golden dataset (`RetrievalScorer`) and writes the report (`RetrievalReporter`): recall@k and MRR@k. Task: RAG-5.3 (ADR-128).

It scores raw retrieval, the chunks `RetrievalService.search` returns, without the chat's `RETRIEVAL_MAX_DISTANCE` (ADR-123). A retrieved
chunk is right when it has the case's `source_path` and its text contains the excerpt (the matching rule of ADR-127). It holds no
database or model: the search is handed in, so the same code scores a fake in a unit test and the real index in an eval test.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset, GoldenSource
from app.services.chat.retrieval.chunks import RetrievedChunk

# The depth of recall@5 and MRR@5; the chat's `RETRIEVAL_TOP_K` has the same default, but a chat setting must not move the metric (P2).
DEFAULT_K = 5


class Searcher(Protocol):
    async def search(self, question: str, k: int) -> list[RetrievedChunk]: ...


class NothingToScoreError(RuntimeError):
    """The dataset has no answerable case, so recall, MRR and precision are undefined (a mean of nothing is not 0)."""


@dataclass(frozen=True)
class CaseScore:
    case: GoldenCase
    # The 1-based position of the first right chunk among the `k` retrieved, or None.
    rank: int | None
    # How many of the `k` retrieved chunks are right: 0 or 1 in practice, 2 when an excerpt sits in two neighbours (ADR-127).
    right: int

    @property
    def reciprocal_rank(self) -> float:
        return 0.0 if self.rank is None else 1 / self.rank


@dataclass(frozen=True)
class RetrievalReport:
    k: int
    scores: tuple[CaseScore, ...]
    # Cases the docs cannot answer: not searched and in neither score.
    left_out: int

    @property
    def hits(self) -> int:
        return sum(1 for score in self.scores if score.rank is not None)

    @property
    def recall(self) -> float:
        return self.hits / len(self.scores)

    @property
    def mrr(self) -> float:
        return sum(score.reciprocal_rank for score in self.scores) / len(self.scores)

    @property
    def precision(self) -> float:
        """The mean over cases of (right chunks / k). A list shorter than k counts its missing places as not right (ADR-128)."""
        return sum(score.right for score in self.scores) / (self.k * len(self.scores))

    @property
    def misses(self) -> tuple[CaseScore, ...]:
        return tuple(score for score in self.scores if score.rank is None)


class RetrievalScorer:
    def __init__(self, searcher: Searcher, k: int = DEFAULT_K) -> None:
        if k < 1:
            raise ValueError(f"k must be at least 1, not {k}")
        self._searcher = searcher
        self._k = k

    @staticmethod
    def contains_excerpt(content: str, excerpt: str) -> bool:
        """The chunker ends the lines it joins with two spaces and the excerpt has none (ADR-127), so they are trimmed first."""
        return excerpt in "\n".join(line.rstrip() for line in content.splitlines())

    @staticmethod
    def _is_right(chunk: RetrievedChunk, source: GoldenSource) -> bool:
        return chunk.source_path == source.source_path and (
            RetrievalScorer.contains_excerpt(chunk.content, source.excerpt)
        )

    @staticmethod
    def rank_of(
        source: GoldenSource, chunks: Sequence[RetrievedChunk]
    ) -> tuple[int | None, int]:
        """The rank (position, from 1, of the first right chunk: the first counts when an excerpt sits in two neighbours, ADR-128) and the count of right chunks.

        Public because the multi-turn scorer (RAG-6.4.a, ADR-140) matches by the same rule: one rule, not two.
        """
        right = [
            position
            for position, chunk in enumerate(chunks, start=1)
            if RetrievalScorer._is_right(chunk, source)
        ]
        return (right[0] if right else None), len(right)

    @staticmethod
    def _score_case(case: GoldenCase, chunks: Sequence[RetrievedChunk]) -> CaseScore:
        rank, right = RetrievalScorer.rank_of(case.sources[0], chunks)
        return CaseScore(case, rank, right)

    async def score(self, dataset: GoldenDataset) -> RetrievalReport:
        """Searches once per answerable case, one after the other, so the order and the load are the same every run."""
        answerable = [case for case in dataset.cases if case.answerable]
        if not answerable:
            raise NothingToScoreError("the dataset has no answerable case")
        scores = []
        for case in answerable:
            chunks = await self._searcher.search(case.question, self._k)
            scores.append(self._score_case(case, chunks[: self._k]))
        return RetrievalReport(
            self._k, tuple(scores), len(dataset.cases) - len(answerable)
        )


class RetrievalReporter:
    @staticmethod
    def render(report: RetrievalReport, header: Sequence[str] = ()) -> str:
        """The report as text: the settings it was measured under, the three scores, and every miss with its question."""
        k = report.k
        out = [*header]
        out.append(
            f"scored {len(report.scores)} answerable cases ({report.left_out} not answerable left out)"
        )
        out.append(
            f"recall@{k} = {report.recall:.4f} ({report.hits}/{len(report.scores)})"
        )
        out.append(f"MRR@{k}    = {report.mrr:.4f}")
        out.append(f"precision@{k} = {report.precision:.4f}")
        if report.misses:
            out.append(f"not found in the top {k}:")
            out += [
                f"  {score.case.id} ({score.case.kind}): {score.case.question}"
                for score in report.misses
            ]
        return "\n".join(out) + "\n"
