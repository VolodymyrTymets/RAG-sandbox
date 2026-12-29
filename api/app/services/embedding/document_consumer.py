"""Reads `document.added` events, chunks each file, embeds the chunks and stores them. Tasks: RAG-3.3 to RAG-3.5.

ADR-118 (chunking, the consumer), ADR-120 (embedding, storing) and ADR-121 (replacing a changed file). It holds no
`AsyncSession`: the `DocumentStore` owns one per call. A stored file with the event's hash is left as it is, so reading
the same events again changes nothing; one with another hash has its chunks replaced.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from langchain_core.embeddings import Embeddings
from ollama import ResponseError
from pydantic import ValidationError

from app.core.events import ConsumedEvent, EventConsumer
from app.core.health import DEPENDENCY_ERRORS
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.chunking import ChunkDraft, MarkdownChunker
from app.services.embedding.document_store import (
    DocumentRejectedError,
    DocumentStore,
)

logger = logging.getLogger(__name__)

# An unparseable event is logged by its key, which should be a path; this bounds what a malformed one can put in the log.
MAX_LOGGED_KEY_CHARS = 200
# Embedded after a file was refused twice: if the model answers this, the fault is in the file.
_PROBE_TEXT = "ping"


@dataclass(frozen=True)
class ConsumeSummary:
    files: int
    chunks: int
    skipped: int
    already_stored: int = 0

    @property
    def events(self) -> int:
        return self.files + self.already_stored + self.skipped


class EmbeddingUnavailableError(Exception):
    """Ollama cannot give embeddings. The text names the settings and the error class, never the URL."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(
            f"cannot get embeddings from Ollama (OLLAMA_EMB, OLLAMA_EMB_MODEL): {type(error).__name__}"
        )


class _NotStored(Enum):
    """Why an event added no file."""

    SKIPPED = auto()
    ALREADY_STORED = auto()


class _SkipError(Exception):
    """The file of the event cannot be ingested. The text says why and never carries file content."""


class DocumentConsumerService:
    def __init__(
        self,
        consumer: EventConsumer,
        chunker: MarkdownChunker,
        corpus_dir: Path,
        store: DocumentStore,
        embeddings: Embeddings,
        *,
        dimension: int,
        batch_size: int,
        poll_seconds: float,
    ) -> None:
        self._poll_seconds = poll_seconds
        self._consumer = consumer
        self._chunker = chunker
        self._corpus_dir = corpus_dir
        self._store = store
        self._embeddings = embeddings
        # `VECTOR_DIMENSION`: the length the `chunks.embedding` column takes (ADR-112).
        self._dimension = dimension
        self._batch_size = batch_size

    async def run(self, stop: asyncio.Event) -> ConsumeSummary:
        """Handle events until `stop` is set; the event in hand is finished first.

        A broker, Ollama or database error ends the run before the commit, so the event is read again at the next start.
        """
        files = chunks = skipped = already_stored = 0
        while not stop.is_set():
            event = await self._consumer.poll(self._poll_seconds)
            if event is None:
                continue
            made = await self._handle(event)
            if made is _NotStored.SKIPPED:
                skipped += 1
            elif made is _NotStored.ALREADY_STORED:
                already_stored += 1
            else:
                files += 1
                chunks += made
            # Committed after the event is handled, so a crash in between reads it again (at-least-once). A skipped
            # event is committed too: one bad file must not block the partition (no dead-letter topic, ADR-118).
            await self._consumer.commit(event)
        return ConsumeSummary(files, chunks, skipped, already_stored)

    async def _handle(self, event: ConsumedEvent) -> int | _NotStored:
        """The number of chunks stored, or why the event added no file (which was logged)."""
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
            return _NotStored.SKIPPED
        # The schema only asks for a string, and Postgres refuses a NUL byte in a query. Uncaught, the lookup below ends
        # the process before the commit and a restart reads the same event again for ever.
        if "\x00" in added.source_path:
            logger.warning("skipped %s: its path is not valid", added.source_path)
            return _NotStored.SKIPPED
        # Asked before the file is read: embedding is the slow part, and an unchanged file is not embedded again.
        stored = await self._store.find(added.source_path)
        if stored is not None and stored.deleted:
            logger.info("already stored %s (soft-deleted)", added.source_path)
            return _NotStored.ALREADY_STORED
        if stored is not None and stored.content_hash == added.content_hash:
            logger.info("already stored %s", added.source_path)
            return _NotStored.ALREADY_STORED
        try:
            data = await self._read(added)
            # Cutting a file is blocking work (python-core rule 6).
            drafts = await asyncio.to_thread(
                self._chunk, added.source_path, added.content_hash, data
            )
            vectors = await self._embed(drafts)
            await self._store.save(
                added.source_path, added.content_hash, drafts, vectors
            )
        except (_SkipError, DocumentRejectedError) as skip:
            logger.warning("skipped %s: %s", added.source_path, skip)
            return _NotStored.SKIPPED
        # An old event of a changed file never gets here: `_chunk` refuses a file that does not match its event.
        logger.info(
            "%s %s: chunks=%d",
            "stored" if stored is None else "replaced",
            added.source_path,
            len(drafts),
        )
        return len(drafts)

    async def _embed(self, drafts: list[ChunkDraft]) -> list[list[float]]:
        """One vector per draft, in order. Only the chunk's own text is embedded (ADR-120)."""
        vectors: list[list[float]] = []
        for start in range(0, len(drafts), self._batch_size):
            batch = [d.content for d in drafts[start : start + self._batch_size]]
            vectors.extend(await self._embed_batch(batch))
        # A model that disagrees with `VECTOR_DIMENSION` is a configuration bug, as in `RetrievalService`.
        if len(vectors) != len(drafts) or any(
            len(vector) != self._dimension for vector in vectors
        ):
            raise RuntimeError(
                f"expected {len(drafts)} embeddings of {self._dimension} values (VECTOR_DIMENSION)"
            )
        return vectors

    async def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        """The vectors of one batch. A batch the model keeps refusing skips its file (ADR-120)."""
        try:
            return await self._call_model(batch)
        except ResponseError as error:
            # Tried once more: a busy or restarting model also answers with an error.
            logger.warning(
                "the embedding model answered HTTP %d, trying once more",
                error.status_code,
            )
        try:
            return await self._call_model(batch)
        except ResponseError as error:
            # A missing model or a broken server refuses every text: then no file is to blame, and none may be skipped.
            try:
                await self._call_model([_PROBE_TEXT])
            except ResponseError as probe_error:
                raise EmbeddingUnavailableError(probe_error) from probe_error
            raise _SkipError(
                f"the embedding model refuses its text (HTTP {error.status_code})"
            ) from error

    async def _call_model(self, texts: list[str]) -> list[list[float]]:
        """One call. `ResponseError` (the server answered) is the caller's to judge; the rest means it is down."""
        try:
            return await self._embeddings.aembed_documents(texts)
        except ResponseError:
            raise
        except DEPENDENCY_ERRORS as error:
            raise EmbeddingUnavailableError(error) from error

    async def _read(self, added: DocumentAdded) -> bytes:
        """The bytes the event names: an upload's from Postgres (RAG-7.1, ADR-152), a corpus file's from the folder."""
        if added.file_id is None:
            # Reading a file is blocking work (python-core rule 6).
            return await asyncio.to_thread(self._read_corpus_file, added.source_path)
        data = await self._store.read_upload(added.file_id, added.source_path)
        if data is None:
            raise _SkipError("no upload with this id and name")
        return data

    def _read_corpus_file(self, source_path: str) -> bytes:
        root = self._corpus_dir.resolve()
        try:
            # `DocumentAdded` refuses `..` and absolute paths; a symlink can still lead out, so the resolved path is checked.
            path = (root / source_path).resolve()
            if not path.is_relative_to(root):
                raise _SkipError("it is outside the corpus folder")
            return path.read_bytes()
        except ValueError as error:
            # The schema only asks for a string, and the operating system refuses some (a NUL byte). Uncaught, this ends
            # the process before the commit and a restart reads the same event again for ever.
            raise _SkipError("its path is not valid") from error
        except OSError as error:
            raise _SkipError(f"it cannot be read ({type(error).__name__})") from error

    def _chunk(
        self, source_path: str, content_hash: str, data: bytes
    ) -> list[ChunkDraft]:
        if hashlib.sha256(data).hexdigest() != content_hash:
            # A newer event carries the new hash (ADR-121).
            raise _SkipError("its content hash differs from the event")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise _SkipError("it is not UTF-8 text") from error
        # Postgres text cannot hold a NUL byte: stored, it would fail the same way on every restart.
        if "\x00" in text:
            raise _SkipError("it holds a NUL byte")
        return self._chunker.chunk(source_path, text)
