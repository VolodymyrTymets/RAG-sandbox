"""`ThreadLocks`: one turn at a time per chat, and no leftover entry. Task: RAG-6.12 (ADR-150)."""

import asyncio

import pytest

from app.graph.memory.summarize.utils.thread_locks import ThreadLocks


async def test_a_second_turn_of_the_same_chat_waits_for_the_first() -> None:
    locks = ThreadLocks()
    order: list[str] = []
    first_may_end = asyncio.Event()

    async def turn(name: str, wait: bool) -> None:
        async with locks.hold("chat-1"):
            order.append(f"{name} in")
            if wait:
                await first_may_end.wait()
            order.append(f"{name} out")

    first = asyncio.create_task(turn("first", True))
    await asyncio.sleep(0)
    second = asyncio.create_task(turn("second", False))
    await asyncio.sleep(0.01)
    assert order == ["first in"]

    first_may_end.set()
    await asyncio.gather(first, second)

    assert order == ["first in", "first out", "second in", "second out"]


async def test_two_chats_do_not_wait_for_each_other() -> None:
    locks = ThreadLocks()
    holder_may_end = asyncio.Event()
    entered = asyncio.Event()

    async def hold_a() -> None:
        async with locks.hold("a"):
            entered.set()
            await holder_may_end.wait()

    holder = asyncio.create_task(hold_a())
    await entered.wait()

    async with asyncio.timeout(1), locks.hold("b"):
        held = locks.held()

    holder_may_end.set()
    await holder
    assert held == 2


async def test_no_entry_is_left_when_the_turns_are_over() -> None:
    locks = ThreadLocks()

    async with locks.hold("chat-1"):
        assert locks.held() == 1

    assert locks.held() == 0


async def test_the_lock_is_free_again_when_the_turn_fails() -> None:
    locks = ThreadLocks()

    with pytest.raises(RuntimeError):
        async with locks.hold("chat-1"):
            raise RuntimeError

    async with asyncio.timeout(1), locks.hold("chat-1"):
        pass
    assert locks.held() == 0


async def test_a_turn_that_is_cancelled_while_waiting_leaves_no_entry() -> None:
    locks = ThreadLocks()
    holder_may_end = asyncio.Event()
    entered = asyncio.Event()

    async def first() -> None:
        async with locks.hold("chat-1"):
            entered.set()
            await holder_may_end.wait()

    async def second() -> None:
        async with locks.hold("chat-1"):
            pass

    holder = asyncio.create_task(first())
    await entered.wait()
    waiter = asyncio.create_task(second())
    await asyncio.sleep(0.01)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    holder_may_end.set()
    await holder
    assert locks.held() == 0
