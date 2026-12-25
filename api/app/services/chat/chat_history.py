"""Stored chats: save a finished turn and read chats back. Task: RAG-4.4 (ADR-124).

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
from typing import Protocol

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import utc_now
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.pagination import PageParams, apply_page
from app.models import (
    Account,
    ChatMessage,
    ChatMessageRole,
    ChatMessageSource,
    ChatSession,
    Chunk,
    Document,
)
from app.services.chat.chat_sources import SourceEntry, distinct_sources
from app.services.retrievals.chunks import headings_of

logger = logging.getLogger(__name__)

# How much of the first question names a chat in the list.
TITLE_LENGTH = 80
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


@dataclass(frozen=True)
class StoredTurn:
    """A question and the answer it got, as stored: what the query rewriting reads (RAG-6.4)."""

    question: str
    answer: str


class TurnReader(Protocol):
    """The two reads `ChatMemory` makes of the stored chats: `ChatHistoryService` has them, and so does the fake of the route tests."""

    async def count_turns(self, account_id: str, session_id: str) -> int: ...

    async def recent_turns(
        self, account_id: str, session_id: str, n: int
    ) -> list[StoredTurn]: ...


class ChatMemory:
    """What the conversation graph reads from the chat tables (RAG-6.12): the turns of one chat of one account.

    The route has already checked that the chat is the account's (`require_session`). It is the `TurnMemory` of `app/graph/state.py`.
    """

    def __init__(self, history: TurnReader, account_id: str, session_id: str) -> None:
        self._history = history
        self._account_id = account_id
        self._session_id = session_id

    async def count_turns(self) -> int:
        return await self._history.count_turns(self._account_id, self._session_id)

    async def recent_turns(self, n: int) -> list[StoredTurn]:
        return await self._history.recent_turns(self._account_id, self._session_id, n)


class ChatHistoryService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _database(self) -> AsyncIterator[AsyncSession]:
        # WHY: a session of its own per call, not the request's (`get_session`) as in `AccountService`. A request session
        # lives until the response ends, and `POST /chat/stream` ends only when the model has finished. The checks it
        # runs before the answer would open a transaction that holds a pooled connection all that time, so a few chats
        # could use up the pool. The two read routes do not need this; they share it so one service holds all history.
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
            await _require_session(session, account_id, session_id)

    async def record_turn(
        self,
        account_id: str,
        session_id: str | None,
        question: str,
        answer: str,
        chunk_ids: Sequence[str],
        new_session_id: str | None = None,
    ) -> str:
        """Store the question, the answer and its chunks (nearest first) in one transaction; return the chat's id.

        With no `session_id` a new chat is made, named after the question, with id `new_session_id` when the caller chose it first (RAG-6.12:
        the route needs the id before the turn starts, as the thread of the conversation graph) and a fresh one otherwise.
        """
        async with self._database() as session, session.begin():
            if session_id is None:
                chat = ChatSession(account_id=account_id, title=question[:TITLE_LENGTH])
                if new_session_id is not None:
                    chat.id = new_session_id
                session.add(chat)
                await session.flush()
                session_id = chat.id
            else:
                # First on purpose: the update locks the chat's row until the commit, so two turns finishing at once
                # cannot mix their `seq` numbers (question, question, answer, answer).
                touched = await session.scalar(
                    update(ChatSession)
                    .where(
                        ChatSession.id == session_id,
                        ChatSession.account_id == account_id,
                        ChatSession.deleted.is_(False),
                    )
                    .values(updated_at=utc_now())
                    .returning(ChatSession.id)
                )
                if touched is None:
                    raise NotFoundError
            # Flushed one by one: `seq` is assigned in insert order, and the question has to come first.
            session.add(
                ChatMessage(
                    session_id=session_id,
                    role=ChatMessageRole.USER,
                    content=question,
                )
            )
            await session.flush()
            reply = ChatMessage(
                session_id=session_id,
                role=ChatMessageRole.ASSISTANT,
                content=answer,
            )
            session.add(reply)
            await session.flush()
            session.add_all(
                ChatMessageSource(message_id=reply.id, chunk_id=chunk_id, rank=rank)
                for rank, chunk_id in enumerate(chunk_ids, start=1)
            )
        return session_id

    def memory(self, account_id: str, session_id: str) -> ChatMemory:
        """The reader the conversation graph rebuilds its state from, for one chat of this account."""
        return ChatMemory(self, account_id, session_id)

    async def count_turns(self, account_id: str, session_id: str) -> int:
        """How many complete turns a live chat of this account holds: its answers, since ADR-124 stores a question and its answer together.

        0 for a chat that does not exist (yet) or is not the account's: the caller has asked `require_session` first when that matters.
        """
        statement = (
            select(func.count())
            .select_from(ChatMessage)
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .where(
                ChatSession.id == session_id,
                ChatSession.account_id == account_id,
                ChatSession.deleted.is_(False),
                ChatMessage.role == ChatMessageRole.ASSISTANT,
                ChatMessage.deleted.is_(False),
            )
        )
        async with self._database() as session:
            return await session.scalar(statement) or 0

    async def recent_turns(
        self, account_id: str, session_id: str, n: int
    ) -> list[StoredTurn]:
        """The last `n` complete turns of a live chat of this account, oldest first; none for an `n` below 1, with no database call.

        A turn is a question and the answer stored right after it (ADR-124 writes both in one transaction), so a question without an
        answer is not a turn and is left out. Raises `NotFoundError` for a chat that is not the account's, as `list_messages` does.
        """
        if n < 1:
            return []
        # Two messages make a turn, so the last 2n rows hold the last n turns.
        statement = (
            select(ChatMessage.role, ChatMessage.content)
            .where(ChatMessage.session_id == session_id, ChatMessage.deleted.is_(False))
            .order_by(ChatMessage.seq.desc())
            .limit(2 * n)
        )
        async with self._database() as session:
            await _require_session(session, account_id, session_id)
            rows = list((await session.execute(statement)).all())
        turns: list[StoredTurn] = []
        question: str | None = None
        for role, content in reversed(rows):
            if role == ChatMessageRole.USER:
                question = content
            elif question is not None:
                turns.append(StoredTurn(question, content))
                question = None
        return turns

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
            total = await _count(session, statement)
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
            await _require_session(session, account_id, session_id)
            total = await _count(session, statement)
            messages = list(await session.scalars(page))
            sources = await _sources_of(session, [message.id for message in messages])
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


async def _count[*Ts](session: AsyncSession, statement: Select[*Ts]) -> int:
    total = await session.scalar(select(func.count()).select_from(statement.subquery()))
    return total or 0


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
