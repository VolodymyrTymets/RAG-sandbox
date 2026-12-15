"""`python -m app.cli --review-golden-dataset` (RAG-5.2, ADR-127): checks the dataset against the corpus and prints the review sheet.

Read-only: it writes nothing and needs neither Ollama nor Postgres (P1). The sheet goes to stdout so it can be redirected; it holds
text of the public docs on purpose, which is why a failure message on stderr never does (rule D8).
"""

import sys
from pathlib import Path

from app.config import Settings
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusMissingError
from app.services.eval.dataset_reviewer import DatasetReviewer
from app.services.eval.golden_dataset_file import (
    GoldenDatasetError,
    GoldenDatasetFile,
)


def review_golden_dataset(settings: Settings, path: Path) -> int:
    """Prints the sheet and returns 0 when every source is found and the corpus is the one the dataset was drafted on, else 1.

    When the dataset or the corpus cannot be read it prints one line on stderr and nothing on stdout.
    """
    try:
        dataset = GoldenDatasetFile.load(path)
        reviewer = DatasetReviewer(
            MarkdownChunker(size=settings.chunk_size, overlap=settings.chunk_overlap)
        )
        report = reviewer.check(dataset, settings.corpus_dir)
    except (
        GoldenDatasetError,
        CorpusMissingError,
        OSError,
        UnicodeDecodeError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(DatasetReviewer.render(report))
    return 0 if report.ok else 1
