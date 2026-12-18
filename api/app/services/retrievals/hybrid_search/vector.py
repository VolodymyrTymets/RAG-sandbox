"""The vector search: the first stage of run 0, the chunks nearest to the query's embedding. Tasks: RAG-4.2 (ADR-117); moved here by RAG-6.5.0 (ADR-141)."""

from sqlalchemy import Row, Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document
from app.services.retrievals.chunks import ChunkRow


class VectorSearch:
    """The nearest chunks by cosine distance."""

    @staticmethod
    def statement(vector: list[float], k: int) -> Select[ChunkRow]:
        distance = Chunk.embedding.cosine_distance(vector)
        return (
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

    async def rank(
        self, session: AsyncSession, question: str, vector: list[float], pool: int
    ) -> list[Row[ChunkRow]]:
        return list((await session.execute(self.statement(vector, pool))).all())
