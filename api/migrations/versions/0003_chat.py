"""Chat: sessions, messages and the chunks each answer was built from.

Revision ID: 0003_chat
Revises: 0002_documents_chunks

RAG-2.3. `chat_sessions` is one conversation of an account. `chat_messages` holds its turns, ordered by `seq`, a
database identity column (a question and its answer are saved in one transaction, so `created_at` cannot order them).
`chat_message_sources` links an answer to the chunks it was built from, with a rank; an answer with no sources has no
rows there. `role` is plain text with a named CHECK (`user` or `assistant`), so no enum type is created (ADR-113).

This file is frozen like `0001_init` and `0002_documents_chunks`: it names every table, column, index and constraint
itself and imports nothing from `app`. The CHECK list is written out here and built from `ChatMessageRole` in
`app/models/chat/chat_message.py`; a unit test keeps the two equal.

Rollback: `alembic downgrade 0002_documents_chunks` drops `chat_message_sources`, `chat_messages` and `chat_sessions`,
with their indexes and foreign keys. Every stored conversation is gone for good. Accounts, documents and chunks are
untouched.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_chat"
down_revision: str | None = "0002_documents_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP_3 = postgresql.TIMESTAMP(precision=3)


def id_column() -> sa.Column[str]:
    return sa.Column("id", sa.Text(), nullable=False)


def deleted_column() -> sa.Column[bool]:
    return sa.Column(
        "deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False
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
        "chat_sessions",
        id_column(),
        sa.Column("account_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        deleted_column(),
        created_at_column(),
        sa.Column("updated_at", TIMESTAMP_3, nullable=True),
        sa.PrimaryKeyConstraint("id", name="chat_sessions_pkey"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["Account.id"],
            name="chat_sessions_account_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
    )
    op.create_index("chat_sessions_account_id_idx", "chat_sessions", ["account_id"])

    op.create_table(
        "chat_messages",
        id_column(),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        deleted_column(),
        created_at_column(),
        sa.PrimaryKeyConstraint("id", name="chat_messages_pkey"),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["chat_sessions.id"],
            name="chat_messages_session_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')", name="chat_messages_role_check"
        ),
    )
    op.create_index(
        "chat_messages_session_id_seq_idx", "chat_messages", ["session_id", "seq"]
    )

    op.create_table(
        "chat_message_sources",
        id_column(),
        sa.Column("message_id", sa.Text(), nullable=False),
        sa.Column("chunk_id", sa.Text(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        deleted_column(),
        created_at_column(),
        sa.PrimaryKeyConstraint("id", name="chat_message_sources_pkey"),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["chat_messages.id"],
            name="chat_message_sources_message_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name="chat_message_sources_chunk_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
    )
    op.create_index(
        "chat_message_sources_message_id_chunk_id_key",
        "chat_message_sources",
        ["message_id", "chunk_id"],
        unique=True,
    )
    op.create_index(
        "chat_message_sources_message_id_rank_key",
        "chat_message_sources",
        ["message_id", "rank"],
        unique=True,
    )
    op.create_index(
        "chat_message_sources_chunk_id_idx", "chat_message_sources", ["chunk_id"]
    )


def downgrade() -> None:
    # Reverse order of creation; a table's indexes and foreign keys go with it.
    op.drop_table("chat_message_sources")
    op.drop_table("chat_messages")
    op.drop_table("chat_sessions")
