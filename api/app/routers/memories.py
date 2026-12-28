"""/memories: the caller's long-term memories, to read and delete. Task: RAG-6.13 (ADR-151).

The memories are written only by the `memory` service from finished turns; this route can read and remove them and nothing else. Both routes take the
namespace from the access token, so no request can name another account's.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.core.errors import ErrorResponse
from app.core.pagination import Page, PageParams, page_params
from app.core.security import TokenClaims
from app.dependencies import get_memory_manager, live_account
from app.schemas.chat.memories import MemoryItem
from app.services.chat.long_term_memory.memory_manager import MemoryManager

router = APIRouter(prefix="/memories", tags=["memories"])

# No NUL: Postgres text cannot hold one, so it would reach the store as a `DataError` and look like a store that is down.
MemoryKey = Annotated[str, Path(min_length=1, max_length=100, pattern=r"^[^\x00]*$")]

_ERRORS: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "No valid access token"},
    503: {"model": ErrorResponse, "description": "The memory store is down"},
}


@router.get("", response_model=Page[MemoryItem], responses=_ERRORS)
async def list_memories(
    # Listed before the paging so that a bad token is a 401 before the query string is judged.
    claims: Annotated[TokenClaims, Depends(live_account)],
    params: Annotated[PageParams, Depends(page_params)],
    manager: Annotated[MemoryManager, Depends(get_memory_manager)],
) -> Page[MemoryItem]:
    """The caller's memories, newest first. Sort field: `updated_at`; `search` is not supported."""
    memories, total = await manager.list_memories(claims.account_id, params)
    return Page(
        items=[
            MemoryItem(key=memory.key, text=memory.text, updated_at=memory.updated_at)
            for memory in memories
        ],
        total=total,
    )


@router.delete(
    "/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **_ERRORS,
        404: {"model": ErrorResponse, "description": "The caller holds no such memory"},
    },
)
async def delete_memory(
    key: MemoryKey,
    claims: Annotated[TokenClaims, Depends(live_account)],
    manager: Annotated[MemoryManager, Depends(get_memory_manager)],
) -> None:
    """Delete one of the caller's memories for good; it is not recalled again."""
    await manager.delete(claims.account_id, key)
