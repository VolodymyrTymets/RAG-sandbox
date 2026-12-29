"""Moves the oldest turns of a chat into its summary, after the answer. Task: RAG-6.12 (ADR-150)."""

import logging
from collections.abc import Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from app.config import Settings
from app.graph.memory.summarize.utils.summary_writer import (
    SummaryUnavailable,
    SummaryWriter,
    SummaryWriting,
)
from app.graph.memory.summarize.utils.thread_locks import ThreadLocks
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.graph.state import ConversationState, TurnContext
from app.prompt.memory import SUMMARY_INSTRUCTIONS
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.retrievals.query_rewriting.query_rewriter import ANSWER_LIMIT

logger = logging.getLogger(__name__)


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
        summary_writer: SummaryWriting,
        prompt_budget: PromptBudget,
        thread_locks: ThreadLocks,
        keep_turns: int,
        above: int,
    ) -> None:
        self._graph = graph
        self._summary_writer = summary_writer
        self._prompt_budget = prompt_budget
        self._thread_locks = thread_locks
        self._keep_turns = keep_turns
        self._above = above

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        graph: CompiledStateGraph[
            ConversationState, TurnContext, ConversationState, ConversationState
        ],
        thread_locks: ThreadLocks,
    ) -> ThreadSummarizer | None:
        """The summarizer of the app, or `None` while `CHAT_QUERY_REWRITE` is off: nothing reads a summary then, so none is written."""
        if not settings.chat_query_rewrite:
            return None
        return cls(
            graph,
            SummaryWriter.from_settings(settings),
            PromptBudget.from_settings(settings),
            thread_locks,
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
            self._prompt_budget.summary_allowance(
                SUMMARY_INSTRUCTIONS.template, old_summary
            ),
            ANSWER_LIMIT,
        )
        if taken == 0:
            logger.warning("summary: the oldest turn does not fit one summary call")
            return
        try:
            summary = await self._summary_writer.write(old_summary, turns[:taken])
        except SummaryUnavailable:
            # Logged by the writer; the turn is done and the history is trimmed by budget meanwhile.
            return
        batch = [message for pair in older[:taken] for message in pair]
        async with self._thread_locks.hold(thread_id):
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
