"""Reads `document.added` events and cuts each file into chunks. Task: RAG-3.3 (ADR-118).

Like `CorpusPublisherService` and `HealthService` it holds no `AsyncSession`: 3.3 only reads files and logs what it made.
Turning the chunks into rows with embeddings is 3.4, which will extend `_handle`. Running through the same events twice
is harmless because nothing is stored; skipping unchanged files is 3.5.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.core.events import ConsumedEvent, EventConsumer
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.chunking import ChunkDraft, MarkdownChunker

logger = logging.getLogger(__name__)

# An unparseable event is logged by its key, which should be a path; this bounds what a malformed one can put in the log.
MAX_LOGGED_KEY_CHARS = 200


@dataclass(frozen=True)
class ConsumeSummary:
    files: int
    chunks: int
    skipped: int

    @property
    def events(self) -> int:
        return self.files + self.skipped


class _SkipError(Exception):
    """The event cannot be turned into chunks. The text says why and never carries file content."""


class DocumentConsumerService:
    def __init__(
        self,
        consumer: EventConsumer,
        chunker: MarkdownChunker,
        corpus_dir: Path,
        *,
        poll_seconds: float,
    ) -> None:
        self._poll_seconds = poll_seconds
        self._consumer = consumer
        self._chunker = chunker
        self._corpus_dir = corpus_dir

    async def run(self, stop: asyncio.Event) -> ConsumeSummary:
        """Handle events until `stop` is set; the event in hand is finished first. A broker error ends the run."""
        files = chunks = skipped = 0
        while not stop.is_set():
            event = await self._consumer.poll(self._poll_seconds)
            if event is None:
                continue
            made = await self._handle(event)
            if made is None:
                skipped += 1
            else:
                files += 1
                chunks += made
            # Committed after the event is handled, so a crash in between reads it again (at-least-once). A skipped
            # event is committed too: one bad file must not block the partition (no dead-letter topic, ADR-118).
            await self._consumer.commit(event)
        return ConsumeSummary(files, chunks, skipped)

    async def _handle(self, event: ConsumedEvent) -> int | None:
        """The number of chunks made, or None when the event was skipped (and why was logged)."""
        try:
            added = DocumentAdded.model_validate_json(event.value or b"")
        except ValidationError:
            # Neither the error nor the value is logged: both repeat what was in the event. Its key is the path (ADR-115).
            key = (
                "none"
                if event.key is None
                else event.key.decode("utf-8", errors="replace")[:MAX_LOGGED_KEY_CHARS]
            )
            logger.warning(
                "skipped an invalid event at offset %d (key %s)", event.offset, key
            )
            return None
        try:
            # Reading and cutting a file is blocking work (python-core rule 6).
            drafts = await asyncio.to_thread(
                self._load, added.source_path, added.content_hash
            )
        except _SkipError as skip:
            logger.warning("skipped %s: %s", added.source_path, skip)
            return None
        logger.info("chunked %s: chunks=%d", added.source_path, len(drafts))
        return len(drafts)

    def _load(self, source_path: str, content_hash: str) -> list[ChunkDraft]:
        root = self._corpus_dir.resolve()
        try:
            # `DocumentAdded` refuses `..` and absolute paths; a symlink can still lead out, so the resolved path is checked.
            path = (root / source_path).resolve()
            if not path.is_relative_to(root):
                raise _SkipError("it is outside the corpus folder")
            data = path.read_bytes()
        except ValueError as error:
            # The schema only asks for a string, and the operating system refuses some (a NUL byte). Uncaught, this ends
            # the process before the commit and a restart reads the same event again for ever.
            raise _SkipError("its path is not valid") from error
        except OSError as error:
            raise _SkipError(f"it cannot be read ({type(error).__name__})") from error
        if hashlib.sha256(data).hexdigest() != content_hash:
            # A newer event carries the new hash (3.5).
            raise _SkipError("its content hash differs from the event")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise _SkipError("it is not UTF-8 text") from error
        return self._chunker.chunk(source_path, text)
