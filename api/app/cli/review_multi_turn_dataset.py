"""`python -m app.cli --review-multi-turn-dataset` (RAG-6.4, ADR-139): checks the multi-turn dataset against the corpus and prints a review sheet.

Read-only, needs neither Ollama nor Postgres (P1). The checks and the sheet are `MultiTurnReviewer`'s; this module reads the file, prints and sets the exit
status. The sheet holds text of the public docs on purpose; a failure message on stderr never does (rule D8).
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
from app.services.eval.multi_turn_reviewer import MultiTurnReviewer


def review_multi_turn_dataset(settings: Settings, path: Path) -> int:
    """Prints the sheet and returns 0 when every source is found and the corpus matches the file's digest, else 1.

    When the file or the corpus cannot be read it prints one line on stderr and nothing on stdout.
    """
    try:
        dataset = MultiTurnDatasetFile.load(path)
        reviewer = MultiTurnReviewer(
            DatasetReviewer(
                MarkdownChunker(
                    size=settings.chunk_size, overlap=settings.chunk_overlap
                )
            )
        )
        report = reviewer.check(dataset, settings.corpus_dir)
    except (
        MultiTurnDatasetError,
        CorpusMissingError,
        OSError,
        UnicodeDecodeError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(MultiTurnReviewer.render(report))
    return 0 if report.ok else 1
