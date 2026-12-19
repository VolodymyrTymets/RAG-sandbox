"""Table `chunks`: a piece of a document with its embedding (RAG-2.2).

The heading path of a chunk lives in `chunk_metadata`; its source file is the `document` it belongs to.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Computed, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import get_settings
from app.core.db import Base, IdMixin, SoftDeleteMixin
from app.models.embedding.document import Document


class Chunk(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chunks"

    document_id: Mapped[str] = mapped_column(
        Text, ForeignKey("documents.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    # The bigger chunk this one was cut from; always null. Small-to-big (6.8) keeps its pieces in `chunk_children` (ADR-145).
    parent_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("chunks.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    # The length comes from `VECTOR_DIMENSION`, read once when the models are imported (ADR-112). The frozen revision
    # `0002_documents_chunks` wrote 1024, so another value needs a new revision and a re-embedding.
    embedding: Mapped[list[float]] = mapped_column(
        VECTOR(get_settings().vector_dimension)
    )
    # `metadata` is the table registry on a declarative class, so the attribute has another name.
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    # The words of `content` for the keyword leg of the hybrid search (RAG-6.1, ADR-134). Postgres fills it, so it is never
    # written, and it is deferred so a normal read does not carry it. The `english` configuration is also written in the
    # frozen revision `0004_chunks_fts`.
    content_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        deferred=True,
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
        # Keyword search over `content_tsv` (RAG-6.1). The query filters `deleted`; the index does not.
        Index("chunks_content_tsv_idx", "content_tsv", postgresql_using="gin"),
    )
