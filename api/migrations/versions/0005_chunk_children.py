"""Child chunks: the small pieces of a chunk that small-to-big retrieval matches.

Revision ID: 0005_chunk_children
Revises: 0004_chunks_fts

RAG-6.8 (ADR-145). `chunk_children` holds pieces cut from a row of `chunks` (`parent_id`), each with its own embedding. It is a
table of its own, so the baseline's `chunks` table, its indexes and its queries stay as they are. It has no vector index: the
child search is exact, as the search over `chunks` is (ADR-143). `python -m app.cli --build-child-chunks` fills it.

This file is frozen like the earlier revisions: it names every column and index itself and imports nothing from `app`.

Rollback: `alembic downgrade 0004_chunks_fts` drops the table. The children are recomputed from `chunks` by the command.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

revision: str = "0005_chunk_children"
down_revision: str | None = "0004_chunks_fts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chunk_children",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("deleted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("parent_id", sa.Text(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(1024), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(precision=3),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["chunks.id"],
            name="chunk_children_parent_id_fkey",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="chunk_children_pkey"),
    )
    op.create_index("chunk_children_parent_id_idx", "chunk_children", ["parent_id"])


def downgrade() -> None:
    op.drop_table("chunk_children")
