"""The vector search: the first stage of run 0, the chunks nearest to the query's embedding. Tasks: RAG-4.2 (ADR-117); moved here by RAG-6.5.0 (ADR-141)."""

from sqlalchemy import ColumnElement, Row, Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document
from app.services.retrievals.chunks import ChunkRow


class VectorSearch:
    """The nearest chunks by cosine distance."""

    @staticmethod
    def section_filter(section: str | None) -> list[ColumnElement[bool]]:
        """The condition that keeps a query over `Document` to the files under the top folder `section`; none without one (RAG-6.6, ADR-143).

        The slash keeps `cli` from matching `client/`, and `autoescape` keeps a `_` in a folder name from matching any character.
        """
        if section is None:
            return []
        return [Document.source_path.startswith(f"{section}/", autoescape=True)]

    @staticmethod
    def statement(
        vector: list[float], k: int, section: str | None = None
    ) -> Select[ChunkRow]:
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
            .where(
                Chunk.deleted.is_(False),
                Document.deleted.is_(False),
                *VectorSearch.section_filter(section),
            )
            # The id breaks a tie, so equal distances come back in the same order every time.
            .order_by(distance, Chunk.id)
            .limit(k)
        )

    async def rank(
        self,
        session: AsyncSession,
        question: str,
        vector: list[float],
        pool: int,
        section: str | None = None,
    ) -> list[Row[ChunkRow]]:
        nearest = self.statement(vector, pool, section)
        return list((await session.execute(nearest)).all())
