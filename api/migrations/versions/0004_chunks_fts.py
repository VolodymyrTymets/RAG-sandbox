"""Full-text search on chunks: a stored `tsvector` column and its GIN index.

Revision ID: 0004_chunks_fts
Revises: 0003_chat

RAG-6.1 (ADR-134). `chunks.content_tsv` is `to_tsvector('english', content)`, generated and stored by Postgres, so the
chunks already in the table are filled by this revision itself and need no new embedding. `chunks_content_tsv_idx` is a GIN
index over it, for the keyword leg of the hybrid search. The text-search configuration `english` is written out here and in
`app/models/embedding/chunk.py`; a unit test keeps the two equal.

This file is frozen like the earlier revisions: it names every column and index itself and imports nothing from `app`.

Rollback: `alembic downgrade 0003_chat` drops the index and the column. No row is removed; the column is recomputed from
`content` if the revision is applied again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_chunks_fts"
down_revision: str | None = "0003_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chunks",
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        "chunks_content_tsv_idx",
        "chunks",
        ["content_tsv"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    # The index first; dropping the column would drop it too, but the order mirrors the upgrade.
    op.drop_index("chunks_content_tsv_idx", table_name="chunks")
    op.drop_column("chunks", "content_tsv")
