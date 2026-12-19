"""The stored embeddings of the chunks of a pool, which MMR compares with each other. Task: RAG-6.7 (ADR-144).

The session is this class's own and closes before the pick is computed. A chunk soft-deleted since the search is read all the same: the pool
is already chosen.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ServiceUnavailableError
from app.models import Chunk

logger = logging.getLogger(__name__)

# What "Postgres is down" looks like here, as in `RetrievalService`: anything wider would hide a configuration bug.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


class ChunkEmbeddingsReading(Protocol):
    """What `MmrReranking` needs of the embeddings; tests pass a fake with the same member."""

    async def read(self, chunk_ids: Sequence[str]) -> dict[str, list[float]]: ...


class ChunkEmbeddingsReader:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def read(self, chunk_ids: Sequence[str]) -> dict[str, list[float]]:
        """The embedding of each of these chunks, by id. Postgres being unreachable is a 503."""
        statement = select(Chunk.id, Chunk.embedding).where(Chunk.id.in_(chunk_ids))
        try:
            async with self._session_factory() as session:
                rows = (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        # pgvector hands over a numpy array: plain floats from here on.
        return {row.id: [float(value) for value in row.embedding] for row in rows}
