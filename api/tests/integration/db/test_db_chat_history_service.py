"""ChatHistoryService on a real Postgres. Task: RAG-4.4 (ADR-124).

Each test has its own database (`unseeded_session_factory`), because the service commits and reads what is committed.
"""

import asyncio
import logging

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from utils.locks import lock_waiters

from app.config import get_settings
from app.core.db import utc_now
from app.core.errors import NotFoundError
from app.core.pagination import PageParams
from app.models import (
    Account,
    ChatMessage,
    ChatMessageRole,
    ChatMessageSource,
    ChatSession,
    Chunk,
    Document,
)
from app.services.chat.chat_history.chat_history_turns_service import (
    ChatHistoryTurnsService,
)
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_sources import SourceEntry

Factory = async_sessionmaker[AsyncSession]
ALL = PageParams(limit=100, offset=0, sort=None, search=None)
GUARDS = SourceEntry("guards.md", ("Guards",))
PIPES = SourceEntry("pipes.md", ("Pipes",))


async def add_account(factory: Factory, *, deleted: bool = False) -> str:
    async with factory() as session, session.begin():
        account = Account(last_login_at=utc_now(), deleted=deleted)
        session.add(account)
        await session.flush()
        return account.id


async def add_chunks(factory: Factory, entry: SourceEntry, count: int = 1) -> list[str]:
    async with factory() as session, session.begin():
        document = Document(
            source_path=entry.source_path, title="t", content_hash="0" * 64
        )
        session.add(document)
        await session.flush()
        chunks = [
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content="text",
                embedding=[1.0] * get_settings().vector_dimension,
                chunk_metadata={"headings": list(entry.headings)},
            )
            for index in range(count)
        ]
        session.add_all(chunks)
        await session.flush()
        return [chunk.id for chunk in chunks]


async def count_rows(factory: Factory, model: type) -> int:
    async with factory() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_a_first_turn_makes_a_chat_named_after_the_question(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)

    session_id = (
        await service.record_turn(owner, None, "q" * 100, "answer", [])
    ).session_id

    chats, total = await service.list_sessions(owner, ALL)
    assert total == 1
    assert (chats[0].id, chats[0].title) == (session_id, "q" * 80)


async def test_the_turns_come_back_oldest_first_with_their_sources(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    guard_chunks = await add_chunks(unseeded_session_factory, GUARDS, count=2)
    pipe_chunks = await add_chunks(unseeded_session_factory, PIPES)
    nearest_first = [guard_chunks[0], pipe_chunks[0], guard_chunks[1]]

    session_id = (
        await service.record_turn(owner, None, "q1", "a1", nearest_first)
    ).session_id
    again = (await service.record_turn(owner, session_id, "q2", "a2", [])).session_id

    messages, total = await service.list_messages(owner, session_id, ALL)
    assert (again, total) == (session_id, 4)
    assert [(m.role, m.content, m.sources) for m in messages] == [
        ("user", "q1", []),
        # Two chunks of one section are one source, at the place of the nearer one.
        ("assistant", "a1", [GUARDS, PIPES]),
        ("user", "q2", []),
        ("assistant", "a2", []),
    ]
    async with unseeded_session_factory() as session:
        rows = await session.execute(
            select(ChatMessageSource.chunk_id).order_by(ChatMessageSource.rank)
        )
        assert list(rows.scalars()) == nearest_first


async def test_the_sources_of_a_replaced_file_are_still_listed(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    chunk_ids = await add_chunks(unseeded_session_factory, GUARDS)
    session_id = (
        await service.record_turn(owner, None, "q", "a", chunk_ids)
    ).session_id
    async with unseeded_session_factory() as session, session.begin():
        for chunk in await session.scalars(select(Chunk)):
            chunk.deleted = True
        for document in await session.scalars(select(Document)):
            document.deleted = True

    messages, _total = await service.list_messages(owner, session_id, ALL)

    assert messages[1].sources == [GUARDS]


async def test_the_chats_are_the_account_s_own_most_recently_used_first(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    other = await add_account(unseeded_session_factory)
    first = (await service.record_turn(owner, None, "first", "a", [])).session_id
    second = (await service.record_turn(owner, None, "second", "a", [])).session_id
    await service.record_turn(other, None, "not yours", "a", [])
    await service.record_turn(owner, first, "back to the first", "a", [])

    chats, total = await service.list_sessions(owner, ALL)
    page, page_total = await service.list_sessions(
        owner, PageParams(limit=1, offset=1, sort=None, search=None)
    )
    oldest, _total = await service.list_sessions(
        owner, PageParams(limit=1, offset=0, sort="created_at", search=None)
    )

    assert ([chat.id for chat in chats], total) == ([first, second], 2)
    assert ([chat.id for chat in page], page_total) == ([second], 2)
    assert [chat.id for chat in oldest] == [first]


async def test_a_chat_of_another_account_or_a_deleted_one_is_not_found(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    other = await add_account(unseeded_session_factory)
    theirs = (await service.record_turn(other, None, "q", "a", [])).session_id
    removed = (await service.record_turn(owner, None, "q", "a", [])).session_id
    async with unseeded_session_factory() as session, session.begin():
        chat = await session.get_one(ChatSession, removed)
        chat.deleted = True
    before = await count_rows(unseeded_session_factory, ChatMessage)

    for session_id in (theirs, removed, "no-such-chat"):
        with pytest.raises(NotFoundError):
            await service.require_session(owner, session_id)
        with pytest.raises(NotFoundError):
            await service.list_messages(owner, session_id, ALL)
        with pytest.raises(NotFoundError):
            await service.record_turn(owner, session_id, "q", "a", [])

    assert await count_rows(unseeded_session_factory, ChatMessage) == before
    assert await service.list_sessions(owner, ALL) == ([], 0)


async def test_a_deleted_or_unknown_account_is_not_live(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    live = await add_account(unseeded_session_factory)
    gone = await add_account(unseeded_session_factory, deleted=True)

    assert await service.is_live_account(live) is True
    assert await service.is_live_account(gone) is False
    assert await service.is_live_account("no-such-account") is False


async def test_a_turn_that_cannot_be_stored_leaves_nothing_behind(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(IntegrityError):
        await service.record_turn(
            owner, None, "secret question", "secret answer", ["no-such-chunk"]
        )

    assert await count_rows(unseeded_session_factory, ChatSession) == 0
    assert await count_rows(unseeded_session_factory, ChatMessage) == 0
    assert "secret" not in caplog.text


async def test_two_turns_finishing_at_once_do_not_mix_their_messages(
    unseeded_session_factory: Factory,
) -> None:
    owner = await add_account(unseeded_session_factory)
    service = ChatHistoryTurnsService(unseeded_session_factory)
    session_id = (await service.record_turn(owner, None, "q0", "a0", [])).session_id
    engine: AsyncEngine = unseeded_session_factory.kw["bind"]
    question_stored = asyncio.Event()
    resume = asyncio.Event()

    class PausingSession(AsyncSession):
        """Stops between the insert of the question and the insert of the answer."""

        flushes = 0

        async def flush(self, objects: object = None) -> None:
            self.flushes += 1
            if self.flushes == 2:
                question_stored.set()
                await resume.wait()
            await super().flush()

    slow = ChatHistoryTurnsService(
        async_sessionmaker(engine, class_=PausingSession, expire_on_commit=False)
    )
    first = asyncio.create_task(slow.record_turn(owner, session_id, "q1", "a1", []))
    await asyncio.wait_for(question_stored.wait(), 10)
    second = asyncio.create_task(service.record_turn(owner, session_id, "q2", "a2", []))
    # Either the second turn waits for the first's row lock, or (without the lock) it finishes in between.
    for _ in range(500):
        if second.done() or await lock_waiters(engine) > 0:
            break
        await asyncio.sleep(0.02)
    resume.set()
    await asyncio.wait_for(asyncio.gather(first, second), 10)

    messages, _total = await service.list_messages(owner, session_id, ALL)
    assert [m.content for m in messages] == ["q0", "a0", "q1", "a1", "q2", "a2"]


async def test_the_last_turns_come_back_oldest_first_and_no_more_than_asked(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    chat = (await service.record_turn(owner, None, "q1", "a1", [])).session_id
    for number in (2, 3, 4):
        await service.record_turn(owner, chat, f"q{number}", f"a{number}", [])

    turns = await service.recent_turns(owner, chat, 3)

    assert turns == [
        StoredTurn("q2", "a2"),
        StoredTurn("q3", "a3"),
        StoredTurn("q4", "a4"),
    ]


async def test_a_chat_with_fewer_turns_than_asked_gives_all_of_them(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    chat = (await service.record_turn(owner, None, "q1", "a1", [])).session_id

    assert await service.recent_turns(owner, chat, 5) == [StoredTurn("q1", "a1")]


async def test_a_question_without_a_stored_answer_is_not_a_turn(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    chat = (await service.record_turn(owner, None, "q1", "a1", [])).session_id
    async with unseeded_session_factory() as session, session.begin():
        session.add(
            ChatMessage(session_id=chat, role=ChatMessageRole.USER, content="alone")
        )

    assert await service.recent_turns(owner, chat, 3) == [StoredTurn("q1", "a1")]


async def test_the_turns_of_another_account_s_chat_or_a_deleted_one_are_not_found(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    other = await add_account(unseeded_session_factory)
    theirs = (await service.record_turn(other, None, "q", "a", [])).session_id
    removed = (await service.record_turn(owner, None, "q", "a", [])).session_id
    async with unseeded_session_factory() as session, session.begin():
        chat = await session.get_one(ChatSession, removed)
        chat.deleted = True

    for session_id in (theirs, removed, "no-such-chat"):
        with pytest.raises(NotFoundError):
            await service.recent_turns(owner, session_id, 3)


async def test_asking_for_no_turns_reads_nothing(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)

    assert await service.recent_turns(owner, "no-such-chat", 0) == []


async def test_the_recorded_turn_names_the_seq_of_its_answer_and_nothing_else(
    unseeded_session_factory: Factory,
) -> None:
    # RAG-6.13: the turn event carries this `seq`, and the extractor finds the turn by it.
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)

    first = await service.record_turn(owner, None, "q1", "a1", [])
    second = await service.record_turn(owner, first.session_id, "q2", "a2", [])

    async with unseeded_session_factory() as session:
        stored = (
            await session.execute(
                select(ChatMessage.seq, ChatMessage.role, ChatMessage.content)
                .where(ChatMessage.session_id == first.session_id)
                .order_by(ChatMessage.seq)
            )
        ).all()
    answers = {content: seq for seq, role, content in stored if role == "assistant"}
    assert (first.answer_seq, second.answer_seq) == (answers["a1"], answers["a2"])
    assert first.answer_seq < second.answer_seq


async def test_read_turn_finds_the_turn_by_the_seq_record_turn_returned(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    first = await service.record_turn(owner, None, "q1", "a1", [])
    second = await service.record_turn(owner, first.session_id, "q2", "a2", [])

    turns = [
        await service.read_turn(owner, recorded.session_id, recorded.answer_seq)
        for recorded in (first, second)
    ]

    assert turns == [StoredTurn("q1", "a1"), StoredTurn("q2", "a2")]


async def test_read_turn_finds_nothing_for_another_account_a_deleted_account_chat_or_message(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    other = await add_account(unseeded_session_factory)
    live = await service.record_turn(owner, None, "q", "a", [])
    chat_gone = await service.record_turn(owner, None, "q", "a", [])
    message_gone = await service.record_turn(owner, None, "q", "a", [])
    async with unseeded_session_factory() as session, session.begin():
        (await session.get_one(ChatSession, chat_gone.session_id)).deleted = True
        reply = await session.scalar(
            select(ChatMessage).where(
                ChatMessage.session_id == message_gone.session_id,
                ChatMessage.seq == message_gone.answer_seq,
            )
        )
        assert reply is not None
        reply.deleted = True

    found = {
        "owner": await service.read_turn(owner, live.session_id, live.answer_seq),
        "another account": await service.read_turn(
            other, live.session_id, live.answer_seq
        ),
        "a seq that is the question's": await service.read_turn(
            owner, live.session_id, live.answer_seq - 1
        ),
        "a deleted chat": await service.read_turn(
            owner, chat_gone.session_id, chat_gone.answer_seq
        ),
        "a deleted message": await service.read_turn(
            owner, message_gone.session_id, message_gone.answer_seq
        ),
    }
    async with unseeded_session_factory() as session, session.begin():
        (await session.get_one(Account, owner)).deleted = True
    after_account = await service.read_turn(owner, live.session_id, live.answer_seq)

    assert found == {
        "owner": StoredTurn("q", "a"),
        "another account": None,
        "a seq that is the question's": None,
        "a deleted chat": None,
        "a deleted message": None,
    }
    assert after_account is None


async def test_read_turn_finds_nothing_when_only_the_question_was_deleted(
    unseeded_session_factory: Factory,
) -> None:
    service = ChatHistoryTurnsService(unseeded_session_factory)
    owner = await add_account(unseeded_session_factory)
    first = await service.record_turn(owner, None, "q1", "a1", [])
    second = await service.record_turn(owner, first.session_id, "q2", "a2", [])
    async with unseeded_session_factory() as session, session.begin():
        await session.execute(
            update(ChatMessage)
            .where(
                ChatMessage.session_id == second.session_id,
                ChatMessage.role == ChatMessageRole.USER,
                ChatMessage.content == "q2",
            )
            .values(deleted=True)
        )

    turn = await service.read_turn(owner, second.session_id, second.answer_seq)

    # Not the first turn's question paired with the second answer.
    assert turn is None
