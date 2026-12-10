"""Find the chunks nearest to a question. Task: RAG-4.2 (ADR-117).

The service owns a short session per search instead of taking the request's: the chat route streams for as long as the
model generates, and a request session stays open until the stream ends, so it would hold a pooled connection that long.
This departs from "a service is a class over an `AsyncSession`", as `HealthService` does (ADR-110).
"""

import logging
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from sqlalchemy import select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.models import Chunk, Document

logger = logging.getLogger(__name__)

# What "Postgres is down" looks like here: a connection that cannot be made or kept. The wider DEPENDENCY_ERRORS of
# ADR-110 would also catch a wrong vector length or a missing table (`DataError`, `ProgrammingError`), which are
# configuration bugs that must stay visible as a 500, not read as "unreachable".
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk as the prompt needs it: where it came from and its text. Plain data, so no session outlives the search."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    content: str
    # Cosine distance to the question: 0 is the same direction, and a larger value is a weaker match.
    distance: float


def headings_of(metadata: dict[str, object]) -> tuple[str, ...]:
    # The heading path is written by the chunker (3.3); a chunk without one simply shows its file.
    value = metadata.get("headings")
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


class RetrievalService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        dimension: int,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        # `VECTOR_DIMENSION`: the length the `chunks.embedding` column takes (ADR-112).
        self._dimension = dimension

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        """The `k` live chunks of live documents nearest to `question` by cosine distance, nearest first.

        Ollama or Postgres being unreachable is a 503. Anything else is a bug and propagates as one (ADR-110): a vector
        of the wrong length (the embedding model and `VECTOR_DIMENSION` disagree) raises `RuntimeError`, and a database
        error that is not a lost connection is not mapped either. The log names the class of the error, never the question.
        """
        try:
            vector = await self._embeddings.aembed_query(question)
        except DEPENDENCY_ERRORS as error:
            logger.warning("embedding model is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        if len(vector) != self._dimension:
            raise RuntimeError(
                f"the embedding has {len(vector)} values, but VECTOR_DIMENSION is {self._dimension}"
            )
        distance = Chunk.embedding.cosine_distance(vector)
        statement = (
            select(
                Chunk.id,
                Chunk.content,
                Chunk.chunk_metadata,
                Document.source_path,
                distance.label("distance"),
            )
            .join(Document, Chunk.document_id == Document.id)
            .where(Chunk.deleted.is_(False), Document.deleted.is_(False))
            # The id breaks a tie, so equal distances come back in the same order every time.
            .order_by(distance, Chunk.id)
            .limit(k)
        )
        try:
            async with self._session_factory() as session:
                rows = (await session.execute(statement)).all()
        except _DATABASE_DOWN as error:
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        return [
            RetrievedChunk(
                chunk_id=row.id,
                source_path=row.source_path,
                headings=headings_of(row.chunk_metadata),
                content=row.content,
                distance=row.distance,
            )
            for row in rows
        ]
