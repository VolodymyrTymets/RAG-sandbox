"""Checks the golden dataset against the corpus and renders the sheet a human reviews it from. Task: RAG-5.2 (ADR-127).

Read-only and local: it reads the dataset and the corpus folder, nothing else (P1). It judges no case: it only says whether a source
can still be found the way 5.3 will look for it (the excerpt in the file, and in a chunk of it) and shows the passage around it.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset, GoldenSource
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.passage_picker import PassagePicker
from app.services.eval.retrieval_scorer import RetrievalScorer

# The passage shown for a source: its section of the file, cut so one sheet entry stays readable.
MAX_PASSAGE_LINES = 40
_HEADING = re.compile(r"#{1,6} ")
_FENCE = "```"


@dataclass(frozen=True)
class CaseReview:
    case: GoldenCase
    # Empty when the case is fine. Each entry is one reason, without the text of the docs.
    problems: tuple[str, ...]
    # The lines of the source section around the excerpt; empty for a not-answerable case or a source that cannot be read.
    passage: tuple[str, ...]
    # Index into `passage` of the line that holds the excerpt, or -1.
    excerpt_line: int


@dataclass(frozen=True)
class ReviewReport:
    meta_digest: str
    corpus_digest: str
    cases: tuple[CaseReview, ...]

    @property
    def digest_matches(self) -> bool:
        return self.meta_digest == self.corpus_digest

    @property
    def problem_count(self) -> int:
        return sum(1 for review in self.cases if review.problems)

    @property
    def ok(self) -> bool:
        return self.digest_matches and self.problem_count == 0


class DatasetReviewer:
    def __init__(self, chunker: MarkdownChunker) -> None:
        self._chunker = chunker

    @staticmethod
    def section(lines: list[str], index: int) -> tuple[list[str], int]:
        """The lines from the heading above `lines[index]` to the next heading, cut to `MAX_PASSAGE_LINES` around the line.

        Returns them with the position of `lines[index]` in them. A `#` line inside a code fence is not a heading.
        """
        in_code = False
        headings: list[int] = []
        for number, line in enumerate(lines):
            if line.lstrip().startswith(_FENCE):
                in_code = not in_code
            elif not in_code and _HEADING.match(line):
                headings.append(number)
        start = max((n for n in headings if n <= index), default=0)
        end = min((n for n in headings if n > index), default=len(lines))
        if end - start > MAX_PASSAGE_LINES:
            # Keep the excerpt in view: start at its heading when it is near, else a few lines above the excerpt.
            start = start if index - start < MAX_PASSAGE_LINES // 2 else index - 5
            end = min(end, start + MAX_PASSAGE_LINES)
        return lines[start:end], index - start

    def _in_a_chunk(self, source_path: str, text: str, excerpt: str) -> bool:
        # The rule 5.3 scores by lives in one place, so the review and the scores cannot disagree (ADR-127, ADR-128).
        return any(
            RetrievalScorer.contains_excerpt(draft.content, excerpt)
            for draft in self._chunker.chunk(source_path, text)
        )

    @staticmethod
    def known_files(corpus_dir: Path) -> dict[str, Path]:
        """The corpus files by the exact `documents.source_path` a retrieved chunk carries."""
        return {
            file.source_path: file.path
            for file in CorpusPublisherService.list_corpus(corpus_dir)
        }

    def locate(
        self, source: GoldenSource, known: dict[str, Path]
    ) -> tuple[tuple[str, ...], tuple[str, ...], int]:
        """Whether `source` can be found the way 5.3 looks for it: its problems (none when fine), the passage around it, and the excerpt's line in it.

        Shared by the golden dataset's review and the multi-turn one (RAG-6.4), so the two cannot disagree on what a found source is.
        """
        # The files ingestion knows, by the exact `documents.source_path` a retrieved chunk carries: a hand-edited path that only
        # resolves to a file (`./p.md`, a symlink, outside the folder) would be a silent recall miss in 5.3.
        path = known.get(source.source_path)
        if path is None:
            return ("the source file is not in the corpus",), (), -1
        try:
            text = path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            return ("the source file cannot be read",), (), -1
        lines = text.splitlines()
        index = next(
            (number for number, line in enumerate(lines) if source.excerpt in line), -1
        )
        if index < 0:
            return ("the excerpt is not in the source file",), (), -1
        passage, position = self.section(lines, index)
        problems = (
            ()
            if self._in_a_chunk(source.source_path, text, source.excerpt)
            else ("the excerpt is in the file but in no chunk of it",)
        )
        return problems, tuple(passage), position

    def _review_source(self, case: GoldenCase, known: dict[str, Path]) -> CaseReview:
        problems, passage, position = self.locate(case.sources[0], known)
        return CaseReview(case, problems, passage, position)

    def check(self, dataset: GoldenDataset, corpus_dir: Path) -> ReviewReport:
        known = self.known_files(corpus_dir)
        reviews = tuple(
            self._review_source(case, known)
            if case.answerable
            else CaseReview(case, (), (), -1)
            for case in dataset.cases
        )
        return ReviewReport(
            meta_digest=dataset.meta.corpus_digest,
            corpus_digest=PassagePicker.corpus_digest(corpus_dir),
            cases=reviews,
        )

    @staticmethod
    def render(report: ReviewReport) -> str:
        """The sheet in Markdown. A digest mismatch is the first line, so a redirect to a file shows it at once."""
        answerable = sum(1 for review in report.cases if review.case.answerable)
        out: list[str] = []
        if not report.digest_matches:
            out.append(
                "WARNING: the corpus is not the one the dataset was drafted on "
                f"(dataset {report.meta_digest[:12]}, corpus {report.corpus_digest[:12]}); the sources below may have moved."
            )
            out.append("")
        out.append("# Golden dataset review sheet")
        out.append("")
        out.append(
            f"{len(report.cases)} cases: {answerable} answerable, {len(report.cases) - answerable} not answerable; "
            f"{report.problem_count} with a PROBLEM."
        )
        for review in report.cases:
            case = review.case
            out += ["", f"## {case.id} · {case.kind}", ""]
            out.append(f"Question: {case.question}")
            out.append("")
            out.append(f"Expected answer: {case.expected_answer}")
            if case.answerable:
                source = case.sources[0]
                trail = " > ".join(source.headings) or "(before the first heading)"
                out += ["", f"Source: `{source.source_path}` · {trail}"]
            out.append("")
            if review.problems:
                out += [f"PROBLEM: {reason}" for reason in review.problems]
            else:
                out.append("Check: ok")
            for number, line in enumerate(review.passage):
                out.append(("> >>> " if number == review.excerpt_line else "> ") + line)
        out.append("")
        return "\n".join(out)
