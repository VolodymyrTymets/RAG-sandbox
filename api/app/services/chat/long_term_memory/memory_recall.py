"""Recall of a user's long-term memories before the query rewrite. Task: RAG-6.13 (ADR-151).

A memory is one short fact about a user in the store, under the namespace `("memories", account_id)`, so a search can only ever reach the caller's own.
`recall` finds the ones nearest to the user's question; they feed the query rewrite and nothing else, never the answering prompt (P3). Recalled text is
data from earlier chats, so it is cut to one line and to `MEMORY_TEXT_LIMIT` characters before it can reach a prompt.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import psycopg
from langgraph.store.base import BaseStore, Item
from psycopg_pool import PoolTimeout

from app.core.errors import ServiceUnavailableError
from app.core.health import DEPENDENCY_ERRORS
from app.core.memory_store import MEMORY_NAMESPACE

logger = logging.getLogger(__name__)

# The embedding model (Ollama) and the store (psycopg) are the two things a recall waits for.
STORE_ERRORS: tuple[type[Exception], ...] = (
    *DEPENDENCY_ERRORS,
    psycopg.Error,
    PoolTimeout,
)


@dataclass(frozen=True)
class Memory:
    """One remembered fact: the store's key, its text and when it was last written."""

    key: str
    text: str
    updated_at: datetime

    @staticmethod
    def texts(memories: Sequence[Memory]) -> list[str]:
        """The texts of `memories`, in order."""
        return [memory.text for memory in memories]

    @staticmethod
    def from_item(item: Item, text_limit: int) -> Memory | None:
        """The item as a memory (one line, cut to `text_limit`), or `None` when it holds no text: a row another writer made is not trusted to have the shape."""
        text = item.value.get("text")
        if not isinstance(text, str):
            return None
        one_line = " ".join(text.split())[:text_limit]
        if not one_line:
            return None
        return Memory(item.key, one_line, item.updated_at)


class MemoryRecalling(Protocol):
    """What the turn graph needs of the recall; tests pass a fake with the same method."""

    async def recall(self, account_id: str, query: str) -> list[Memory]: ...


class MemoryRecall:
    def __init__(self, store: BaseStore, limit: int, text_limit: int) -> None:
        self._store = store
        self._limit = limit
        self._text_limit = text_limit

    async def recall(self, account_id: str, query: str) -> list[Memory]:
        """The `limit` memories of this account nearest to `query`, nearest first; none when it has none.

        A store or an embedding model that does not answer is a `ServiceUnavailableError`, with no fallback to a turn without memories: the log names
        the class of the error and never the question or a memory (D8).
        """
        try:
            items = await self._store.asearch(
                (MEMORY_NAMESPACE, account_id), query=query, limit=self._limit
            )
        except STORE_ERRORS as error:
            logger.warning("the memory store does not answer: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        found = (Memory.from_item(item, self._text_limit) for item in items)
        return [memory for memory in found if memory is not None]
