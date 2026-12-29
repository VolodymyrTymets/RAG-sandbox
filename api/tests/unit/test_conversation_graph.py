"""The conversation graph over the turn graph, with an in-memory saver: what a chat remembers between turns. Task: RAG-6.12 (ADR-150)."""

import asyncio
import logging

import psycopg
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.memory import InMemorySaver
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.corrective import FakeGrader, FakeReformulator
from utils.memory_recall import FakeMemoryRecall, memory_of
from utils.query_rewriter import FakeQueryRewriter
from utils.turn_memory import FakeTurnMemory

from app.core.errors import ServiceUnavailableError
from app.graph.graph import Conversation, GraphBuilder
from app.graph.memory.nodes import MEMORY_TURNS
from app.graph.state import TokenEvent, TurnContext
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.retrievals.chunks import RetrievedChunk

THREAD = "chat-1"
FIRST = "What is a guard?"
SECOND = "How do I apply it?"
ACCOUNT = "account-1"


def turn_context(
    memory: FakeTurnMemory | None,
    rewriter: FakeQueryRewriter,
    pieces: list[str] | None = None,
    chunks: list[RetrievedChunk] | None = None,
    model: FakeModel | None = None,
    recall: FakeMemoryRecall | None = None,
) -> TurnContext:
    chat = ChatService(
        FakeRetriever([CHUNK] if chunks is None else chunks),
        model or FakeModel(pieces or ["an answer"]),
        top_k=3,
        max_distance=0.5,
        query_rewriter=rewriter,
    )
    return TurnContext(
        chat,
        FakeGrader([True], max_retries=0),
        FakeReformulator([]),
        memory=memory,
        account_id=None if recall is None else ACCOUNT,
        memory_recall=recall,
    )


async def ask(
    graph: Conversation, question: str, context: TurnContext, thread: str = THREAD
) -> str:
    events = GraphBuilder.run(graph, question, [], context, thread)
    return "".join([e.text async for e in events if isinstance(e, TokenEvent)])


async def stored(graph: Conversation, thread: str = THREAD) -> dict[str, object]:
    snapshot = await graph.aget_state({"configurable": {"thread_id": thread}})
    return dict(snapshot.values)


def texts(values: dict[str, object]) -> list[str]:
    messages = values["messages"]
    assert isinstance(messages, list)
    return [str(message.content) for message in messages]


async def test_two_turns_leave_four_messages_and_a_count_of_two() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()

    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter()))
    memory.turns.append(StoredTurn(FIRST, "an answer"))
    await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter()))

    values = await stored(graph)
    assert texts(values) == [FIRST, "an answer", SECOND, "an answer"]
    assert values["turns"] == 2


async def test_the_messages_are_a_human_and_an_ai_message_per_turn() -> None:
    graph = GraphBuilder.build(InMemorySaver())

    await ask(graph, FIRST, turn_context(FakeTurnMemory(), FakeQueryRewriter()))

    messages = (await stored(graph))["messages"]
    assert isinstance(messages, list)
    assert [type(message) for message in messages] == [HumanMessage, AIMessage]


async def test_the_rewrite_of_the_second_turn_reads_the_first() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    rewriter = FakeQueryRewriter("How do I apply a guard?")

    await ask(graph, FIRST, turn_context(memory, rewriter))
    memory.turns.append(StoredTurn(FIRST, "an answer"))
    await ask(graph, SECOND, turn_context(memory, rewriter))

    assert rewriter.calls == [
        (FIRST, []),
        (SECOND, [StoredTurn(FIRST, "an answer")]),
    ]


async def test_the_answering_prompt_holds_no_earlier_turn() -> None:
    # P3: the memory feeds the search only, or the model answers from the conversation instead of "not found in the docs".
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    model = FakeModel(["an answer"])

    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter(), model=model))
    memory.turns.append(StoredTurn(FIRST, "an answer"))
    await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter(), model=model))

    second_prompt = " ".join(str(m.content) for m in model.calls[1])
    assert SECOND in second_prompt
    assert FIRST not in second_prompt


async def test_a_chat_with_no_stored_turn_is_counted_and_not_read() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()

    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter()))

    assert (memory.count_calls, memory.recent_calls) == (1, [])


async def test_a_missing_checkpoint_is_rebuilt_from_the_stored_turns() -> None:
    earlier = [StoredTurn("q1", "a1"), StoredTurn("q2", "a2")]
    memory = FakeTurnMemory(list(earlier))
    rewriter = FakeQueryRewriter()

    await ask(
        GraphBuilder.build(InMemorySaver()), SECOND, turn_context(memory, rewriter)
    )

    assert memory.recent_calls == [MEMORY_TURNS]
    assert rewriter.calls == [(SECOND, earlier)]


async def test_a_state_that_agrees_with_the_tables_is_not_read_again() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory([StoredTurn("q1", "a1")])
    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter()))
    memory.turns.append(StoredTurn(FIRST, "an answer"))

    await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter()))

    # Only the rebuild of the first turn read the tables; the second found `turns` equal to the count.
    assert memory.recent_calls == [MEMORY_TURNS]
    assert memory.count_calls == 2


async def test_a_state_ahead_of_the_tables_is_rebuilt() -> None:
    # `remember` ran and `record_turn` then failed: the state holds a turn the tables do not.
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter()))
    rewriter = FakeQueryRewriter()

    await ask(graph, SECOND, turn_context(memory, rewriter))

    assert rewriter.calls == [(SECOND, [])]
    assert texts(await stored(graph)) == [SECOND, "an answer"]


async def test_a_chat_of_twenty_five_turns_is_rebuilt_once_and_not_on_the_next_turn() -> (
    None
):
    turns = [StoredTurn(f"q{n}", f"a{n}") for n in range(25)]
    memory = FakeTurnMemory(list(turns))
    graph = GraphBuilder.build(InMemorySaver())

    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter()))
    first = await stored(graph)
    memory.turns.append(StoredTurn(FIRST, "an answer"))
    await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter()))

    assert memory.recent_calls == [MEMORY_TURNS]
    assert first["turns"] == 26
    assert (await stored(graph))["turns"] == 27


async def test_the_state_keeps_the_last_twenty_turns_and_no_more() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    for number in range(MEMORY_TURNS + 3):
        await ask(graph, f"q{number}", turn_context(memory, FakeQueryRewriter()))
        memory.turns.append(StoredTurn(f"q{number}", "an answer"))

    values = await stored(graph)

    assert len(texts(values)) == 2 * MEMORY_TURNS
    assert texts(values)[0] == "q3"
    assert texts(values)[-2] == f"q{MEMORY_TURNS + 2}"
    assert values["turns"] == MEMORY_TURNS + 3


async def test_a_refusal_is_a_turn_too() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()

    await ask(graph, FIRST, turn_context(memory, FakeQueryRewriter(), chunks=[]))

    assert texts(await stored(graph)) == [FIRST, NOT_FOUND_TEXT]


async def test_a_turn_the_client_left_adds_nothing_and_the_next_turn_is_answered() -> (
    None
):
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    gate = asyncio.Event()  # never set: the model is held after its first piece
    held = turn_context(
        memory,
        FakeQueryRewriter(),
        model=FakeModel(["first", "second"], gate=gate),
    )
    events = GraphBuilder.run(graph, FIRST, [], held, THREAD)
    async for event in events:
        if isinstance(event, TokenEvent):
            break
    held.stop.set()
    await events.aclose()

    left = await stored(graph)
    assert (left.get("messages"), left.get("turns")) == ([], 0)

    answer = await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter()))

    assert answer == "an answer"
    assert texts(await stored(graph)) == [SECOND, "an answer"]


async def test_the_per_turn_keys_of_one_turn_do_not_reach_the_next() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    memory = FakeTurnMemory()
    gate = asyncio.Event()
    held = turn_context(
        memory, FakeQueryRewriter(), model=FakeModel(["a", "b"], gate=gate)
    )
    events = GraphBuilder.run(graph, FIRST, [], held, THREAD)
    async for _event in events:
        break
    held.stop.set()
    await events.aclose()

    await ask(graph, SECOND, turn_context(memory, FakeQueryRewriter()))

    values = await stored(graph)
    assert (values["question"], values["answer"], values["abandoned"]) == (
        SECOND,
        "an answer",
        False,
    )


async def test_with_no_thread_the_history_reaches_the_rewriter_and_nothing_is_kept() -> (
    None
):
    # The eval has no checkpointer and no memory: its history is the input.
    graph = GraphBuilder.build()
    rewriter = FakeQueryRewriter("How do I apply a guard?")
    earlier = [StoredTurn(FIRST, "a class")]

    events = GraphBuilder.run(graph, SECOND, earlier, turn_context(None, rewriter))
    pieces = [e async for e in events]

    assert rewriter.calls == [(SECOND, earlier)]
    assert any(isinstance(e, TokenEvent) for e in pieces)
    assert graph.checkpointer is None


class BrokenSaver(InMemorySaver):
    """A saver whose store is down."""

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        raise psycopg.OperationalError("connection to server at 10.0.0.1 refused")


async def test_a_checkpoint_store_that_is_down_is_a_503_and_the_log_has_the_class_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = GraphBuilder.build(BrokenSaver())

    with caplog.at_level(logging.WARNING), pytest.raises(ServiceUnavailableError):
        await ask(graph, FIRST, turn_context(FakeTurnMemory(), FakeQueryRewriter()))

    assert "OperationalError" in caplog.text
    assert "10.0.0.1" not in caplog.text and FIRST not in caplog.text


async def test_the_memories_near_the_question_reach_the_rewrite() -> None:
    recall = FakeMemoryRecall([memory_of("The user writes tests with Jest.")])
    rewriter = FakeQueryRewriter()
    graph = GraphBuilder.build(InMemorySaver())

    await ask(graph, FIRST, turn_context(FakeTurnMemory(), rewriter, recall=recall))

    assert (recall.calls, rewriter.memories) == (
        [(ACCOUNT, FIRST)],
        [["The user writes tests with Jest."]],
    )


async def test_with_no_memory_the_rewrite_gets_none() -> None:
    rewriter = FakeQueryRewriter()
    graph = GraphBuilder.build(InMemorySaver())

    await ask(
        graph,
        FIRST,
        turn_context(FakeTurnMemory(), rewriter, recall=FakeMemoryRecall()),
    )

    assert rewriter.memories == [[]]


async def test_a_turn_with_no_account_reads_no_memory() -> None:
    # The eval builds its context with no account: no embedding and no store read, so run 0's series is untouched (P2).
    recall = FakeMemoryRecall([memory_of("The user writes tests with Jest.")])
    rewriter = FakeQueryRewriter()
    context = turn_context(None, rewriter, recall=recall)
    context.account_id = None

    await ask(GraphBuilder.build(), FIRST, context)

    assert (recall.calls, rewriter.memories) == ([], [[]])


async def test_a_recalled_text_is_in_no_checkpoint() -> None:
    saver = InMemorySaver()
    recall = FakeMemoryRecall([memory_of("The user is called Zaphod Beeblebrox.")])
    graph = GraphBuilder.build(saver)

    await ask(
        graph, FIRST, turn_context(FakeTurnMemory(), FakeQueryRewriter(), recall=recall)
    )

    assert "Zaphod" not in repr(await stored(graph))
    assert "Zaphod" not in repr(saver.storage) + repr(saver.blobs)


async def test_a_memory_store_that_is_down_is_a_503_before_the_first_event() -> None:
    graph = GraphBuilder.build(InMemorySaver())
    context = turn_context(
        FakeTurnMemory(), FakeQueryRewriter(), recall=FakeMemoryRecall(down=True)
    )

    with pytest.raises(ServiceUnavailableError):
        await anext(GraphBuilder.run(graph, FIRST, [], context, THREAD))
