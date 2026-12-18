"""`python -m app.cli --review-multi-turn-dataset` (RAG-6.4, ADR-139): checks the multi-turn dataset against the corpus and prints a review sheet.

Read-only, needs neither Ollama nor Postgres (P1). It checks what a machine can: every source is found the way 5.3 will look for it, and the corpus is the one
the file was written on. Whether a follow-up needs its history is the reader's call. The sheet holds text of the public docs on purpose; a failure message
on stderr never does (rule D8).
"""

import sys
from pathlib import Path

from app.config import Settings
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusMissingError
from app.services.eval.dataset_reviewer import DatasetReviewer
from app.services.eval.multi_turn_dataset_file import (
    MultiTurnDatasetError,
    MultiTurnDatasetFile,
)
from app.services.eval.passage_picker import PassagePicker


def review_multi_turn_dataset(settings: Settings, path: Path) -> int:
    """Prints the sheet and returns 0 when every source is found and the corpus matches the file's digest, else 1.

    When the file or the corpus cannot be read it prints one line on stderr and nothing on stdout.
    """
    try:
        dataset = MultiTurnDatasetFile.load(path)
        reviewer = DatasetReviewer(
            MarkdownChunker(size=settings.chunk_size, overlap=settings.chunk_overlap)
        )
        known = reviewer.known_files(settings.corpus_dir)
        corpus_digest = PassagePicker.corpus_digest(settings.corpus_dir)
        located = [
            (case, *reviewer.locate(case.sources[0], known)) for case in dataset.cases
        ]
    except (
        MultiTurnDatasetError,
        CorpusMissingError,
        OSError,
        UnicodeDecodeError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    digest_matches = dataset.meta.corpus_digest == corpus_digest
    problems = sum(1 for _, found, _, _ in located if found)
    out: list[str] = []
    if not digest_matches:
        out.append(
            "WARNING: the corpus is not the one the dataset was written on "
            f"(dataset {dataset.meta.corpus_digest[:12]}, corpus {corpus_digest[:12]}); the sources below may have moved."
        )
        out.append("")
    out += [
        "# Multi-turn dataset review sheet",
        "",
        f"{len(dataset.cases)} cases; {problems} with a PROBLEM; reviewed: {str(dataset.meta.reviewed).lower()}.",
    ]
    for case, found, passage, position in located:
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
        out += [f"PROBLEM: {reason}" for reason in found] or ["Check: ok"]
        for number, line in enumerate(passage):
            out.append(("> >>> " if number == position else "> ") + line)
    out.append("")
    sys.stdout.write("\n".join(out))
    return 0 if digest_matches and problems == 0 else 1
