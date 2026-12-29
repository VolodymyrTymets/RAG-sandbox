"""`get_memory_recall` hands out a recall only while the query rewrite is on, the one reader of a memory. Task: RAG-6.13 (ADR-151)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request

from app.config import Settings
from app.dependencies import get_memory_recall
from app.services.chat.long_term_memory.memory_recall import MemoryRecall


def request_with_store() -> Request:
    state = SimpleNamespace(memory_store=object())
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_with_the_rewrite_off_there_is_no_recall_so_no_embedding_and_no_store_read() -> (
    None
):
    settings = Settings(chat_query_rewrite=False)

    assert get_memory_recall(request_with_store(), settings) is None


def test_with_the_rewrite_on_there_is_a_recall() -> None:
    settings = Settings(chat_query_rewrite=True)

    recall = get_memory_recall(request_with_store(), settings)

    assert isinstance(recall, MemoryRecall)
