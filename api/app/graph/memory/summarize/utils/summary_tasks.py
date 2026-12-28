"""The background tasks that write summaries, so the app can end them before it closes the checkpoint pool. Task: RAG-6.12 (ADR-150)."""

import asyncio
import logging
from collections.abc import Coroutine

logger = logging.getLogger(__name__)


class SummaryTasks:
    def __init__(self, name: str = "summary") -> None:
        # What the log calls the work: a second instance sends the events of finished turns (RAG-6.13).
        self._name = name
        # Owned by the app's event loop. The set keeps a task alive (the loop holds only a weak reference) until it is done.
        self._tasks: set[asyncio.Task[None]] = set()

    def spawn(self, work: Coroutine[None, None, None]) -> None:
        """Runs `work` in the background. A failure is logged by class only: the turn it follows is already answered and stored (D8)."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.error("a %s task failed: %s", self._name, type(error).__name__)

    async def idle(self) -> None:
        """Waits until no task is running (tests, and the end of a drained shutdown)."""
        while self._tasks:
            await asyncio.wait(set(self._tasks))

    async def close(self) -> None:
        """Cancels the tasks still running and waits for them: a summary is a cache of the turns, so one that is cut loses nothing."""
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.wait(set(self._tasks))
