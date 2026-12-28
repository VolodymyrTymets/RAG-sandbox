"""Scores query rewriting on the multi-turn set: each follow-up searched as asked and as rewritten. Task: RAG-6.4.a (ADR-140).

The control arm searches `case.question` as the user wrote it, the technique arm searches what `QueryRewriter.rewrite` makes of it from the case's history;
both go through the same searcher with the same k, and a chunk is right by `RetrievalScorer.rank_of` (ADR-128), so the two arms differ by the rewrite only (P2).
It holds no database or model: the searcher and the rewriter are handed in, so fakes score in a unit test and the real ones in the eval test.
A rewriter that cannot answer is not caught: no fallback to the raw question, so a score never mixes the arms (ADR-139).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.schemas.eval.multi_turn_dataset import MultiTurnCase, MultiTurnDataset
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.eval.retrieval_scorer import (
    DEFAULT_K,
    NothingToScoreError,
    RetrievalScorer,
    Searcher,
)
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriting


class RewriterDoesNothingError(ValueError):
    """The rewriter reads no history (rewriting off, no model), so its arm would silently equal the control."""


@dataclass(frozen=True)
class ArmScores:
    """One arm over all cases: the ranks and right counts of `RetrievalScorer.rank_of`, one pair per case."""

    k: int
    ranks: tuple[int | None, ...]
    right: tuple[int, ...]

    @property
    def hits(self) -> int:
        return sum(1 for rank in self.ranks if rank is not None)

    @property
    def recall(self) -> float:
        return self.hits / len(self.ranks)

    @property
    def mrr(self) -> float:
        return sum(0.0 if rank is None else 1 / rank for rank in self.ranks) / len(
            self.ranks
        )

    @property
    def precision(self) -> float:
        return sum(self.right) / (self.k * len(self.ranks))


@dataclass(frozen=True)
class CaseComparison:
    case: MultiTurnCase
    rewrite: str
    control_rank: int | None
    technique_rank: int | None

    @property
    def unchanged(self) -> bool:
        return " ".join(self.rewrite.split()) == " ".join(self.case.question.split())

    @property
    def outcome(self) -> str:
        """`better`, `worse` or `same` for the technique against the control; a miss ranks below every hit."""
        control = self.control_rank or float("inf")
        technique = self.technique_rank or float("inf")
        if technique < control:
            return "better"
        return "worse" if technique > control else "same"


@dataclass(frozen=True)
class MultiTurnReport:
    k: int
    comparisons: tuple[CaseComparison, ...]
    control: ArmScores
    technique: ArmScores

    def count(self, outcome: str) -> int:
        return sum(1 for item in self.comparisons if item.outcome == outcome)


class MultiTurnScorer:
    def __init__(
        self, searcher: Searcher, rewriter: QueryRewriting, k: int = DEFAULT_K
    ) -> None:
        if k < 1:
            raise ValueError(f"k must be at least 1, not {k}")
        if rewriter.history_turns < 1:
            raise RewriterDoesNothingError(
                "the rewriter reads no history, so the technique arm would equal the control"
            )
        self._searcher = searcher
        self._rewriter = rewriter
        self._k = k

    @staticmethod
    def turns_of(case: MultiTurnCase) -> list[StoredTurn]:
        return [StoredTurn(turn.question, turn.answer) for turn in case.history]

    async def score(self, dataset: MultiTurnDataset) -> MultiTurnReport:
        """Two searches per case, one after the other, so the order and the load are the same every run."""
        if not dataset.cases:
            raise NothingToScoreError("the dataset has no case")
        comparisons: list[CaseComparison] = []
        control: list[tuple[int | None, int]] = []
        technique: list[tuple[int | None, int]] = []
        for case in dataset.cases:
            source = case.sources[0]
            as_asked = await self._searcher.search(case.question, self._k)
            rewrite = await self._rewriter.rewrite(case.question, self.turns_of(case))
            rewritten = await self._searcher.search(rewrite, self._k)
            control.append(RetrievalScorer.rank_of(source, as_asked[: self._k]))
            technique.append(RetrievalScorer.rank_of(source, rewritten[: self._k]))
            comparisons.append(
                CaseComparison(case, rewrite, control[-1][0], technique[-1][0])
            )
        return MultiTurnReport(
            self._k,
            tuple(comparisons),
            self._arm(control),
            self._arm(technique),
        )

    def _arm(self, pairs: Sequence[tuple[int | None, int]]) -> ArmScores:
        return ArmScores(
            self._k,
            tuple(rank for rank, _ in pairs),
            tuple(right for _, right in pairs),
        )


class MultiTurnReporter:
    @staticmethod
    def _rank(rank: int | None) -> str:
        return "miss" if rank is None else str(rank)

    @staticmethod
    def render(report: MultiTurnReport, header: Sequence[str] = ()) -> str:
        """The report as text: the settings, both arms' scores, and for each case the two ranks and the rewrite (public-docs questions written by hand)."""
        k = report.k
        out = [*header]
        out.append(f"scored {len(report.comparisons)} follow-up cases")
        out.append("                 control (as asked)   technique (rewritten)")
        out.append(
            f"recall@{k}        {report.control.recall:.4f} ({report.control.hits}/{len(report.comparisons)})"
            f"      {report.technique.recall:.4f} ({report.technique.hits}/{len(report.comparisons)})"
        )
        out.append(
            f"MRR@{k}           {report.control.mrr:.4f}               {report.technique.mrr:.4f}"
        )
        out.append(
            f"precision@{k}     {report.control.precision:.4f}               {report.technique.precision:.4f}"
        )
        out.append(
            f"cases: {report.count('better')} better, {report.count('worse')} worse, {report.count('same')} same with the rewrite"
        )
        for item in report.comparisons:
            note = " (rewrite equals the question)" if item.unchanged else ""
            out.append(
                f"{item.case.id}: control {MultiTurnReporter._rank(item.control_rank)}, "
                f"rewritten {MultiTurnReporter._rank(item.technique_rank)} ({item.outcome}){note}"
            )
            out.append(f"  follow-up: {item.case.question}")
            out.append(f"  rewrite:   {item.rewrite}")
        return "\n".join(out) + "\n"
