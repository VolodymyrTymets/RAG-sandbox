"""Walks the corpus folder and sends one `document.added` event per Markdown file. Task: RAG-3.2 (ADR-115).

Like `HealthService` it holds no `AsyncSession`: it reads files and talks to the event bus, which it takes as a protocol.
Running it twice sends two sets of events on purpose; skipping unchanged files is the consumer's job (3.5).
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from app.core.events import EventBusError, EventPublisher
from app.schemas.embedding.document_events import DocumentAdded

logger = logging.getLogger(__name__)

FETCH_HINT = "run ./fetch-corpus.sh"


class CorpusMissingError(RuntimeError):
    """The corpus folder is missing or holds no Markdown file, so there is nothing to send."""


class CorpusPublishError(RuntimeError):
    """The run stopped part way. `sent` events were acknowledged out of `total`; events already sent stay sent."""

    def __init__(self, message: str, *, sent: int, total: int) -> None:
        super().__init__(f"{message}; {sent} of {total} events acknowledged")
        self.sent = sent
        self.total = total


@dataclass(frozen=True)
class CorpusFile:
    # Relative to the corpus folder with `/` separators: the key of the event and `documents.source_path` (ADR-112).
    source_path: str
    path: Path


def list_corpus_files(corpus_dir: Path) -> list[CorpusFile]:
    """The Markdown files under `corpus_dir`, sorted by path. Symlinks are skipped: the fetch script writes none."""
    if not corpus_dir.is_dir():
        raise CorpusMissingError(f"no corpus folder at {corpus_dir}: {FETCH_HINT}")
    files = [
        CorpusFile(path.relative_to(corpus_dir).as_posix(), path)
        for path in corpus_dir.rglob("*.md")
        if path.is_file() and not path.is_symlink()
    ]
    if not files:
        raise CorpusMissingError(f"no Markdown file in {corpus_dir}: {FETCH_HINT}")
    return sorted(files, key=lambda file: file.source_path)


class CorpusPublisherService:
    def __init__(self, publisher: EventPublisher, topic: str) -> None:
        self._publisher = publisher
        self._topic = topic

    def list_corpus(self, corpus_dir: Path) -> list[CorpusFile]:
        return list_corpus_files(corpus_dir)

    async def publish(self, corpus_dir: Path) -> int:
        """Make sure the topic exists, then send one event per file, waiting for each acknowledgement. Returns the count."""
        # The corpus is checked first: a missing folder must not touch the broker or create the topic.
        # Off the event loop too: walking the folder is blocking I/O (python-core rule 6).
        files = await asyncio.to_thread(self.list_corpus, corpus_dir)
        await self._publisher.ensure_topic(self._topic)
        for sent, file in enumerate(files):
            try:
                # Off the event loop: reading a file is blocking I/O (python-core rule 6).
                content = await asyncio.to_thread(file.path.read_bytes)
            except OSError as error:
                raise CorpusPublishError(
                    f"cannot read {file.source_path}", sent=sent, total=len(files)
                ) from error
            event = DocumentAdded(
                source_path=file.source_path,
                content_hash=hashlib.sha256(content).hexdigest(),
            )
            try:
                await self._publisher.publish(self._topic, file.source_path, event)
            except EventBusError as error:
                raise CorpusPublishError(
                    str(error), sent=sent, total=len(files)
                ) from error
        logger.info("sent %d events to %s", len(files), self._topic)
        return len(files)
