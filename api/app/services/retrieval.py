"""Find the chunks nearest to a question. Task: RAG-4.2 (ADR-117).

The service owns a short session per search instead of taking the request's: the chat route streams for as long as the
model generates, and a request session stays open until the stream ends, so it would hold a pooled connection that long.
This departs from "a service is a class over an `AsyncSession`", as `HealthService` does (ADR-110).
"""

import logging
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.models import Chunk, Document

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk as the prompt needs it: where it came from and its text. Plain data, so no session outlives the search."""

    chunk_id: str
    source_path: str
    headings: tuple[str, ...]
    content: str


def _headings(metadata: dict[str, object]) -> tuple[str, ...]:
    # The heading path is written by the chunker (3.3); a chunk without one simply shows its file.
    value = metadata.get("headings")
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


class RetrievalService:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        """The `k` live chunks of live documents nearest to `question` by cosine distance, nearest first.

        A dependency that is down (Ollama, Postgres) is a 503; any other exception is a bug and propagates (ADR-110).
        The log names the class of the error, never the question.
        """
        try:
            vector = await self._embeddings.aembed_query(question)
            statement = (
                select(
                    Chunk.id,
                    Chunk.content,
                    Chunk.chunk_metadata,
                    Document.source_path,
                )
                .join(Document, Chunk.document_id == Document.id)
                .where(Chunk.deleted.is_(False), Document.deleted.is_(False))
                # The id breaks a tie, so equal distances come back in the same order every time.
                .order_by(Chunk.embedding.cosine_distance(vector), Chunk.id)
                .limit(k)
            )
            async with self._session_factory() as session:
                rows = (await session.execute(statement)).all()
        except DEPENDENCY_ERRORS as error:
            logger.warning("retrieval dependency is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        return [
            RetrievedChunk(
                chunk_id=row.id,
                source_path=row.source_path,
                headings=_headings(row.chunk_metadata),
                content=row.content,
            )
            for row in rows
        ]
