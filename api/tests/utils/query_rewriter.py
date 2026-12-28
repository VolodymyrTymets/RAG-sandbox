"""A query rewriter with a chosen rewrite, for the chat service. Task: RAG-6.4."""

from collections.abc import Sequence

from app.services.chat.chat_history.chat_memory import StoredTurn


class FakeQueryRewriter:
    """Gives `rewritten` for a question once it has turns to read, or raises `error`; keeps every call it got."""

    def __init__(
        self,
        rewritten: str = "a standalone question",
        *,
        history_turns: int = 3,
        error: Exception | None = None,
    ) -> None:
        self._rewritten = rewritten
        self._history_turns = history_turns
        self._error = error
        self.calls: list[tuple[str, list[StoredTurn]]] = []
        self.summaries: list[str] = []
        self.memories: list[list[str]] = []

    @property
    def history_turns(self) -> int:
        return self._history_turns

    async def rewrite(
        self,
        question: str,
        turns: Sequence[StoredTurn],
        summary: str = "",
        memories: Sequence[str] = (),
    ) -> str:
        self.calls.append((question, list(turns)))
        self.summaries.append(summary)
        self.memories.append(list(memories))
        if self._error is not None:
            raise self._error
        return self._rewritten if turns or memories else question
