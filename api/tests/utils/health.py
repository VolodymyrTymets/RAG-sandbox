"""A probe with a chosen outcome, for the health service and route. Task: RAG-1.5."""

import asyncio


class FakeProbe:
    """Up by default; raises `error` when given one, and never returns when `hangs`."""

    def __init__(
        self, name: str, *, error: Exception | None = None, hangs: bool = False
    ) -> None:
        self.name = name
        self._error = error
        self._hangs = hangs

    async def check(self) -> None:
        if self._hangs:
            await asyncio.Event().wait()
        if self._error is not None:
            raise self._error
