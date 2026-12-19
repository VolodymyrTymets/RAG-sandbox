"""Cuts each live chunk into child chunks, embeds them and stores them in `chunk_children`. Task: RAG-6.8 (ADR-145).

The builder owns a short session per step and commits itself, as `DocumentStore` does: it is run by a command with no route to commit for it,
and a session held while the pieces are embedded would hold a connection for nothing. It only takes chunks that have no live child, so a run
that stopped half way is finished by the next one, and a second run does nothing.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from ollama import ResponseError
from sqlalchemy import ColumnElement, Row, exists, func, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.health import DEPENDENCY_ERRORS
from app.models import Chunk, ChunkChild, Document
from app.services.embedding.chunking import only_headings
from app.services.embedding.document_consumer import EmbeddingUnavailableError
from app.services.embedding.document_store import StoreUnavailableError

logger = logging.getLogger(__name__)

# What "Postgres is down" looks like, as in `DocumentStore`: anything else is a bug and must surface as itself.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)
# Chunks per transaction: a stopped run loses at most this much work. It does not change what is stored.
_PARENTS_PER_BATCH = 64


class ChildSplitter:
    """The pieces of one chunk. A chunk no longer than `size` is its own single piece."""

    def __init__(self, *, size: int, overlap: int) -> None:
        if size <= 0 or overlap < 0 or overlap >= size:
            raise ValueError(
                "child size and overlap must satisfy 0 <= overlap < size, with size above 0"
            )
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=size, chunk_overlap=overlap
        )

    def split(self, content: str) -> list[str]:
        # A piece of heading lines alone would match any question about the topic, as in the chunker (ADR-118).
        pieces = [
            piece
            for piece in self._splitter.split_text(content)
            if not only_headings(piece)
        ]
        # Never none: a chunk without a child could not be found, and the search refuses to run with one.
        return pieces or [content]


@dataclass(frozen=True)
class BuildSummary:
    parents: int
    children: int


class ChildChunkBuilder:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        splitter: ChildSplitter,
        embeddings: Embeddings,
        *,
        dimension: int,
        batch_size: int,
    ) -> None:
        self._session_factory = session_factory
        self._splitter = splitter
        self._embeddings = embeddings
        # `VECTOR_DIMENSION` and `EMBEDDING_BATCH_SIZE`, as for the chunks themselves.
        self._dimension = dimension
        self._batch_size = batch_size

    @staticmethod
    def has_no_live_child() -> ColumnElement[bool]:
        """A condition over `Chunk`: none of its children is live. The builder and the search read "covered" the same way."""
        return ~exists().where(
            ChunkChild.parent_id == Chunk.id, ChunkChild.deleted.is_(False)
        )

    async def build(self) -> BuildSummary:
        """Give every live chunk of a live document its children; a chunk that has some is left as it is."""
        parents = children = 0
        while batch := await self._pending():
            pieces = {row.id: self._splitter.split(row.content) for row in batch}
            vectors = await self._embed(
                [piece for parts in pieces.values() for piece in parts]
            )
            stored_parents, stored_children = await self._store(pieces, vectors)
            parents += stored_parents
            children += stored_children
            logger.info("child chunks: %d for %d chunks so far", children, parents)
        return BuildSummary(parents, children)

    async def _pending(self) -> Sequence[Row[str, str]]:
        statement = (
            select(Chunk.id, Chunk.content)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                self.has_no_live_child(),
            )
            .order_by(Chunk.id)
            .limit(_PARENTS_PER_BATCH)
        )
        try:
            async with self._session_factory() as session:
                return (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error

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

    async def _store(
        self, pieces: dict[str, list[str]], vectors: list[list[float]]
    ) -> tuple[int, int]:
        """Store the pieces of one batch in one transaction; returns how many chunks and children were written."""
        remaining = iter(vectors)
        parents = children = 0
        # The lock makes a second run wait, and the check after it sees what the first one wrote.
        # A parent soft-deleted since it was read (a file replaced meanwhile) is not returned, so it gets no children.
        lock = (
            select(Chunk.id)
            .where(Chunk.id.in_(pieces), Chunk.deleted.is_(False))
            .with_for_update()
        )
        done = select(func.distinct(ChunkChild.parent_id)).where(
            ChunkChild.parent_id.in_(pieces), ChunkChild.deleted.is_(False)
        )
        try:
            async with self._session_factory() as session, session.begin():
                live = set((await session.execute(lock)).scalars().all())
                taken = set((await session.execute(done)).scalars().all())
                for parent_id, parts in pieces.items():
                    rows = [
                        ChunkChild(
                            parent_id=parent_id,
                            chunk_index=index,
                            content=content,
                            embedding=next(remaining),
                        )
                        for index, content in enumerate(parts)
                    ]
                    if parent_id in taken or parent_id not in live:
                        continue
                    session.add_all(rows)
                    parents += 1
                    children += len(rows)
        except _DATABASE_DOWN as error:
            raise StoreUnavailableError(error) from error
        return parents, children
