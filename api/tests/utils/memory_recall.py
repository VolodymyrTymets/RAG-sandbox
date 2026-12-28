"""A recall of long-term memories with chosen results, for the turn graph and the chat route. Task: RAG-6.13."""

from datetime import UTC, datetime

from app.core.errors import ServiceUnavailableError
from app.services.chat.long_term_memory.memory_recall import Memory

WHEN = datetime(2026, 12, 28, tzinfo=UTC)


def memory_of(text: str, key: str = "k1") -> Memory:
    return Memory(key, text, WHEN)


class FakeMemoryRecall:
    """Gives `memories` for any account, or raises a 503 when `down`; keeps every call as `(account_id, query)`."""

    def __init__(
        self, memories: list[Memory] | None = None, *, down: bool = False
    ) -> None:
        self.memories = memories or []
        self.down = down
        self.calls: list[tuple[str, str]] = []

    async def recall(self, account_id: str, query: str) -> list[Memory]:
        self.calls.append((account_id, query))
        if self.down:
            raise ServiceUnavailableError
        return self.memories
