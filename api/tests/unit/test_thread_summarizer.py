"""`ThreadSummarizer` on a conversation graph with an in-memory saver: which turns move into the summary, and when the result is dropped. Task: RAG-6.12 (ADR-150, AC4)."""

import asyncio
import logging
from collections.abc import Sequence

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.corrective import FakeGrader, FakeReformulator
from utils.query_rewriter import FakeQueryRewriter
from utils.turn_memory import FakeTurnMemory

from app.config import Settings
from app.graph.graph import Conversation, GraphBuilder
from app.graph.memory import ThreadSummarizer
from app.graph.state import TokenEvent, TurnContext
from app.services.chat.chat import ChatService
from app.services.chat.chat_history import StoredTurn
from app.services.chat.memory.summary_writer import SummaryUnavailable
from app.services.chat.memory.thread_locks import ThreadLocks
from app.services.chat.memory.token_budget import PromptBudget
from app.services.retrievals.query_rewriting.query_rewriter import ANSWER_LIMIT

THREAD = "chat-1"
BUDGET = PromptBudget(
    num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
)
LONG = "x" * 800


class FakeWriter:
    """Writes `result`, or raises `error`; `gate` holds the call so a test can land a turn during it. Keeps every call."""

    def __init__(
        self,
        result: str = "Guards decide access.",
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.gate = gate
        self.started = asyncio.Event()
        self.calls: list[tuple[str, list[StoredTurn]]] = []

    async def write(self, old_summary: str, turns: Sequence[StoredTurn]) -> str:
        self.calls.append((old_summary, list(turns)))
        self.started.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return self.result


def context(memory: FakeTurnMemory) -> TurnContext:
    chat = ChatService(
        FakeRetriever([CHUNK]),
        FakeModel(["an answer"]),
        top_k=3,
        max_distance=0.5,
        rewriter=FakeQueryRewriter(),
    )
    return TurnContext(
        chat, FakeGrader([True], max_retries=0), FakeReformulator([]), memory=memory
    )


async def ask(
    graph: Conversation, memory: FakeTurnMemory, question: str, thread: str = THREAD
) -> None:
    events = GraphBuilder.run(graph, question, [], context(memory), thread)
    answer = "".join([e.text async for e in events if isinstance(e, TokenEvent)])
    memory.turns.append(StoredTurn(question, answer))


async def chat_of(graph: Conversation, memory: FakeTurnMemory, turns: int) -> None:
    for number in range(turns):
        await ask(graph, memory, f"{number} {LONG}")


def summarizer(
    graph: Conversation,
    writer: FakeWriter,
    keep: int = 3,
    above: int = 100,
    locks: ThreadLocks | None = None,
) -> ThreadSummarizer:
    return ThreadSummarizer(graph, writer, BUDGET, locks or ThreadLocks(), keep, above)


async def values(graph: Conversation) -> dict[str, object]:
    snapshot = await graph.aget_state({"configurable": {"thread_id": THREAD}})
    return dict(snapshot.values)


def questions(state: dict[str, object]) -> list[str]:
    messages = state["messages"]
    assert isinstance(messages, list)
    return [str(m.content).split(" ")[0] for m in messages if m.type == "human"]


async def test_the_oldest_turns_move_into_the_summary_and_the_kept_ones_stay() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 6)
    writer = FakeWriter("Guards decide access.")

    await summarizer(graph, writer, keep=3).run(THREAD)

    state = await values(graph)
    assert state["summary"] == "Guards decide access."
    # Six turns, the last three kept for the rewrite: the three oldest were summarised and removed, and exactly those.
    assert questions(state) == ["3", "4", "5"]
    assert [t.question.split(" ")[0] for t in writer.calls[0][1]] == ["0", "1", "2"]
    # The count of turns is not touched: the tables still hold six.
    assert state["turns"] == 6


async def test_the_batch_is_the_oldest_whole_turns_that_fit_one_call() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 8)
    writer = FakeWriter()
    # Room for two turns of about 260 tokens each and no third.
    tight = PromptBudget(
        num_ctx=1200, answer_reserve=500, history_budget=300, summary_max_tokens=200
    )
    summarise = ThreadSummarizer(graph, writer, tight, ThreadLocks(), 3, 100)

    await summarise.run(THREAD)

    taken = [t.question.split(" ")[0] for t in writer.calls[0][1]]
    # Five turns were old enough; the oldest ones that fit were taken, in order, and not all of them.
    assert 0 < len(taken) < 5
    assert taken == [str(n) for n in range(len(taken))]
    state = await values(graph)
    assert questions(state) == [str(n) for n in range(len(taken), 8)]


async def test_the_answers_are_cut_for_the_call_as_the_rewrite_cuts_them() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    for number in range(5):
        await ask(graph, memory, f"{number} {LONG}")
    writer = FakeWriter()

    await summarizer(graph, writer, keep=3).run(THREAD)

    # `FakeModel` answers "an answer", short: the cut applies to the prompt the real writer builds, which the writer's own test pins.
    assert ANSWER_LIMIT == 400
    assert all(len(t.answer) <= ANSWER_LIMIT for t in writer.calls[0][1])


async def test_the_second_summary_extends_the_first() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 6)
    first = FakeWriter("first summary")
    await summarizer(graph, first, keep=3).run(THREAD)
    await chat_of(graph, memory, 3)
    second = FakeWriter("second summary")

    await summarizer(graph, second, keep=3).run(THREAD)

    assert second.calls[0][0] == "first summary"
    assert (await values(graph))["summary"] == "second summary"


async def test_turns_that_are_not_old_enough_are_left_alone() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 3)
    writer = FakeWriter()

    await summarizer(graph, writer, keep=3).run(THREAD)

    assert writer.calls == []
    assert (await values(graph)).get("summary", "") == ""


async def test_older_turns_below_the_threshold_are_left_alone() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 5)
    writer = FakeWriter()

    await summarizer(graph, writer, keep=3, above=5000).run(THREAD)

    assert writer.calls == []


async def test_a_model_that_cannot_answer_leaves_the_state_as_it_was() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 6)
    before = await values(graph)

    await summarizer(graph, FakeWriter(error=SummaryUnavailable()), keep=3).run(THREAD)

    after = await values(graph)
    assert (after["messages"], after.get("summary", ""), after["turns"]) == (
        before["messages"],
        "",
        6,
    )


async def test_a_turn_that_lands_during_the_call_drops_the_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 6)
    gate = asyncio.Event()
    writer = FakeWriter(gate=gate)
    running = asyncio.create_task(summarizer(graph, writer, keep=3).run(THREAD))
    await asyncio.wait_for(writer.started.wait(), 5)

    await ask(graph, memory, "a new turn")
    gate.set()
    with caplog.at_level(logging.INFO):
        await asyncio.wait_for(running, 5)

    state = await values(graph)
    assert state.get("summary", "") == ""
    assert state["turns"] == 7
    assert "a turn landed during the call" in caplog.text


async def test_the_call_to_the_model_holds_no_lock() -> None:
    # A turn of the chat takes the same lock before it starts: it must not wait for a summary.
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await chat_of(graph, memory, 6)
    locks = ThreadLocks()
    gate = asyncio.Event()
    writer = FakeWriter(gate=gate)
    running = asyncio.create_task(
        summarizer(graph, writer, keep=3, locks=locks).run(THREAD)
    )
    await asyncio.wait_for(writer.started.wait(), 5)

    async with asyncio.timeout(1), locks.hold(THREAD):
        held = locks.held()

    gate.set()
    await asyncio.wait_for(running, 5)
    assert held == 1


async def test_a_chat_with_no_state_is_left_alone() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    writer = FakeWriter()

    await summarizer(graph, writer).run("never-asked")

    assert writer.calls == []


def test_there_is_no_summarizer_while_the_rewrite_is_off() -> None:
    graph = GraphBuilder.build(InMemorySaver())

    assert (
        ThreadSummarizer.from_settings(
            Settings(chat_query_rewrite=False), graph, ThreadLocks()
        )
        is None
    )


def test_the_summarizer_of_the_settings_reads_them() -> None:
    graph = GraphBuilder.build(InMemorySaver())

    made = ThreadSummarizer.from_settings(
        Settings(chat_query_rewrite=True), graph, ThreadLocks()
    )

    assert isinstance(made, ThreadSummarizer)
