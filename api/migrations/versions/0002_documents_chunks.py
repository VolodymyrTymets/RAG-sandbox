"""Documents and chunks: the corpus tables, with the embedding column and its HNSW index.

Revision ID: 0002_documents_chunks
Revises: 0001_init

RAG-2.2. `documents` holds one row per Markdown file, `chunks` the pieces of a document with their embedding
(`vector(1024)`, the length of a bge-m3 vector), a `metadata` JSON object and an optional `parent_id` that points
at another chunk. The embedding index is HNSW on cosine distance (ADR-112).

This file is frozen like `0001_init`: it names every table, column and index itself and imports nothing from
`app`. The length 1024 is written out here and as `EMBEDDING_DIMENSION` in `app/models/embedding/chunk.py`; a unit test keeps
the two equal. Another embedding model needs a new revision and a re-embedding of every chunk.

Rollback: `alembic downgrade 0001_init` drops `chunks` and then `documents`, with their indexes and foreign keys.
The rows in them are gone for good, so the corpus has to be ingested again.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

revision: str = "0002_documents_chunks"
down_revision: str | None = "0001_init"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP_3 = postgresql.TIMESTAMP(precision=3)


def id_column() -> sa.Column[str]:
    return sa.Column("id", sa.Text(), nullable=False)


def deleted_column() -> sa.Column[bool]:
    return sa.Column(
        "deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False
    )


def metadata_column() -> sa.Column[dict[str, object]]:
    return sa.Column(
        "metadata",
        postgresql.JSONB(),
        server_default=sa.text("'{}'::jsonb"),
        nullable=False,
    )


def created_at_column() -> sa.Column[datetime]:
    return sa.Column(
        "created_at",
        TIMESTAMP_3,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "documents",
        id_column(),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=False),
        metadata_column(),
        deleted_column(),
        created_at_column(),
        sa.Column("updated_at", TIMESTAMP_3, nullable=True),
        sa.PrimaryKeyConstraint("id", name="documents_pkey"),
    )
    op.create_index(
        "documents_source_path_key", "documents", ["source_path"], unique=True
    )

    op.create_table(
        "chunks",
        id_column(),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("parent_id", sa.Text(), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(1024), nullable=False),
        metadata_column(),
        deleted_column(),
        created_at_column(),
        sa.PrimaryKeyConstraint("id", name="chunks_pkey"),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="chunks_document_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["chunks.id"],
            name="chunks_parent_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
    )
    op.create_index("chunks_document_id_idx", "chunks", ["document_id"])
    op.create_index("chunks_parent_id_idx", "chunks", ["parent_id"])
    op.create_index(
        "chunks_embedding_idx",
        "chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    # Reverse order of creation; a table's indexes and foreign keys go with it.
    op.drop_table("chunks")
    op.drop_table("documents")
