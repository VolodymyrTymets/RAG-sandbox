"""Table `chunks`: a piece of a document with its embedding (RAG-2.2).

The heading path of a chunk lives in `chunk_metadata`; its source file is the `document` it belongs to.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, SoftDeleteMixin
from app.models.document import Document

# The length of a bge-m3 embedding (ADR-105). A constant, not `Settings.vector_dimension`: reading the cached
# settings while the models are imported would be a new pattern, and the revision `0002_documents_chunks`
# writes the same number out. A different model needs a new revision and a re-embedding (ADR-112).
EMBEDDING_DIMENSION = 1024


class Chunk(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chunks"

    document_id: Mapped[str] = mapped_column(
        Text, ForeignKey("documents.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    # The bigger chunk this one was cut from (parent document / small-to-big, 6.8); null until then.
    parent_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("chunks.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSION))
    # `metadata` is the table registry on a declarative class, so the attribute has another name.
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )

    document: Mapped[Document] = relationship(back_populates="chunks")
    parent: Mapped[Chunk | None] = relationship(remote_side="Chunk.id")

    __table_args__ = (
        Index("chunks_document_id_idx", "document_id"),
        Index("chunks_parent_id_idx", "parent_id"),
        # Approximate nearest neighbours on cosine distance (ADR-112). The query filters `deleted`; the index does not.
        Index(
            "chunks_embedding_idx",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
