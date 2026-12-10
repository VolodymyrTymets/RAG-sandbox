"""Tables `chat_messages` and `chat_message_sources` (RAG-2.3).

A message is one turn of a session: the question (`user`) or its answer (`assistant`). The chunks an answer was built
from are rows of `chat_message_sources`, with their rank; an answer with no sources ("not found in the docs", P3) has
none.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, SoftDeleteMixin

if TYPE_CHECKING:
    from app.models.chat.chat_session import ChatSession
    from app.models.embedding.chunk import Chunk


class ChatMessageRole(enum.StrEnum):
    # No `system`: the prompt is built per request and is not a stored message.
    USER = "user"
    ASSISTANT = "assistant"


# The CHECK is built from the enum so the two cannot drift. The column stays plain text: a SQLAlchemy `Enum` would
# refuse a bad value in Python, and the database has to be the one that refuses it (ADR-113).
ROLE_CHECK = "role IN ({})".format(
    ", ".join(f"'{role.value}'" for role in ChatMessageRole)
)


class ChatMessage(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chat_messages"

    # The order of the messages in a session. The database assigns it, so two writers or one transaction cannot tie
    # (`created_at` would: it is the transaction's start time).
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    session_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chat_sessions.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )

    session: Mapped[ChatSession] = relationship(back_populates="messages")
    sources: Mapped[list[ChatMessageSource]] = relationship(
        back_populates="message", order_by="ChatMessageSource.rank"
    )

    __table_args__ = (
        CheckConstraint(ROLE_CHECK, name="chat_messages_role_check"),
        Index("chat_messages_session_id_seq_idx", "session_id", "seq"),
    )


class ChatMessageSource(IdMixin, SoftDeleteMixin, Base):
    """One chunk an answer was built from; `rank` is its place among the answer's sources, 1 first."""

    __tablename__ = "chat_message_sources"

    message_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chat_messages.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    chunk_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chunks.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    rank: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )

    message: Mapped[ChatMessage] = relationship(back_populates="sources")
    chunk: Mapped[Chunk] = relationship()

    __table_args__ = (
        # A unique index, not a UniqueConstraint, like `documents_source_path_key`.
        Index(
            "chat_message_sources_message_id_chunk_id_key",
            "message_id",
            "chunk_id",
            unique=True,
        ),
        # One place per rank, so the order of the sources of an answer is never a tie.
        Index(
            "chat_message_sources_message_id_rank_key",
            "message_id",
            "rank",
            unique=True,
        ),
        Index("chat_message_sources_chunk_id_idx", "chunk_id"),
    )
