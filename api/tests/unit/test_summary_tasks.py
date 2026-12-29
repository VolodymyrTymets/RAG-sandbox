"""`SummaryTasks`: background work that is ended before the checkpoint pool closes. Task: RAG-6.12 (ADR-150)."""

import asyncio
import logging

import pytest

from app.graph.memory.summarize.utils.summary_tasks import SummaryTasks


async def test_a_spawned_task_runs_and_idle_waits_for_it() -> None:
    tasks = SummaryTasks()
    done: list[str] = []

    async def work() -> None:
        await asyncio.sleep(0)
        done.append("ran")

    tasks.spawn(work())
    await tasks.idle()

    assert done == ["ran"]


async def test_a_failed_task_is_logged_by_class_only_and_does_not_raise(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tasks = SummaryTasks()

    async def work() -> None:
        raise ValueError("the user's question")

    with caplog.at_level(logging.ERROR):
        tasks.spawn(work())
        await tasks.idle()

    assert "ValueError" in caplog.text
    assert "the user's question" not in caplog.text


async def test_close_cancels_a_task_that_is_still_running_and_waits_for_it() -> None:
    tasks = SummaryTasks()
    started = asyncio.Event()
    ended: list[str] = []

    async def work() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.append("cleaned up")

    tasks.spawn(work())
    await started.wait()

    await asyncio.wait_for(tasks.close(), 5)

    assert ended == ["cleaned up"]
    await tasks.idle()


async def test_close_with_nothing_running_returns() -> None:
    await asyncio.wait_for(SummaryTasks().close(), 1)


async def test_a_failing_task_is_logged_under_the_name_it_was_given(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tasks = SummaryTasks("turn event")

    async def fails() -> None:
        raise RuntimeError("secret text")

    tasks.spawn(fails())
    await tasks.idle()

    assert "a turn event task failed: RuntimeError" in caplog.text
    assert "secret text" not in caplog.text


async def test_close_lets_a_task_finish_within_the_grace_period() -> None:
    tasks = SummaryTasks("turn event", grace_seconds=5)
    finished = asyncio.Event()

    async def work() -> None:
        await asyncio.sleep(0)
        finished.set()

    tasks.spawn(work())
    await tasks.close()

    assert finished.is_set()


async def test_close_cuts_a_task_that_outlasts_the_grace_and_logs_how_many(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tasks = SummaryTasks("turn event", grace_seconds=0.01)
    never = asyncio.Event()

    async def work() -> None:
        await never.wait()

    tasks.spawn(work())
    with caplog.at_level(logging.WARNING):
        await tasks.close()

    assert "1 turn event tasks were cut at shutdown" in caplog.text
