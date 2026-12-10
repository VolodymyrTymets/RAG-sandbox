"""Table `chat_sessions`: one conversation of an account (RAG-2.3). Its turns are the rows of `chat_messages`.

Names are snake_case, unlike the older tables (`.claude/rules/api-conventions.md`, rule 5), so the timestamps are
declared here instead of taken from `TimestampMixin`, whose columns are `createdAt` and `updatedAt`.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, SoftDeleteMixin, utc_now

if TYPE_CHECKING:
    from app.models.chat.chat_message import ChatMessage


class ChatSession(IdMixin, SoftDeleteMixin, Base):
    __tablename__ = "chat_sessions"

    # The account that asked. Who may read a session is decided by the chat routes (4.4), not here.
    account_id: Mapped[str] = mapped_column(
        Text, ForeignKey("Account.id", ondelete="RESTRICT", onupdate="CASCADE")
    )
    title: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(precision=3), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(precision=3), default=utc_now, onupdate=utc_now
    )

    # Ordered by `seq`, not `created_at`: a question and its answer are saved in one transaction and share a timestamp
    # (ADR-113).
    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="session", order_by="ChatMessage.seq"
    )

    __table_args__ = (Index("chat_sessions_account_id_idx", "account_id"),)
