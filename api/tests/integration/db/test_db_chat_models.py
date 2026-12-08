"""Chat sessions, messages and their sources on a real Postgres, built by the migrations (RAG-2.3).

The test database comes from `alembic upgrade head`, so this also proves that revision 0003 builds what the models read.
Everything a test writes is undone when it ends (`db_session`).
"""

from collections.abc import Callable
from dataclasses import dataclass

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.core.db import Base, utc_now
from app.models import (
    Account,
    ChatMessage,
    ChatMessageRole,
    ChatMessageSource,
    ChatSession,
    Chunk,
    Document,
)

DIMENSION = get_settings().vector_dimension


@dataclass
class Seeded:
    """What a chat turn points at: an account, its session and a message, and one chunk of one document."""

    account: Account
    session: ChatSession
    message: ChatMessage
    document: Document
    chunk: Chunk


def new_chunk(document: Document, index: int) -> Chunk:
    embedding = [0.0] * DIMENSION
    embedding[index] = 1.0
    return Chunk(
        document_id=document.id,
        chunk_index=index,
        content=f"chunk {index}",
        embedding=embedding,
    )


@pytest.fixture
async def seeded(db_session: AsyncSession) -> Seeded:
    account = Account(last_login_at=utc_now())
    db_session.add(account)
    await db_session.flush()
    session = ChatSession(account_id=account.id, title="Caching")
    document = Document(source_path="techniques/caching.md", content_hash="0" * 64)
    db_session.add_all([session, document])
    await db_session.flush()
    message = ChatMessage(
        session_id=session.id, role=ChatMessageRole.ASSISTANT, content="Use a cache."
    )
    chunk = new_chunk(document, 0)
    db_session.add_all([message, chunk])
    await db_session.flush()
    return Seeded(account, session, message, document, chunk)


async def read_message(session: AsyncSession, message_id: str) -> ChatMessage:
    """The message as the database holds it, with its sources loaded (an async session cannot lazy-load)."""
    session.expire_all()
    return (
        await session.scalars(
            select(ChatMessage)
            .where(ChatMessage.id == message_id)
            .options(selectinload(ChatMessage.sources))
        )
    ).one()


async def test_a_message_stores_the_chunks_of_its_answer_in_rank_order(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    second = new_chunk(seeded.document, 1)
    db_session.add(second)
    await db_session.flush()
    # Written out of order on purpose: the rank decides, not the insertion.
    db_session.add_all(
        [
            ChatMessageSource(message_id=seeded.message.id, chunk_id=second.id, rank=2),
            ChatMessageSource(
                message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=1
            ),
        ]
    )
    await db_session.flush()
    expected = [seeded.chunk.id, second.id]

    message = await read_message(db_session, seeded.message.id)

    assert [source.chunk_id for source in message.sources] == expected
    assert [source.rank for source in message.sources] == [1, 2]


async def test_an_answer_without_sources_is_valid(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    # The "not found in the docs" answer (P3) has nothing to cite.
    message = await read_message(db_session, seeded.message.id)

    assert message.role == "assistant"
    assert message.sources == []


async def test_messages_saved_in_one_transaction_are_read_back_in_the_order_they_were_written(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    roles = [ChatMessageRole.USER, ChatMessageRole.ASSISTANT] * 5
    turn = [
        ChatMessage(session_id=seeded.session.id, role=role, content=f"turn {index}")
        for index, role in enumerate(roles)
    ]
    db_session.add_all(turn)
    await db_session.flush()
    # Rewriting the first row puts its new version last in the table, so the physical order no longer matches `seq`.
    # The index on (session_id, seq) would hand the rows back in `seq` order by itself, so it is switched off: only the
    # ORDER BY on the relationship can restore the order from a table scan.
    await db_session.execute(text("SET LOCAL enable_indexscan = off"))
    await db_session.execute(text("SET LOCAL enable_bitmapscan = off"))
    await db_session.execute(
        update(ChatMessage)
        .where(ChatMessage.id == seeded.message.id)
        .values(content="Use a cache.")
    )
    session_id = seeded.session.id
    db_session.expire_all()

    session = (
        await db_session.scalars(
            select(ChatSession)
            .where(ChatSession.id == session_id)
            .options(selectinload(ChatSession.messages))
        )
    ).one()

    # The seeded answer was written first. The ten turns share one transaction timestamp, so only `seq` orders them.
    assert [message.content for message in session.messages] == [
        "Use a cache.",
        *(f"turn {index}" for index in range(len(roles))),
    ]


async def test_a_soft_deleted_chunk_keeps_its_source_row(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    db_session.add(
        ChatMessageSource(
            message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=1
        )
    )
    await db_session.flush()
    seeded.chunk.deleted = True
    await db_session.flush()
    # An async session cannot reload an expired attribute on access, so the id is read first.
    chunk_id = seeded.chunk.id

    message = await read_message(db_session, seeded.message.id)

    assert [source.chunk_id for source in message.sources] == [chunk_id]


@pytest.mark.parametrize(
    ("make", "constraint"),
    [
        (lambda s: ChatSession(account_id="missing"), "chat_sessions_account_id_fkey"),
        (
            lambda s: ChatMessage(session_id="missing", role="user", content="q"),
            "chat_messages_session_id_fkey",
        ),
        (
            lambda s: ChatMessageSource(
                message_id="missing", chunk_id=s.chunk.id, rank=1
            ),
            "chat_message_sources_message_id_fkey",
        ),
        (
            lambda s: ChatMessageSource(
                message_id=s.message.id, chunk_id="missing", rank=1
            ),
            "chat_message_sources_chunk_id_fkey",
        ),
    ],
    ids=["session-account", "message-session", "source-message", "source-chunk"],
)
async def test_postgres_refuses_a_row_that_points_at_nothing(
    db_session: AsyncSession,
    seeded: Seeded,
    make: Callable[[Seeded], Base],
    constraint: str,
) -> None:
    db_session.add(make(seeded))

    with pytest.raises(IntegrityError, match=constraint):
        await db_session.flush()


async def test_postgres_refuses_a_role_other_than_user_or_assistant(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    # Raw SQL, so the refusal is the database's own: the column is plain text on the Python side.
    with pytest.raises(IntegrityError, match="chat_messages_role_check"):
        await db_session.execute(
            text(
                "INSERT INTO chat_messages (id, session_id, role, content) "
                "VALUES ('system-turn', :session_id, 'system', 'x')"
            ),
            {"session_id": seeded.session.id},
        )


async def test_postgres_refuses_the_same_chunk_twice_in_one_answer(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    db_session.add_all(
        [
            ChatMessageSource(
                message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=1
            ),
            ChatMessageSource(
                message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=2
            ),
        ]
    )

    with pytest.raises(
        IntegrityError, match="chat_message_sources_message_id_chunk_id_key"
    ):
        await db_session.flush()


async def test_postgres_refuses_two_sources_with_the_same_rank_in_one_answer(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    other = new_chunk(seeded.document, 1)
    db_session.add(other)
    await db_session.flush()
    db_session.add_all(
        [
            ChatMessageSource(
                message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=1
            ),
            ChatMessageSource(message_id=seeded.message.id, chunk_id=other.id, rank=1),
        ]
    )

    with pytest.raises(
        IntegrityError, match="chat_message_sources_message_id_rank_key"
    ):
        await db_session.flush()


async def test_postgres_refuses_to_delete_a_chunk_an_answer_cites(
    db_session: AsyncSession, seeded: Seeded
) -> None:
    db_session.add(
        ChatMessageSource(
            message_id=seeded.message.id, chunk_id=seeded.chunk.id, rank=1
        )
    )
    await db_session.flush()

    with pytest.raises(IntegrityError, match="chat_message_sources_chunk_id_fkey"):
        await db_session.execute(delete(Chunk).where(Chunk.id == seeded.chunk.id))
