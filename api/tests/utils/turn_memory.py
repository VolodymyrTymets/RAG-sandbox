"""A `TurnMemory` over a list, for the conversation graph. Task: RAG-6.12."""

from app.services.chat.chat_history.chat_memory import StoredTurn


class FakeTurnMemory:
    """The stored turns of one chat. `turns` is what the chat tables hold; the calls are kept."""

    def __init__(self, turns: list[StoredTurn] | None = None) -> None:
        self.turns = turns or []
        self.count_calls = 0
        self.recent_calls: list[int] = []

    async def count_turns(self) -> int:
        self.count_calls += 1
        return len(self.turns)

    async def recent_turns(self, n: int) -> list[StoredTurn]:
        self.recent_calls.append(n)
        return self.turns[-n:]
