"""Table `chunk_children`: a small piece of a chunk with its own embedding, which small-to-big retrieval matches (RAG-6.8, ADR-145).

The chunk it was cut from is its parent, and the parent is what the search returns. A child counts only while its parent and the parent's
document are live: every query joins them, so replacing a file (ADR-121) needs nothing here.
"""

from __future__ import annotations

from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from app.config import get_settings
from app.core.db import Base, IdMixin, SoftDeleteMixin


class ChunkChild(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chunk_children"

    parent_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chunks.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    # Counts from 0 within the parent, in reading order.
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    # No vector index: the child search is exact, as the search over `chunks` is (ADR-143, ADR-145).
    embedding: Mapped[list[float]] = mapped_column(
        VECTOR(get_settings().vector_dimension)
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )

    __table_args__ = (Index("chunk_children_parent_id_idx", "parent_id"),)
