"""Gives every live chunk its context, embeds the two together and stores them in `chunk_contexts`. Task: RAG-6.9 (ADR-146).

Like `ChildChunkBuilder` it owns a short session per step and commits itself, and it takes only chunks with no live row, so a stopped run is
finished by the next one. Each context is in the cache as soon as it is written, so what a stop loses is only the embedding.
"""

import asyncio
import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from langchain_core.embeddings import Embeddings
from ollama import ResponseError
from sqlalchemy import ColumnElement, Row, exists, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context_model import ContextPromptTooLong
from app.core.health import DEPENDENCY_ERRORS
from app.models import Chunk, ChunkContext, Document
from app.services.embedding.context_cache import ContextCache
from app.services.embedding.context_writer import (
    NUM_CTX,
    NUM_PREDICT,
    PROMPT_VERSION,
    WINDOW_SIZE,
    BlankContextError,
    ContextWindows,
    ContextWriter,
)
from app.services.embedding.document_consumer import EmbeddingUnavailableError
from app.services.embedding.document_store import StoreUnavailableError

logger = logging.getLogger(__name__)

_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)
# Chunks per transaction: a stopped run embeds at most this many again.
_CHUNKS_PER_BATCH = 16


class ContextBuildError(Exception):
    """The build cannot go on for this file. The text names the file and what to do, never its text."""


@dataclass(frozen=True)
class ContextSummary:
    chunks: int
    # Written by the model in this run; the rest of `chunks` came from the cache.
    written: int
    not_located: int


@dataclass(frozen=True)
class _Pending:
    chunk_id: str
    content: str
    context: str


class ContextualChunkBuilder:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        corpus_dir: Path,
        cache: ContextCache,
        embeddings: Embeddings,
        *,
        writer: ContextWriter | None,
        model: str,
        dimension: int,
        batch_size: int,
    ) -> None:
        self._session_factory = session_factory
        self._corpus_dir = corpus_dir
        self._cache = cache
        self._embeddings = embeddings
        # `None` is the eval's mode: every context must be in the cache, and no model is called.
        self._writer = writer
        # The file and window start of the last context the model wrote, to free its memory when the next one differs.
        self._window: tuple[str, int] | None = None
        # `OLLAMA_LLM_MODEL`: part of the cache key.
        self._model = model
        self._dimension = dimension
        self._batch_size = batch_size

    @staticmethod
    def has_no_live_context() -> ColumnElement[bool]:
        """A condition over `Chunk`: it has no live row. The builder and the search read "covered" the same way."""
        return ~exists().where(
            ChunkContext.chunk_id == Chunk.id, ChunkContext.deleted.is_(False)
        )

    async def build(self) -> ContextSummary:
        documents = await self._pending_documents()
        chunks = written = not_located = 0
        for number, document in enumerate(documents, start=1):
            built, new, missed = await self._build_document(
                document.id, document.source_path, document.content_hash
            )
            chunks += built
            written += new
            not_located += missed
            logger.info(
                "contexts: file %d of %d done (%s), %d chunks so far",
                number,
                len(documents),
                document.source_path,
                chunks,
            )
        return ContextSummary(chunks, written, not_located)

    async def _pending_documents(self) -> Sequence[Row[str, str, str]]:
        statement = (
            select(Document.id, Document.source_path, Document.content_hash)
            .where(
                Document.deleted.is_(False),
                exists().where(
                    Chunk.document_id == Document.id,
                    Chunk.deleted.is_(False),
                    self.has_no_live_context(),
                ),
            )
            .order_by(Document.source_path)
        )
        try:
            async with self._session_factory() as session:
                return (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

    async def _build_document(
        self, document_id: str, source_path: str, content_hash: str
    ) -> tuple[int, int, int]:
        """The chunks stored, the contexts the model wrote and the chunks that were not located, for one file."""
        # Every live chunk, those with a row too: a chunk's place depends on the ones before it.
        statement = (
            select(
                Chunk.id,
                Chunk.content,
                self.has_no_live_context().label("pending"),
            )
            .where(Chunk.document_id == document_id, Chunk.deleted.is_(False))
            .order_by(Chunk.chunk_index)
        )
        try:
            async with self._session_factory() as session:
                rows = (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        text = await asyncio.to_thread(self._read, source_path, content_hash)
        places = ContextWindows.place(text, [row.content for row in rows])
        batch: list[_Pending] = []
        stored = written = 0
        for row, offset in zip(rows, places.offsets, strict=True):
            if not row.pending:
                continue
            window = ContextWindows.at(text, offset)
            key = ContextCache.key(
                model=self._model,
                prompt_version=PROMPT_VERSION,
                window_size=WINDOW_SIZE,
                window_start=window.start,
                num_ctx=NUM_CTX,
                num_predict=NUM_PREDICT,
                content_hash=content_hash,
                chunk=row.content,
            )
            context = self._cache.get(key)
            if context is None:
                if self._writer is None:
                    raise ContextBuildError(
                        f"no cached context for a chunk of {source_path}: run `python -m app.cli --build-contextual-chunks` first"
                    )
                try:
                    if self._window not in (None, (content_hash, window.start)):
                        await self._writer.release()
                    self._window = (content_hash, window.start)
                    context = await self._writer.write(window, row.content)
                except (BlankContextError, ContextPromptTooLong) as error:
                    raise ContextBuildError(f"{source_path}: {error}") from error
                self._cache.put(key, context)
                written += 1
            batch.append(_Pending(row.id, row.content, context))
            if len(batch) == _CHUNKS_PER_BATCH:
                stored += await self._store(batch)
                batch = []
        if batch:
            stored += await self._store(batch)
        return stored, written, places.missed

    def _read(self, source_path: str, content_hash: str) -> str:
        # The same check as the consumer's (`DocumentConsumerService._read_corpus_file`): a path that leads out of the folder is not read.
        root = self._corpus_dir.resolve()
        try:
            path = (root / source_path).resolve()
            if not path.is_relative_to(root):
                raise ContextBuildError(f"{source_path} is outside the corpus folder")
            data = path.read_bytes()
        except (OSError, ValueError) as error:
            raise ContextBuildError(
                f"{source_path} cannot be read ({type(error).__name__})"
            ) from error
        if hashlib.sha256(data).hexdigest() != content_hash:
            raise ContextBuildError(
                f"{source_path} is not the file its chunks were cut from: ingest it again, then build"
            )
        return data.decode("utf-8")

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        try:
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                vectors.extend(await self._embeddings.aembed_documents(batch))
        except ResponseError as error:
            raise EmbeddingUnavailableError(error) from error
        except DEPENDENCY_ERRORS as error:
            raise EmbeddingUnavailableError(error) from error
        if len(vectors) != len(texts) or any(
            len(vector) != self._dimension for vector in vectors
        ):
            raise RuntimeError(
                f"expected {len(texts)} embeddings of {self._dimension} values (VECTOR_DIMENSION)"
            )
        return vectors

    async def _store(self, batch: list[_Pending]) -> int:
        """Embed and store one batch in one transaction; returns how many rows were written."""
        contents = [f"{item.context}\n\n{item.content}" for item in batch]
        vectors = await self._embed(contents)
        ids = [item.chunk_id for item in batch]
        # As in `ChildChunkBuilder`: the lock makes a second run wait, and a chunk soft-deleted meanwhile gets no row.
        lock = (
            select(Chunk.id)
            .where(Chunk.id.in_(ids), Chunk.deleted.is_(False))
            .with_for_update()
        )
        done = select(ChunkContext.chunk_id).where(
            ChunkContext.chunk_id.in_(ids), ChunkContext.deleted.is_(False)
        )
        try:
            async with self._session_factory() as session, session.begin():
                live = set((await session.execute(lock)).scalars().all())
                taken = set((await session.execute(done)).scalars().all())
                rows = [
                    ChunkContext(
                        chunk_id=item.chunk_id,
                        context=item.context,
                        content=content,
                        embedding=vector,
                    )
                    for item, content, vector in zip(
                        batch, contents, vectors, strict=True
                    )
                    if item.chunk_id in live and item.chunk_id not in taken
                ]
                session.add_all(rows)
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        return len(rows)
