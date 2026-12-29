"""Stored chats: read them back. Task: RAG-4.4 (ADR-124).

The service owns a short session per call and commits itself. This departs from "services flush, routes commit": the chat
route streams for as long as the model generates, and a request session would hold a pooled connection that long, as in
`RetrievalService`.

A chat belongs to one account. A chat of another account is "not found", never "forbidden", so its existence is not told.
"""

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.pagination import PageParams, apply_page
from app.models import (
    Account,
    ChatMessage,
    ChatMessageSource,
    ChatSession,
    Chunk,
    Document,
)
from app.services.chat.chat_sources import SourceEntry, distinct_sources
from app.services.retrievals.chunks import headings_of

logger = logging.getLogger(__name__)

# As in `RetrievalService`: only a lost connection is "Postgres is down"; anything else is a bug and stays a 500.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


@dataclass(frozen=True)
class StoredMessage:
    id: str
    role: str
    content: str
    created_at: datetime
    # Empty for a question and for a "not found in the docs" answer.
    sources: list[SourceEntry]


class ChatHistoryService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _database(self) -> AsyncIterator[AsyncSession]:
        # WHY: a session of its own per call, not the request's (`get_session`) as in `AccountService`. A request session
        # lives until the response ends, and `POST /chat/stream` ends only when the model has finished. The checks it
        # runs before the answer would open a transaction that holds a pooled connection all that time, so a few chats
        # could use up the pool. The two read routes do not need this; they share it, as
        # `ChatHistoryTurnsService` does.
        try:
            async with self._session_factory() as session:
                yield session
        except _DATABASE_DOWN as error:
            # The class only: the text of a database error can carry a question or an answer (D8).
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error

    async def is_live_account(self, account_id: str) -> bool:
        """False for an unknown or soft-deleted account."""
        statement = select(Account.id).where(
            Account.id == account_id, Account.deleted.is_(False)
        )
        async with self._database() as session:
            return await session.scalar(statement) is not None

    async def require_session(self, account_id: str, session_id: str) -> None:
        """Raise `NotFoundError` unless `session_id` is a live chat of this account."""
        async with self._database() as session:
            await self._require_session(session, account_id, session_id)

    async def list_sessions(
        self, account_id: str, params: PageParams
    ) -> tuple[list[ChatSession], int]:
        """The account's live chats, most recently used first, and how many there are."""
        statement = select(ChatSession).where(
            ChatSession.account_id == account_id, ChatSession.deleted.is_(False)
        )
        page = apply_page(
            statement,
            params,
            {
                "created_at": ChatSession.created_at.expression,
                "updated_at": ChatSession.updated_at.expression,
            },
            [ChatSession.updated_at.desc(), ChatSession.id.asc()],
        )
        async with self._database() as session:
            total = await self._count(session, statement)
            return list(await session.scalars(page)), total

    async def list_messages(
        self, account_id: str, session_id: str, params: PageParams
    ) -> tuple[list[StoredMessage], int]:
        """The chat's messages, oldest first, each answer with its sources, and how many messages there are."""
        statement = select(ChatMessage).where(
            ChatMessage.session_id == session_id, ChatMessage.deleted.is_(False)
        )
        page = apply_page(statement, params, {}, [ChatMessage.seq.asc()])
        async with self._database() as session:
            await self._require_session(session, account_id, session_id)
            total = await self._count(session, statement)
            messages = list(await session.scalars(page))
            sources = await self._sources_of(
                session, [message.id for message in messages]
            )
        return [
            StoredMessage(
                id=message.id,
                role=message.role,
                content=message.content,
                created_at=message.created_at,
                sources=sources.get(message.id, []),
            )
            for message in messages
        ], total

    @staticmethod
    async def _require_session(
        session: AsyncSession, account_id: str, session_id: str
    ) -> None:
        statement = select(ChatSession.id).where(
            ChatSession.id == session_id,
            ChatSession.account_id == account_id,
            ChatSession.deleted.is_(False),
        )
        if await session.scalar(statement) is None:
            raise NotFoundError

    @staticmethod
    async def _count[*Ts](session: AsyncSession, statement: Select[*Ts]) -> int:
        total = await session.scalar(
            select(func.count()).select_from(statement.subquery())
        )
        return total or 0

    @staticmethod
    async def _sources_of(
        session: AsyncSession, message_ids: Sequence[str]
    ) -> dict[str, list[SourceEntry]]:
        # WHY: no `deleted` filter on chunks and documents, unlike every other query (RAG-4.4, ADR-124): a stored answer
        # records what it was built from, and re-ingesting a file soft-deletes the old chunks (ADR-121).
        statement = (
            select(
                ChatMessageSource.message_id,
                Document.source_path,
                Chunk.chunk_metadata,
            )
            .join(Chunk, ChatMessageSource.chunk_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(
                ChatMessageSource.message_id.in_(message_ids),
                ChatMessageSource.deleted.is_(False),
            )
            .order_by(ChatMessageSource.message_id, ChatMessageSource.rank)
        )
        entries: dict[str, list[SourceEntry]] = {}
        for row in await session.execute(statement):
            entries.setdefault(row.message_id, []).append(
                SourceEntry(row.source_path, headings_of(row.chunk_metadata))
            )
        return {
            message_id: distinct_sources(found) for message_id, found in entries.items()
        }
