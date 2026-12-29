"""Two accounts on a real store: the manager and the recall reach only their own memories, and a delete leaves no vector behind. Task: RAG-6.13 (ADR-151)."""

import uuid
from collections.abc import AsyncIterator

import pytest
from langgraph.store.postgres.aio import AsyncPostgresStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.word_embeddings import WordEmbeddings

from app.config import Settings
from app.core.checkpointer import create_checkpoint_pool, open_checkpointer
from app.core.errors import NotFoundError
from app.core.memory_store import MEMORY_NAMESPACE, memory_index
from app.core.pagination import PageParams
from app.services.chat.long_term_memory.memory_manager import MemoryManager
from app.services.chat.long_term_memory.memory_recall import MemoryRecall

pytestmark = pytest.mark.db

ALL = PageParams(limit=100, offset=0, sort=None, search=None)


@pytest.fixture
async def store(module_database_url: str) -> AsyncIterator[AsyncPostgresStore]:
    settings = Settings(database_url=module_database_url, app_env="test")
    pool = create_checkpoint_pool(settings)
    assert pool is not None
    await open_checkpointer(pool)
    index = memory_index(settings) | {"embed": WordEmbeddings()}
    try:
        yield AsyncPostgresStore(pool, index=index)
    finally:
        await pool.close()


async def test_each_account_lists_recalls_and_deletes_only_its_own(
    store: AsyncPostgresStore,
) -> None:
    mine, theirs = uuid.uuid4().hex, uuid.uuid4().hex
    await store.aput((MEMORY_NAMESPACE, mine), "m1", {"text": "The user uses Prisma."})
    await store.aput(
        (MEMORY_NAMESPACE, theirs), "t1", {"text": "The user uses Prisma."}
    )
    manager = MemoryManager(store, 100, 300)
    recall = MemoryRecall(store, 5, 300)

    listed, total = await manager.list_memories(mine, ALL)
    recalled = await recall.recall(mine, "Which ORM does the user use, Prisma?")
    with pytest.raises(NotFoundError):
        await manager.delete(mine, "t1")

    assert ([m.key for m in listed], total) == (["m1"], 1)
    assert [m.key for m in recalled] == ["m1"]
    assert await store.aget((MEMORY_NAMESPACE, theirs), "t1") is not None


async def test_a_deleted_memory_is_neither_listed_nor_recalled_and_leaves_no_vector(
    store: AsyncPostgresStore, db_engine: AsyncEngine
) -> None:
    account = uuid.uuid4().hex
    await store.aput(
        (MEMORY_NAMESPACE, account), "gone", {"text": "The user uses Prisma."}
    )
    await store.aput(
        (MEMORY_NAMESPACE, account), "kept", {"text": "The user uses Jest."}
    )
    manager = MemoryManager(store, 100, 300)

    await manager.delete(account, "gone")

    listed, _total = await manager.list_memories(account, ALL)
    recalled = await MemoryRecall(store, 5, 300).recall(account, "Prisma")
    async with db_engine.connect() as connection:
        vectors = (
            (
                await connection.execute(
                    text("SELECT key FROM store_vectors WHERE prefix LIKE :prefix"),
                    {"prefix": f"{MEMORY_NAMESPACE}.{account}%"},
                )
            )
            .scalars()
            .all()
        )
    assert ([m.key for m in listed], [m.key for m in recalled], sorted(vectors)) == (
        ["kept"],
        ["kept"],
        ["kept"],
    )
