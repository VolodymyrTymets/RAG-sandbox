"""What a user may do with their own memories: read them all and delete one. Task: RAG-6.13 (ADR-151).

The namespace comes from the signed-in account and never from the request, so a key of another account is a key this account does not hold: a 404, the
same as a key that never existed. A delete is a hard delete, an exception to the soft-delete rule (P6) on purpose: the memory is a copy of what the user
said, and "delete" has to mean gone (ADR-151).
"""

import logging
from typing import Any

from langgraph.store.base import BaseStore
from sqlalchemy import ColumnElement, literal_column

from app.core.errors import (
    NotFoundError,
    ServiceUnavailableError,
    ValidationFailedError,
)
from app.core.memory_store import MEMORY_NAMESPACE
from app.core.pagination import PageParams, parse_sort
from app.services.chat.long_term_memory.memory_recall import STORE_ERRORS, Memory

logger = logging.getLogger(__name__)

# The one field a list can be sorted by. `parse_sort` only checks the names against it, so the column is never part of a query.
SORT_FIELDS: dict[str, ColumnElement[Any]] = {
    "updated_at": literal_column("updated_at")
}


class MemoryManager:
    def __init__(self, store: BaseStore, max_per_user: int, text_limit: int) -> None:
        self._store = store
        self._max_per_user = max_per_user
        self._text_limit = text_limit

    async def list_memories(
        self, account_id: str, params: PageParams
    ) -> tuple[list[Memory], int]:
        """One page of the account's memories, newest first unless `sort=updated_at` says otherwise, and how many it holds.

        `search` is not supported (a 422): the list is at most `MEMORY_MAX_PER_USER` rows and the page shows all of them. A store that does not answer is a
        `ServiceUnavailableError`; the log names the class only (D8).
        """
        if params.search is not None:
            raise ValidationFailedError(
                details=[
                    {
                        "in": "query",
                        "field": "search",
                        "message": "search is not supported for memories",
                        "type": "search_unsupported",
                    }
                ]
            )
        terms = parse_sort(params.sort, SORT_FIELDS)
        oldest_first = bool(terms) and terms[0].direction == "asc"
        try:
            items = await self._store.asearch(
                (MEMORY_NAMESPACE, account_id), limit=self._max_per_user
            )
        except STORE_ERRORS as error:
            logger.warning("the memory store does not answer: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        found = (Memory.from_item(item, self._text_limit) for item in items)
        # The key breaks a tie, so two pages of one list never show a memory twice.
        memories = sorted(
            (memory for memory in found if memory is not None),
            key=lambda memory: (memory.updated_at, memory.key),
            reverse=not oldest_first,
        )
        page = memories[params.offset : params.offset + params.limit]
        return page, len(memories)

    async def delete(self, account_id: str, key: str) -> None:
        """Remove the memory, or `NotFoundError` when this account holds no memory with that key."""
        namespace = (MEMORY_NAMESPACE, account_id)
        try:
            if await self._store.aget(namespace, key) is None:
                raise NotFoundError
            await self._store.adelete(namespace, key)
        except STORE_ERRORS as error:
            logger.warning("the memory store does not answer: %s", type(error).__name__)
            raise ServiceUnavailableError from error
