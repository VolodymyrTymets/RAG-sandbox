"""The baseline chat: retrieve chunks, then stream the model's answer. Task: RAG-4.2 (ADR-117).

Two steps on purpose. `retrieve` runs before the HTTP response starts, so a down dependency is a 503. `stream_answer`
runs inside the stream and needs no database, so nothing is held while the model generates.
"""

import logging
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from typing import Protocol

from langchain_core.messages import AIMessageChunk, BaseMessage

from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.prompt.chat import NOT_FOUND_TEXT
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import build_messages
from app.services.chat.chat_sources import SourceEntry, list_sources
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import (
    QueryRewriter,
    QueryRewriteUnavailable,
    QueryRewriting,
)

logger = logging.getLogger(__name__)


class Retriever(Protocol):
    async def search(self, question: str, k: int) -> list[RetrievedChunk]: ...


class ChatModel(Protocol):
    """What the service needs of `ChatOllama`; tests pass a fake with the same method."""

    def astream(self, input: list[BaseMessage]) -> AsyncIterator[AIMessageChunk]: ...


class ChatService:
    def __init__(
        self,
        retriever: Retriever,
        model: ChatModel,
        top_k: int,
        max_distance: float,
        query_rewriter: QueryRewriting | None = None,
        prompt_budget: PromptBudget | None = None,
    ) -> None:
        self._retriever = retriever
        self._model = model
        self._top_k = top_k
        self._max_distance = max_distance
        # Always there (RAG-6.4, ADR-139): with `CHAT_QUERY_REWRITE` off it has no model, gives the question back and asks for no history.
        self._query_rewriter: QueryRewriting = (
            query_rewriter if query_rewriter is not None else QueryRewriter(None, 0)
        )
        # RAG-6.12: only checks the answering prompt against `num_ctx`; it never changes it (P3, P2).
        self._prompt_budget = prompt_budget

    @property
    def history_turns(self) -> int:
        """How many earlier turns the rewrite reads; 0 while it is off, so the route reads no history for it."""
        return self._query_rewriter.history_turns

    async def standalone_question(
        self,
        question: str,
        turns: Sequence[StoredTurn],
        summary: str = "",
        memories: Sequence[str] = (),
    ) -> str:
        """The question to search with: a follow-up made standalone from the earlier turns and the user's memories, or `question` itself (RAG-6.4, ADR-139).

        Only the search reads it: the prompt, the stored turn and the trace keep the user's question. A rewriter that cannot answer is a 503,
        with no fallback to the raw question, which would make a measured run measure something else (P2).
        """
        try:
            return await self._query_rewriter.rewrite(
                question, turns, summary, memories
            )
        except QueryRewriteUnavailable as error:
            raise ServiceUnavailableError from error

    async def retrieve(self, question: str) -> list[RetrievedChunk]:
        """The chunks to answer from; none when even the nearest is farther than `max_distance` (ADR-123).

        Only the nearest one is judged: the chunks of an answered question are not trimmed, so the context stays the
        `top_k` of the baseline. The nearest is the smallest distance in the list, not the first chunk: in `vector` mode
        the two are the same chunk, but `hybrid` mode returns the chunks in fused order (ADR-134, refining ADR-123).
        """
        chunks = await self._retriever.search(question, self._top_k)
        if not chunks:
            return chunks
        nearest = min(chunk.distance for chunk in chunks)
        if nearest > self._max_distance:
            logger.info(
                "nothing relevant: the nearest chunk is at %.3f, the limit is %.3f",
                nearest,
                self._max_distance,
            )
            return []
        return chunks

    def sources(
        self, answer: str, chunks: Sequence[RetrievedChunk]
    ) -> list[SourceEntry]:
        """What the finished `answer` lists as its sources (ADR-122)."""
        return list_sources(answer, chunks)

    def prompt(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> list[BaseMessage]:
        """What the model is given for these chunks; a trace shows it (RAG-5.5)."""
        return build_messages(question, chunks)

    async def stream_answer(
        self, question: str, chunks: list[RetrievedChunk]
    ) -> AsyncGenerator[str]:
        """The answer in pieces, as the model produces them.

        With no chunk there is nothing to answer from, so the fixed "not found" text is the whole answer and the model is
        not called (non-negotiable P3). A dependency that is down raises `ServiceUnavailableError`;
        the log names the class of the error, never the question or the text.
        """
        if not chunks:
            yield NOT_FOUND_TEXT
            return
        messages = self.prompt(question, chunks)
        if self._prompt_budget is not None:
            self._prompt_budget.check_answer(messages)
        stream = self._model.astream(messages)
        answered = False
        try:
            async for piece in stream:
                # Ollama sends empty chunks (the last one carries only metadata); an empty token event helps nobody.
                if isinstance(piece.content, str) and piece.content:
                    answered = True
                    yield piece.content
            if not answered:
                # A model that says nothing must not end as an empty answer with `done` (P3: never a blank guess).
                yield NOT_FOUND_TEXT
        except DEPENDENCY_ERRORS as error:
            logger.warning("chat model is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        finally:
            # A client that disconnects cancels this generator; the model's own stream must be closed with it, now and not
            # whenever the garbage collector gets to it (ChatOllama returns an async generator).
            if isinstance(stream, AsyncGenerator):
                await stream.aclose()
