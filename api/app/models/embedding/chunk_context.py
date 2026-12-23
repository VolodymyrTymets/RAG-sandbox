"""Table `chunk_contexts`: what contextual retrieval ranks for a chunk, instead of the chunk's own text and embedding (RAG-6.9, ADR-146).

A row counts only while its chunk and the chunk's document are live: every query joins them, so replacing a file (ADR-121) needs nothing here.
"""

from __future__ import annotations

from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Computed, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import TIMESTAMP, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.config import get_settings
from app.core.db import Base, IdMixin, SoftDeleteMixin


class ChunkContext(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chunk_contexts"

    chunk_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chunks.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    # What the model wrote about where the chunk sits in its file.
    context: Mapped[str] = mapped_column(Text)
    # The context, a blank line and the chunk's text: what is embedded and word-indexed.
    content: Mapped[str] = mapped_column(Text)
    # No vector index: the search is exact, as the one over `chunks` is (ADR-143, ADR-146).
    embedding: Mapped[list[float]] = mapped_column(
        VECTOR(get_settings().vector_dimension)
    )
    # The same `english` configuration as `chunks.content_tsv` (ADR-134), also written in revision `0006_chunk_contexts`.
    content_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        deferred=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )

    __table_args__ = (
        Index(
            "chunk_contexts_chunk_id_key",
            "chunk_id",
            unique=True,
            postgresql_where=text("NOT deleted"),
        ),
        Index("chunk_contexts_content_tsv_idx", "content_tsv", postgresql_using="gin"),
    )
