"""One lock per chat session, so two turns of a chat never run at once. Task: RAG-6.12 (ADR-150).

The conversation graph reads a chat's state, answers and writes it back: two turns of one chat that overlap would both read the same state and
the second write would drop the first turn. The second turn waits for the first (one process; the checkpointer does not lock a thread itself).
The lock is held from before `load` until the turn is stored or abandoned.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class ThreadLocks:
    def __init__(self) -> None:
        # Owned by the event loop of the app; nothing here is touched from another thread.
        self._locks: dict[str, asyncio.Lock] = {}
        self._waiting: dict[str, int] = {}

    @asynccontextmanager
    async def hold(self, thread_id: str) -> AsyncIterator[None]:
        """Waits for the lock of `thread_id` and holds it for the block; the entry is dropped when no turn holds or waits for it."""
        lock = self._locks.setdefault(thread_id, asyncio.Lock())
        self._waiting[thread_id] = self._waiting.get(thread_id, 0) + 1
        try:
            async with lock:
                yield
        finally:
            self._waiting[thread_id] -= 1
            if self._waiting[thread_id] == 0:
                del self._waiting[thread_id]
                del self._locks[thread_id]

    def waiting(self, thread_id: str) -> int:
        """How many turns hold or wait for the lock of `thread_id`."""
        return self._waiting.get(thread_id, 0)

    def held(self) -> int:
        """How many chats hold or wait for a lock now."""
        return len(self._locks)
