"""Chunk contexts: the text and embedding that contextual retrieval ranks instead of the chunk's own.

Revision ID: 0006_chunk_contexts
Revises: 0005_chunk_children

RAG-6.9 (ADR-146). `chunk_contexts` holds, for a row of `chunks`, a short context written by the local chat model, the text to index
(context, blank line, chunk text), its embedding and its full-text column with a GIN index. It is a table of its own, so the baseline's
`chunks` table, its indexes and its queries stay as they are. It has no vector index: the search over it is exact, as the one over
`chunks` is (ADR-143). One live row per chunk. `python -m app.cli --build-contextual-chunks` fills it.

This file is frozen like the earlier revisions: it names every column and index itself and imports nothing from `app`.

Rollback: `alembic downgrade 0005_chunk_children` drops the table. The rows are rebuilt by the command from `chunks` and the context cache.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

revision: str = "0006_chunk_contexts"
down_revision: str | None = "0005_chunk_children"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chunk_contexts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("deleted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("chunk_id", sa.Text(), nullable=False),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(1024), nullable=False),
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(precision=3),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name="chunk_contexts_chunk_id_fkey",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="chunk_contexts_pkey"),
    )
    op.create_index(
        "chunk_contexts_chunk_id_key",
        "chunk_contexts",
        ["chunk_id"],
        unique=True,
        postgresql_where=sa.text("NOT deleted"),
    )
    op.create_index(
        "chunk_contexts_content_tsv_idx",
        "chunk_contexts",
        ["content_tsv"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_table("chunk_contexts")
