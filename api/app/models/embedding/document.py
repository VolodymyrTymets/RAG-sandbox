"""Table `documents`: one Markdown file of the corpus (RAG-2.2). Its pieces are the rows of `chunks`.

Names are snake_case, unlike the older tables (`.claude/rules/api-conventions.md`, rule 5), so the timestamps are
declared here instead of taken from `TimestampMixin`, whose columns are `createdAt` and `updatedAt`.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, SoftDeleteMixin, utc_now

if TYPE_CHECKING:
    from app.models.embedding.chunk import Chunk


class Document(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "documents"

    # Relative to the corpus folder, e.g. `techniques/caching.md`. Unique, so a file is one row (re-ingest, 3.5).
    source_path: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    # sha256 hex of the file bytes. Ingestion skips a stored path with this hash and replaces its chunks on another one.
    content_hash: Mapped[str] = mapped_column(Text)
    # `metadata` is the table registry on a declarative class, so the attribute has another name.
    doc_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(precision=3), default=utc_now, onupdate=utc_now
    )

    chunks: Mapped[list[Chunk]] = relationship(back_populates="document")

    __table_args__ = (Index("documents_source_path_key", "source_path", unique=True),)
