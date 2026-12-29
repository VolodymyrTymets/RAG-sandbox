"""What the conversation graph reads from the stored chats. Task: RAG-6.12 (ADR-150)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class StoredTurn:
    """A question and the answer it got, as stored: what the query rewriting reads (RAG-6.4)."""

    question: str
    answer: str


class TurnReader(Protocol):
    """The two reads `ChatMemory` makes of the stored chats: `ChatHistoryTurnsService` has them, and so does the fake of the route tests."""

    async def count_turns(self, account_id: str, session_id: str) -> int: ...

    async def recent_turns(
        self, account_id: str, session_id: str, n: int
    ) -> list[StoredTurn]: ...


class ChatMemory:
    """What the conversation graph reads from the chat tables (RAG-6.12): the turns of one chat of one account.

    The route has already checked that the chat is the account's (`require_session`). It is the `TurnMemory` of `app/graph/state.py`.
    """

    def __init__(
        self, turn_reader: TurnReader, account_id: str, session_id: str
    ) -> None:
        self._turn_reader = turn_reader
        self._account_id = account_id
        self._session_id = session_id

    async def count_turns(self) -> int:
        return await self._turn_reader.count_turns(self._account_id, self._session_id)

    async def recent_turns(self, n: int) -> list[StoredTurn]:
        return await self._turn_reader.recent_turns(
            self._account_id, self._session_id, n
        )
