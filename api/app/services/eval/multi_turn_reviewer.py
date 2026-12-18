"""Checks the multi-turn dataset against the corpus and renders the sheet a person reviews it from. Task: RAG-6.4 (ADR-139).

The source check is `DatasetReviewer.locate`, shared with the golden dataset's review, so the two cannot disagree on what a found source is.
Read-only and local (P1). It judges no case: whether a follow-up needs its history is the reader's call.
"""

from dataclasses import dataclass
from pathlib import Path

from app.schemas.eval.multi_turn_dataset import MultiTurnCase, MultiTurnDataset
from app.services.eval.dataset_reviewer import DatasetReviewer
from app.services.eval.passage_picker import PassagePicker


@dataclass(frozen=True)
class MultiTurnCaseReview:
    case: MultiTurnCase
    # Empty when the case is fine. Each entry is one reason, without the text of the docs.
    problems: tuple[str, ...]
    passage: tuple[str, ...]
    # Index into `passage` of the line that holds the excerpt, or -1.
    excerpt_line: int


@dataclass(frozen=True)
class MultiTurnReport:
    meta_digest: str
    corpus_digest: str
    reviewed: bool
    cases: tuple[MultiTurnCaseReview, ...]

    @property
    def digest_matches(self) -> bool:
        return self.meta_digest == self.corpus_digest

    @property
    def problem_count(self) -> int:
        return sum(1 for review in self.cases if review.problems)

    @property
    def ok(self) -> bool:
        return self.digest_matches and self.problem_count == 0


class MultiTurnReviewer:
    def __init__(self, reviewer: DatasetReviewer) -> None:
        self._reviewer = reviewer

    def check(self, dataset: MultiTurnDataset, corpus_dir: Path) -> MultiTurnReport:
        known = self._reviewer.known_files(corpus_dir)
        reviews: list[MultiTurnCaseReview] = []
        for case in dataset.cases:
            problems, passage, position = self._reviewer.locate(case.sources[0], known)
            reviews.append(MultiTurnCaseReview(case, problems, passage, position))
        return MultiTurnReport(
            meta_digest=dataset.meta.corpus_digest,
            corpus_digest=PassagePicker.corpus_digest(corpus_dir),
            reviewed=dataset.meta.reviewed,
            cases=tuple(reviews),
        )

    @staticmethod
    def render(report: MultiTurnReport) -> str:
        """The sheet in Markdown. A digest mismatch is the first line, so a redirect to a file shows it at once."""
        out: list[str] = []
        if not report.digest_matches:
            out.append(
                "WARNING: the corpus is not the one the dataset was written on "
                f"(dataset {report.meta_digest[:12]}, corpus {report.corpus_digest[:12]}); the sources below may have moved."
            )
            out.append("")
        out += [
            "# Multi-turn dataset review sheet",
            "",
            f"{len(report.cases)} cases; {report.problem_count} with a PROBLEM; reviewed: {str(report.reviewed).lower()}.",
        ]
        for review in report.cases:
            case = review.case
            out += ["", f"## {case.id}", ""]
            for turn in case.history:
                out += [
                    f"History question: {turn.question}",
                    f"History answer: {turn.answer}",
                ]
            out += [
                "",
                f"Follow-up: {case.question}",
                "",
                f"Expected answer: {case.expected_answer}",
            ]
            source = case.sources[0]
            trail = " > ".join(source.headings) or "(before the first heading)"
            out += ["", f"Source: `{source.source_path}` · {trail}", ""]
            out += [f"PROBLEM: {reason}" for reason in review.problems] or ["Check: ok"]
            for number, line in enumerate(review.passage):
                out.append(("> >>> " if number == review.excerpt_line else "> ") + line)
        out.append("")
        return "\n".join(out)
