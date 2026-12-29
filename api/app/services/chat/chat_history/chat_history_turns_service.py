"""The turns of a chat: storing a finished one, and reading them back for the memory. Tasks: RAG-4.4 (ADR-124), RAG-6.12 (ADR-150).

It extends `ChatHistoryService` for its own short session per call, and so has its `require_session` too.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select, update

from app.core.db import utc_now
from app.core.errors import NotFoundError
from app.models import (
    Account,
    ChatMessage,
    ChatMessageRole,
    ChatMessageSource,
    ChatSession,
)
from app.services.chat.chat_history.chat_history_service import ChatHistoryService
from app.services.chat.chat_history.chat_memory import StoredTurn

# How much of the first question names a chat in the list.
TITLE_LENGTH = 80


@dataclass(frozen=True)
class RecordedTurn:
    """What `record_turn` stored: the chat's id and the `seq` of the answer message, which names the turn inside the chat (RAG-6.13)."""

    session_id: str
    answer_seq: int


class ChatHistoryTurnsService(ChatHistoryService):
    async def record_turn(
        self,
        account_id: str,
        session_id: str | None,
        question: str,
        answer: str,
        chunk_ids: Sequence[str],
        new_session_id: str | None = None,
    ) -> RecordedTurn:
        """Store the question, the answer and its chunks (nearest first) in one transaction; return the chat's id and the answer's `seq`.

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
            # The identity column is filled by the database; read it back, the flush does not return it.
            await session.refresh(reply, ["seq"])
            session.add_all(
                ChatMessageSource(message_id=reply.id, chunk_id=chunk_id, rank=rank)
                for rank, chunk_id in enumerate(chunk_ids, start=1)
            )
        return RecordedTurn(session_id, reply.seq)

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

    async def read_turn(
        self, account_id: str, session_id: str, seq: int
    ) -> StoredTurn | None:
        """The turn whose answer has this `seq`, or `None` when it is gone: a deleted account, chat or message, or a chat of another account (RAG-6.13).

        The memory extractor reads the turn of an event with this, so a turn the user has deleted is never read, and an event holds ids only. The question
        is the user message right before the answer.
        """
        answer_statement = (
            select(ChatMessage.content)
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .join(Account, ChatSession.account_id == Account.id)
            .where(
                ChatSession.id == session_id,
                ChatSession.account_id == account_id,
                ChatSession.deleted.is_(False),
                Account.deleted.is_(False),
                ChatMessage.seq == seq,
                ChatMessage.role == ChatMessageRole.ASSISTANT,
                ChatMessage.deleted.is_(False),
            )
        )
        # The message right before the answer, whatever it is: if it is not a live question the turn is gone, and an earlier question must not stand in for it.
        question_statement = (
            select(ChatMessage.role, ChatMessage.deleted, ChatMessage.content)
            .where(ChatMessage.session_id == session_id, ChatMessage.seq < seq)
            .order_by(ChatMessage.seq.desc())
            .limit(1)
        )
        async with self._database() as session:
            answer = await session.scalar(answer_statement)
            if answer is None:
                return None
            before = (await session.execute(question_statement)).first()
        if before is None or before.deleted or before.role != ChatMessageRole.USER:
            return None
        return StoredTurn(before.content, answer)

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
            await self._require_session(session, account_id, session_id)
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
