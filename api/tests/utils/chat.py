"""Fakes for the two boundaries of the chat: the retriever (database and embeddings) and the model. Task: RAG-4.2."""

import asyncio
from collections.abc import AsyncIterator

from langchain_core.messages import AIMessageChunk, BaseMessage

from app.services.chat.retrieval import RetrievedChunk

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
