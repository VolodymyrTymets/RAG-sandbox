"""The conversation graph on a real Postgres: the Postgres saver and the real `ChatHistoryTurnsService`. Task: RAG-6.12 (ADR-150).

Each test has its own database (`unseeded_database_url`): the service commits, and the saver writes through its own pool.
"""

from collections.abc import AsyncIterator, Sequence

import pytest
from langchain_core.messages import BaseMessage
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.corrective import FakeGrader, FakeReformulator
from utils.memory_recall import FakeMemoryRecall, memory_of
from utils.query_rewriter import FakeQueryRewriter

from app.config import Settings
from app.core.checkpointer import (
    create_checkpoint_pool,
    open_checkpointer,
    setup_checkpoint_tables,
)
from app.core.db import create_engine, create_session_factory, new_id, utc_now
from app.graph.graph import Conversation, GraphBuilder
from app.graph.memory.nodes import MEMORY_TURNS
from app.graph.memory.summarize.summarizer import ThreadSummarizer
from app.graph.memory.summarize.utils.thread_locks import ThreadLocks
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.graph.state import TokenEvent, TurnContext
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_history_turns_service import (
    ChatHistoryTurnsService,
)
from app.services.chat.chat_history.chat_memory import ChatMemory, StoredTurn

pytestmark = pytest.mark.db


class Chats:
    """A real history service over one database, an account, and a Postgres saver; `fresh_graph` makes a graph with a new saver, as after a restart."""

    def __init__(self, url: str) -> None:
        self.settings = Settings(database_url=url, app_env="test")
        engine = create_engine(self.settings)
        assert engine is not None
        self.engine: AsyncEngine = engine
        self.history = ChatHistoryTurnsService(create_session_factory(engine))
        self.account_id = ""
        self._pools: list[AsyncConnectionPool[AsyncConnection[DictRow]]] = []

    async def start(self) -> None:
        await setup_checkpoint_tables(self.settings)
        async with self.engine.begin() as connection:
            self.account_id = new_id()
            await connection.execute(
                text(
                    'INSERT INTO "Account" (id, "lastLoginAt", "updatedAt") '
                    "VALUES (:id, :now, :now)"
                ),
                {"id": self.account_id, "now": utc_now()},
            )

    async def fresh_graph(self) -> Conversation:
        pool = create_checkpoint_pool(self.settings)
        assert pool is not None
        self._pools.append(pool)
        return GraphBuilder.build(await open_checkpointer(pool))

    async def close(self) -> None:
        for pool in self._pools:
            await pool.close()
        await self.engine.dispose()

    def context(
        self,
        thread: str,
        rewriter: FakeQueryRewriter,
        recall: FakeMemoryRecall | None = None,
    ) -> TurnContext:
        chat = ChatService(
            FakeRetriever([CHUNK]),
            FakeModel(["an answer"]),
            top_k=3,
            max_distance=0.5,
            query_rewriter=rewriter,
        )
        return TurnContext(
            chat,
            FakeGrader([True], max_retries=0),
            FakeReformulator([]),
            memory=ChatMemory(self.history, self.account_id, thread),
            account_id=self.account_id if recall else None,
            memory_recall=recall,
        )

    async def turn(
        self,
        graph: Conversation,
        thread: str | None,
        question: str,
        rewriter: FakeQueryRewriter | None = None,
        recall: FakeMemoryRecall | None = None,
    ) -> str:
        """One turn as the route does it: the graph, then `record_turn`; a new chat gets its id first. Returns the chat's id."""
        chat_id = thread or new_id()
        context = self.context(chat_id, rewriter or FakeQueryRewriter(), recall)
        events = GraphBuilder.run(graph, question, [], context, chat_id)
        answer = "".join([e.text async for e in events if isinstance(e, TokenEvent)])
        recorded = await self.history.record_turn(
            self.account_id,
            thread,
            question,
            answer,
            [],
            new_session_id=None if thread else chat_id,
        )
        return recorded.session_id

    async def checkpoints(self, thread: str) -> int:
        async with self.engine.connect() as connection:
            rows = await connection.execute(
                text("SELECT count(*) FROM checkpoints WHERE thread_id = :t"),
                {"t": thread},
            )
            return int(rows.scalar_one())


@pytest.fixture
async def chats(unseeded_database_url: str) -> AsyncIterator[Chats]:
    chats = Chats(unseeded_database_url)
    await chats.start()
    try:
        yield chats
    finally:
        await chats.close()


async def state_texts(graph: Conversation, thread: str) -> list[str]:
    snapshot = await graph.aget_state({"configurable": {"thread_id": thread}})
    messages: list[BaseMessage] = snapshot.values["messages"]
    return [str(message.content) for message in messages]


async def test_a_new_chat_is_made_with_the_id_the_route_chose_and_is_not_a_404(
    chats: Chats,
) -> None:
    graph = await chats.fresh_graph()

    chat_id = await chats.turn(graph, None, "What is a guard?")

    assert await chats.history.count_turns(chats.account_id, chat_id) == 1
    await chats.history.require_session(chats.account_id, chat_id)


async def test_two_turns_leave_four_messages_and_one_checkpoint_each(
    chats: Chats,
) -> None:
    graph = await chats.fresh_graph()

    chat_id = await chats.turn(graph, None, "q1")
    await chats.turn(graph, chat_id, "q2")

    assert await state_texts(graph, chat_id) == ["q1", "an answer", "q2", "an answer"]
    # `durability="exit"`: the state is written once per turn, not once per step.
    assert await chats.checkpoints(chat_id) == 2


async def test_a_graph_built_after_a_restart_reads_the_turns_from_the_checkpoint(
    chats: Chats,
) -> None:
    first = await chats.fresh_graph()
    chat_id = await chats.turn(first, None, "What is a guard?")
    rewriter = FakeQueryRewriter("How do I apply a guard?")

    await chats.turn(await chats.fresh_graph(), chat_id, "How do I apply it?", rewriter)

    assert rewriter.calls == [
        ("How do I apply it?", [StoredTurn("What is a guard?", "an answer")])
    ]


async def test_a_lost_checkpoint_is_rebuilt_from_the_chat_tables(
    chats: Chats,
) -> None:
    graph = await chats.fresh_graph()
    chat_id = await chats.turn(graph, None, "q1")
    async with chats.engine.begin() as connection:
        await connection.execute(text("DELETE FROM checkpoint_writes"))
        await connection.execute(text("DELETE FROM checkpoint_blobs"))
        await connection.execute(text("DELETE FROM checkpoints"))
    rewriter = FakeQueryRewriter()

    await chats.turn(await chats.fresh_graph(), chat_id, "q2", rewriter)

    assert rewriter.calls == [("q2", [StoredTurn("q1", "an answer")])]


async def test_a_turn_stored_after_a_failed_record_turn_is_reseeded(
    chats: Chats,
) -> None:
    graph = await chats.fresh_graph()
    chat_id = await chats.turn(graph, None, "q1")
    # The state takes q2 and the store never does: the graph ran, `record_turn` failed.
    events = GraphBuilder.run(
        graph, "q2", [], chats.context(chat_id, FakeQueryRewriter()), chat_id
    )
    _ = [event async for event in events]
    rewriter = FakeQueryRewriter()

    await chats.turn(graph, chat_id, "q3", rewriter)

    assert rewriter.calls == [("q3", [StoredTurn("q1", "an answer")])]
    assert await state_texts(graph, chat_id) == ["q1", "an answer", "q3", "an answer"]


async def test_a_chat_of_twenty_five_turns_is_rebuilt_once_and_then_follows_the_tables(
    chats: Chats,
) -> None:
    chat_id = await chats.turn(await chats.fresh_graph(), None, "q0")
    for number in range(1, 25):
        await chats.history.record_turn(
            chats.account_id, chat_id, f"q{number}", f"a{number}", []
        )
    graph = await chats.fresh_graph()
    first = FakeQueryRewriter()
    second = FakeQueryRewriter()

    await chats.turn(graph, chat_id, "q25", first)
    await chats.turn(graph, chat_id, "q26", second)

    (_question, rebuilt), (_next, kept) = first.calls[0], second.calls[0]
    assert len(rebuilt) == MEMORY_TURNS
    assert rebuilt[-1] == StoredTurn("q24", "a24")
    # The second turn found `turns` equal to the stored count and read nothing from the tables.
    assert kept[-1] == StoredTurn("q25", "an answer")
    assert len(kept) == MEMORY_TURNS
    snapshot = await graph.aget_state({"configurable": {"thread_id": chat_id}})
    assert snapshot.values["turns"] == 27


class ScriptedWriter:
    """A summary writer with a fixed result that keeps what it was asked."""

    def __init__(self, result: str = "A summary of the oldest turns.") -> None:
        self.result = result
        self.calls: list[tuple[str, list[StoredTurn]]] = []

    async def write(self, old_summary: str, turns: Sequence[StoredTurn]) -> str:
        self.calls.append((old_summary, list(turns)))
        return self.result


async def test_a_reseeded_chat_of_long_answers_is_summarised_in_a_bounded_batch(
    chats: Chats,
) -> None:
    chat_id = await chats.turn(await chats.fresh_graph(), None, "q0 " + "x" * 800)
    for number in range(1, 24):
        await chats.history.record_turn(
            chats.account_id, chat_id, f"q{number} " + "x" * 800, "y" * 3000, []
        )
    graph = await chats.fresh_graph()
    # A turn reseeds the 20 latest turns; the summary then takes the oldest whole turns that fit one call.
    await chats.turn(graph, chat_id, "q24")
    writer = ScriptedWriter()
    budget = PromptBudget(
        num_ctx=2048, answer_reserve=500, history_budget=500, summary_max_tokens=200
    )
    summarizer = ThreadSummarizer(graph, writer, budget, ThreadLocks(), 3, 600)

    await summarizer.run(chat_id)

    (call,) = writer.calls
    taken = len(call[1])
    assert 0 < taken < MEMORY_TURNS - 3
    snapshot = await graph.aget_state({"configurable": {"thread_id": chat_id}})
    kept = [m for m in snapshot.values["messages"] if m.type == "human"]
    # Exactly the batch left the messages: the newest turns, the one just asked included, stay.
    assert len(kept) == MEMORY_TURNS - taken
    assert str(kept[-1].content) == "q24"
    assert snapshot.values["summary"] == "A summary of the oldest turns."
    assert snapshot.values["turns"] == 25
    # A graph built after a restart reads the summary and the remaining messages from the checkpoint.
    again = await (await chats.fresh_graph()).aget_state(
        {"configurable": {"thread_id": chat_id}}
    )
    assert again.values["summary"] == "A summary of the oldest turns."
    assert len(again.values["messages"]) == len(snapshot.values["messages"])


async def test_the_summary_reaches_the_rewrite_of_the_next_turn(chats: Chats) -> None:
    graph = await chats.fresh_graph()
    chat_id = await chats.turn(graph, None, "q0 " + "x" * 800)
    for number in range(1, 6):
        await chats.turn(graph, chat_id, f"q{number} " + "x" * 800)
    writer = ScriptedWriter("Guards were discussed.")
    await ThreadSummarizer(
        graph,
        writer,
        PromptBudget(
            num_ctx=4096,
            answer_reserve=1000,
            history_budget=1500,
            summary_max_tokens=300,
        ),
        ThreadLocks(),
        3,
        100,
    ).run(chat_id)
    rewriter = FakeQueryRewriter()

    await chats.turn(graph, chat_id, "q6", rewriter)

    assert rewriter.summaries == ["Guards were discussed."]
    # The three summarised turns left the messages; the three kept for the rewrite are what it is given.
    assert [t.question.split(" ")[0] for t in rewriter.calls[0][1]] == [
        "q3",
        "q4",
        "q5",
    ]


async def test_a_recalled_memory_is_in_no_checkpoint_table(chats: Chats) -> None:
    # RAG-6.13: a memory the user deletes must leave no copy behind, and the checkpoints are never deleted (ADR-150), so none may hold one.
    graph = await chats.fresh_graph()
    recall = FakeMemoryRecall([memory_of("The user is called Zaphod Beeblebrox.")])
    rewriter = FakeQueryRewriter()

    await chats.turn(graph, None, "What is a guard?", rewriter, recall)

    assert rewriter.memories == [["The user is called Zaphod Beeblebrox."]]
    async with chats.engine.connect() as connection:
        found = (
            await connection.execute(
                text(
                    "SELECT (SELECT count(*) FROM checkpoints WHERE checkpoint::text LIKE '%Zaphod%' OR metadata::text LIKE '%Zaphod%')"
                    " + (SELECT count(*) FROM checkpoint_blobs WHERE position(convert_to('Zaphod', 'UTF8') IN blob) > 0)"
                    " + (SELECT count(*) FROM checkpoint_writes WHERE position(convert_to('Zaphod', 'UTF8') IN blob) > 0)"
                )
            )
        ).scalar_one()
    assert found == 0
