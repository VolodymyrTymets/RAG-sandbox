"""`MemoryManager` over an in-memory store: what only a unit can reach, a store that is down. Task: RAG-6.13 (ADR-151)."""

import logging

import httpx
import pytest
from utils.memory_store import FailingStore

from app.core.errors import ServiceUnavailableError
from app.core.pagination import PageParams
from app.services.chat.long_term_memory.memory_manager import MemoryManager

ALL = PageParams(limit=100, offset=0, sort=None, search=None)


async def test_a_store_that_is_down_is_a_503_on_the_list_and_logs_only_the_class(
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = MemoryManager(
        FailingStore(httpx.ConnectError("10.0.0.1 refused")), 100, 300
    )
    caplog.set_level(logging.WARNING)

    with pytest.raises(ServiceUnavailableError):
        await manager.list_memories("acct", ALL)

    assert "ConnectError" in caplog.text
    assert "10.0.0.1" not in caplog.text


async def test_a_store_that_is_down_is_a_503_on_the_delete() -> None:
    manager = MemoryManager(FailingStore(httpx.ConnectError("refused")), 100, 300)

    with pytest.raises(ServiceUnavailableError):
        await manager.delete("acct", "k")
