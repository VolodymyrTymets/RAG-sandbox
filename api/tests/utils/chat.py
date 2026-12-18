"""Fakes for the boundaries of the chat: the retriever, the model and the stored history. Tasks: RAG-4.2, RAG-4.4."""

import asyncio
from collections.abc import AsyncIterator, Sequence

from langchain_core.messages import AIMessageChunk, BaseMessage

from app.core.errors import NotFoundError
from app.services.chat.chat_history import StoredTurn
from app.services.chat.retrieval.chunks import RetrievedChunk

NEW_SESSION_ID = "chat-1"

CHUNK = RetrievedChunk("c1", "guards.md", ("Guards",), "Guards decide access.", 0.25)


class FakeRetriever:
    def __init__(
        self, chunks: list[RetrievedChunk], error: Exception | None = None
    ) -> None:
        self.chunks = chunks
        self.error = error
        self.calls: list[tuple[str, int]] = []

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        self.calls.append((question, k))
        if self.error is not None:
            raise self.error
        return self.chunks


class FakeHistory:
    """`ChatHistoryService` as the stream uses it: remembers what was stored; `error` makes storing fail."""

    def __init__(
        self, sessions: tuple[str, ...] = (), error: Exception | None = None
    ) -> None:
        self.sessions = sessions
        self.error = error
        self.live = True
        # (account_id, session_id, question, answer, chunk_ids) of each stored turn.
        self.turns: list[tuple[str, str | None, str, str, list[str]]] = []
        # The turns `recent_turns` hands out, and the `n` of each call.
        self.earlier: list[StoredTurn] = []
        self.recent_calls: list[int] = []

    async def is_live_account(self, account_id: str) -> bool:
        return self.live

    async def require_session(self, account_id: str, session_id: str) -> None:
        if session_id not in self.sessions:
            raise NotFoundError

    async def recent_turns(
        self, account_id: str, session_id: str, n: int
    ) -> list[StoredTurn]:
        self.recent_calls.append(n)
        return self.earlier[-n:] if n >= 1 else []

    async def record_turn(
        self,
        account_id: str,
        session_id: str | None,
        question: str,
        answer: str,
        chunk_ids: Sequence[str],
    ) -> str:
        if self.error is not None:
            raise self.error
        self.turns.append((account_id, session_id, question, answer, list(chunk_ids)))
        return session_id or NEW_SESSION_ID


class FakeModel:
    """Streams `pieces`, then raises `error` if given; `gate` holds the stream after the first piece."""

    def __init__(
        self,
        pieces: list[str],
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.pieces = pieces
        self.error = error
        self.gate = gate
        self.calls: list[list[BaseMessage]] = []
        self.closed = False
        # Set when the stream is closed, so a test waits on it with a limit instead of polling.
        self.closed_event = asyncio.Event()

    async def astream(self, input: list[BaseMessage]) -> AsyncIterator[AIMessageChunk]:
        self.calls.append(input)
        try:
            for index, piece in enumerate(self.pieces):
                yield AIMessageChunk(content=piece)
                if index == 0 and self.gate is not None:
                    await self.gate.wait()
            if self.error is not None:
                raise self.error
        finally:
            self.closed = True
            self.closed_event.set()
