"""The steps of the chat turn and the rules that join them. Task: RAG-6.10 (ADR-148).

`recall` (RAG-6.13), `rewrite` (RAG-6.4) then `retrieve` and `grade` (the corrective loop), `reformulate` when the grader rejects a search, then `generate` or `not_found`.
Only `generate` and `not_found` write to the stream, so the grader's and the reformulator's model calls never reach the client.

With `CHAT_CORRECTIVE` off the grader accepts every search and allows no retry, so a turn is `rewrite`, `retrieve`, `grade`, `generate`: the chat as it was.
A step that cannot reach a model raises `ServiceUnavailableError`, with no fallback to an ungraded answer or to the old query (P2).
"""

import asyncio
import logging
import time
from contextlib import aclosing
from typing import Literal

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from app.core.errors import ServiceUnavailableError
from app.graph.state import ChunksEvent, RAGState, TokenEvent, TurnContext
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.retrievals.corrective.chunk_grader import ChunkGradeUnavailable
from app.services.retrievals.corrective.query_reformulator import (
    QueryReformulationUnavailable,
)

logger = logging.getLogger(__name__)


class RagNodes:
    @staticmethod
    async def recall(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        """The user's long-term memories near the question (RAG-6.13), for the rewrite to read; none for a caller with no account."""
        context = runtime.context
        if (
            context.memory_recall is None
            or context.account_id is None
            or context.stop.is_set()
        ):
            return {"memories": []}
        started = time.perf_counter()
        memories = await context.memory_recall.recall(
            context.account_id, state["question"]
        )
        if memories:
            context.observer.recalled(memories, time.perf_counter() - started)
        return {"memories": memories}

    @staticmethod
    async def rewrite(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        """The question made standalone from the earlier turns (6.4), or itself; sets up the loop."""
        context = runtime.context
        standalone = await context.chat.standalone_question(
            state["question"],
            state.get("history", []),
            state.get("summary", ""),
            Memory.texts(state.get("memories", [])),
        )
        return {
            "standalone": standalone,
            "search_query": standalone,
            "tried": [standalone],
            "attempts": 0,
            "max_retries": context.chunk_grader.max_retries,
            "repeat": False,
        }

    @staticmethod
    async def retrieve(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        context = runtime.context
        if context.stop.is_set():
            return {"chunks": [], "abandoned": True}
        if state["attempts"] == 0:
            context.observer.searching()
        chunks = await context.chat.retrieve(state["search_query"])
        return {"chunks": chunks, "attempts": state["attempts"] + 1}

    @staticmethod
    async def grade(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        if runtime.context.stop.is_set():
            return {"accepted": False, "abandoned": True}
        try:
            accepted = await runtime.context.chunk_grader.grade(
                state["standalone"], state["chunks"]
            )
        except ChunkGradeUnavailable as error:
            raise ServiceUnavailableError from error
        return {"accepted": accepted}

    @staticmethod
    async def reformulate(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        if runtime.context.stop.is_set():
            return {"abandoned": True, "repeat": True}
        try:
            query = await runtime.context.query_reformulator.reformulate(
                state["standalone"], state["tried"]
            )
        except QueryReformulationUnavailable as error:
            raise ServiceUnavailableError from error
        # A repeat is not an error: it ends the loop as exhausted, since the same search would find the same chunks.
        seen = {tried.casefold() for tried in state["tried"]}
        return {
            "search_query": query,
            "tried": [*state["tried"], query],
            "repeat": query.casefold() in seen,
        }

    @staticmethod
    async def generate(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        """Streams the answer through `ChatService.stream_answer`, so its safeguards (empty pieces, a silent model, a lost model) stay as they were."""
        context = runtime.context
        write = get_stream_writer()
        chunks = state["chunks"]
        context.observer.retrieved(chunks, state["attempts"])
        write(ChunksEvent(chunks, state["attempts"]))
        if chunks:
            context.observer.generating(state["question"], chunks)
        answer: list[str] = []
        async with aclosing(
            context.chat.stream_answer(state["question"], chunks)
        ) as pieces:
            # A client that left: closing the graph stream does not stop this step (R0), so the route sets `stop`. Each piece is raced
            # against it, because a model that is slow between two pieces would otherwise keep Ollama generating until the next one.
            stopped = asyncio.ensure_future(context.stop.wait())
            try:
                while True:
                    upcoming = asyncio.ensure_future(anext(pieces, None))
                    try:
                        await asyncio.wait(
                            {upcoming, stopped}, return_when=asyncio.FIRST_COMPLETED
                        )
                        # Stop wins a tie: a piece that arrived with it is for a client that is gone.
                        if stopped.done():
                            logger.info(
                                "the turn was abandoned: the answer is not finished"
                            )
                            break
                    finally:
                        if not upcoming.done():
                            # Waited for, not only asked: `aclosing` closes `pieces` next, and a generator that a task is still running cannot be closed.
                            upcoming.cancel()
                            await asyncio.wait({upcoming})
                        elif not upcoming.cancelled():
                            # A piece that failed as the client left: read, so asyncio does not report it as never retrieved.
                            upcoming.exception()
                    text = upcoming.result()
                    if text is None:
                        break
                    answer.append(text)
                    write(TokenEvent(text))
            finally:
                stopped.cancel()
        # An abandoned turn is not remembered, whatever it had said so far (RAG-6.12).
        return {"answer": "".join(answer), "abandoned": context.stop.is_set()}

    @staticmethod
    async def not_found(state: RAGState, runtime: Runtime[TurnContext]) -> RAGState:
        """The fixed "not found in the docs" answer (P3): no chunk is given, and the chat model is not called."""
        context = runtime.context
        write = get_stream_writer()
        context.observer.retrieved([], state["attempts"])
        write(ChunksEvent([], state["attempts"]))
        write(TokenEvent(NOT_FOUND_TEXT))
        return {"chunks": [], "answer": NOT_FOUND_TEXT}

    @staticmethod
    def after_grade(state: RAGState) -> Literal["generate", "reformulate", "not_found"]:
        """A search the grader accepts is answered from. A rejected one is redone while retries are left, else the answer is "not found"."""
        if state.get("abandoned"):
            return "not_found"
        if state["accepted"]:
            return "generate"
        if state["attempts"] <= state["max_retries"]:
            return "reformulate"
        return "not_found"

    @staticmethod
    def after_reformulate(state: RAGState) -> Literal["retrieve", "not_found"]:
        return "not_found" if state["repeat"] else "retrieve"
