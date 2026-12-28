"""An in-memory memory store with word embeddings, and one that fails, for the memory tests. Task: RAG-6.13."""

from typing import Any

from langgraph.store.base import Item, SearchItem
from langgraph.store.memory import InMemoryStore

from app.core.memory_store import EMBEDDING_DIMENSIONS
from utils.word_embeddings import WordEmbeddings


def new_store() -> InMemoryStore:
    return InMemoryStore(
        index={
            "dims": EMBEDDING_DIMENSIONS,
            "embed": WordEmbeddings(),
            "fields": ["text"],
        }
    )


class FailingStore(InMemoryStore):
    """A store that raises `error` from every search, as one whose database or embedding model is down."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    async def asearch(
        self,
        namespace_prefix: tuple[str, ...],
        /,
        *,
        query: str | None = None,
        filter: dict[str, Any] | None = None,
        limit: int = 10,
        offset: int = 0,
        refresh_ttl: bool | None = None,
    ) -> list[SearchItem]:
        raise self._error

    async def aget(
        self,
        namespace: tuple[str, ...],
        key: str,
        *,
        refresh_ttl: bool | None = None,
    ) -> Item | None:
        raise self._error
