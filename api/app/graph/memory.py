"""The conversation graph's own steps: `load`, `answer` and `remember`. Task: RAG-6.12 (ADR-150).

One thread of state per chat session. `load` makes the state agree with the chat tables, `answer` runs today's turn graph as one step, and `remember`
adds the finished turn. The state feeds only the query rewrite (P3): the answering prompt never holds an earlier turn.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.config import Settings
from app.graph.state import ConversationState, RAGState, TurnContext
from app.services.chat.chat_history import StoredTurn
from app.services.chat.memory.summary_writer import (
    SummaryUnavailable,
    SummaryWriter,
    SummaryWriting,
)
from app.services.chat.memory.thread_locks import ThreadLocks
from app.services.chat.memory.token_budget import PromptBudget
from app.services.retrievals.query_rewriting.query_rewriter import ANSWER_LIMIT

logger = logging.getLogger(__name__)

# The most turns kept in the state, and the most a rebuild reads: a chat of 200 turns is not read whole to answer its next question.
MEMORY_TURNS = 20


class AnswerNode(Protocol):
    """The step `answering` returns: named `runtime` so LangGraph hands it the run's `Runtime`."""

    async def __call__(
        self, state: ConversationState, runtime: Runtime[TurnContext]
    ) -> ConversationState: ...


class MemoryNodes:
    @staticmethod
    def as_messages(turns: Sequence[StoredTurn]) -> list[BaseMessage]:
        """Turns as a human and an AI message each, oldest first."""
        messages: list[BaseMessage] = []
        for turn in turns:
            messages += [HumanMessage(turn.question), AIMessage(turn.answer)]
        return messages

    @staticmethod
    def as_turns(messages: Sequence[BaseMessage]) -> list[StoredTurn]:
        """The complete turns in `messages`: a human message and the AI message right after it; anything else is left out."""
        turns: list[StoredTurn] = []
        question: str | None = None
        for message in messages:
            if isinstance(message, HumanMessage):
                question = str(message.content)
            elif isinstance(message, AIMessage) and question is not None:
                turns.append(StoredTurn(question, str(message.content)))
                question = None
        return turns

    @staticmethod
    async def load(
        state: ConversationState, runtime: Runtime[TurnContext]
    ) -> ConversationState:
        """Resets what belongs to one turn, and rebuilds the state from the chat tables when it does not agree with them.

        The state is missing (no checkpoint) or stale (`turns` is not the count stored) after a restart that lost it, a turn whose
        `record_turn` failed after `remember`, or another writer. A rebuild reads the last `MEMORY_TURNS` turns and sets `turns` to the
        whole count, so a chat of 25 turns is rebuilt once and not on every turn. With no `memory` (the eval) the history came in with the
        input and is left alone.
        """
        fresh: ConversationState = {"abandoned": False, "answer": ""}
        memory = runtime.context.memory
        if memory is None:
            return fresh
        stored = await memory.count_turns()
        if state.get("turns") == stored:
            return fresh
        earlier = await memory.recent_turns(MEMORY_TURNS) if stored else []
        logger.info(
            "the conversation state is rebuilt from %d of %d stored turns",
            len(earlier),
            stored,
        )
        return {
            **fresh,
            "messages": [
                RemoveMessage(REMOVE_ALL_MESSAGES),
                *MemoryNodes.as_messages(earlier),
            ],
            "summary": "",
            "turns": stored,
        }

    @staticmethod
    def answering(
        inner: CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState],
    ) -> AnswerNode:
        """The step that runs `inner`, today's turn graph, on the state's turns and summary; it returns only the answer and whether the turn was abandoned."""

        async def answer(
            state: ConversationState, runtime: Runtime[TurnContext]
        ) -> ConversationState:
            turn: RAGState = {
                "question": state["question"],
                "history": MemoryNodes.as_turns(state.get("messages", [])),
                "summary": state.get("summary", ""),
            }
            # `ainvoke`, not a subgraph node: only the answer and the flag cross back, so the chunks and the loop's counters are never persisted.
            result = await inner.ainvoke(turn, context=runtime.context)
            return {
                "answer": result.get("answer", ""),
                "abandoned": bool(result.get("abandoned")),
            }

        return answer

    @staticmethod
    async def remember(
        state: ConversationState, runtime: Runtime[TurnContext]
    ) -> ConversationState:
        """Adds the turn to the state; nothing when the client left or the turn was abandoned. Older turns beyond `MEMORY_TURNS` are dropped."""
        if runtime.context.stop.is_set() or state.get("abandoned"):
            return {}
        messages = state.get("messages", [])
        excess = len(messages) + 2 - 2 * MEMORY_TURNS
        # The ids are set by `add_messages` when a message is first stored.
        dropped = [RemoveMessage(id=m.id) for m in messages[: max(0, excess)] if m.id]
        return {
            "messages": [
                *dropped,
                HumanMessage(state["question"]),
                AIMessage(state["answer"]),
            ],
            "turns": state.get("turns", 0) + 1,
        }


class ThreadSummarizer:
    """Moves the oldest turns of a chat from its messages into its summary, after a turn is answered and stored (RAG-6.12, AC4).

    Only the turns older than the ones the rewrite reads are candidates, and only once they pass `CHAT_SUMMARY_ABOVE` tokens. One run takes the oldest whole
    turns that fit one summary call and removes exactly those messages; what is left waits for a later turn. The order matters:

    1. read the state and pick the batch;
    2. call the model, with no lock and no graph run open, so a turn of this chat is never kept waiting for it;
    3. take the chat's lock and read the state again;
    4. write the summary and the removals only if `turns` is what it was, else drop the result: a turn landed meanwhile, and its state is newer.
    """

    def __init__(
        self,
        graph: CompiledStateGraph[
            ConversationState, TurnContext, ConversationState, ConversationState
        ],
        writer: SummaryWriting,
        budget: PromptBudget,
        locks: ThreadLocks,
        keep_turns: int,
        above: int,
    ) -> None:
        self._graph = graph
        self._writer = writer
        self._budget = budget
        self._locks = locks
        self._keep_turns = keep_turns
        self._above = above

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        graph: CompiledStateGraph[
            ConversationState, TurnContext, ConversationState, ConversationState
        ],
        locks: ThreadLocks,
    ) -> ThreadSummarizer | None:
        """The summarizer of the app, or `None` while `CHAT_QUERY_REWRITE` is off: nothing reads a summary then, so none is written."""
        if not settings.chat_query_rewrite:
            return None
        return cls(
            graph,
            SummaryWriter.from_settings(settings),
            PromptBudget.from_settings(settings),
            locks,
            settings.chat_rewrite_history_turns,
            settings.chat_summary_above,
        )

    @staticmethod
    def pairs(messages: Sequence[BaseMessage]) -> list[tuple[BaseMessage, BaseMessage]]:
        """The complete turns of `messages` as (question, answer) message pairs, oldest first."""
        found: list[tuple[BaseMessage, BaseMessage]] = []
        question: BaseMessage | None = None
        for message in messages:
            if isinstance(message, HumanMessage):
                question = message
            elif isinstance(message, AIMessage) and question is not None:
                found.append((question, message))
                question = None
        return found

    async def run(self, thread_id: str) -> None:
        """Summarises one batch of the chat's oldest turns, if there is one. A model that does not answer leaves the state as it was."""
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        values = (await self._graph.aget_state(config)).values
        old_summary = str(values.get("summary", ""))
        everything = self.pairs(values.get("messages", []))
        # The turns the rewrite reads stay as messages; only the ones before them are candidates.
        older = everything[: max(0, len(everything) - self._keep_turns)]
        turns = [
            StoredTurn(str(question.content), str(answer.content))
            for question, answer in older
        ]
        if (
            sum(
                PromptBudget.count_text(turn.question)
                + PromptBudget.count_text(turn.answer[:ANSWER_LIMIT])
                for turn in turns
            )
            <= self._above
        ):
            return
        taken = PromptBudget.take_oldest(
            turns,
            self._budget.summary_allowance(SummaryWriter.INSTRUCTIONS, old_summary),
            ANSWER_LIMIT,
        )
        if taken == 0:
            logger.warning("summary: the oldest turn does not fit one summary call")
            return
        try:
            summary = await self._writer.write(old_summary, turns[:taken])
        except SummaryUnavailable:
            # Logged by the writer; the turn is done and the history is trimmed by budget meanwhile.
            return
        batch = [message for pair in older[:taken] for message in pair]
        async with self._locks.hold(thread_id):
            now = (await self._graph.aget_state(config)).values
            present = {m.id for m in now.get("messages", [])}
            if (
                now.get("turns") != values.get("turns")
                or str(now.get("summary", "")) != old_summary
                or not {m.id for m in batch if m.id} <= present
            ):
                logger.info("summary: a turn landed during the call, so it is dropped")
                return
            await self._graph.aupdate_state(
                config,
                {
                    "summary": summary,
                    "messages": [RemoveMessage(id=m.id) for m in batch if m.id],
                },
                as_node="remember",
            )
