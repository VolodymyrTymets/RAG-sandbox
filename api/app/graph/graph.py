"""The chat turn graph and the conversation graph around it: assembly and run. Tasks: RAG-6.10 (ADR-148, chapter 3 of the maintainer's LangGraph guide), RAG-6.12 (ADR-150).

`GraphBuilder.build` returns the conversation graph, `load`, `answer`, `remember`, whose `answer` step is the turn graph of 6.10 (`build_turn`). With a
checkpointer the conversation graph keeps one thread per chat session; without one (the eval) it keeps nothing and the history comes in with the input.
"""

import logging
from collections.abc import AsyncGenerator, Sequence

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from psycopg_pool import PoolTimeout

from app.core.errors import ServiceUnavailableError
from app.graph.memory.nodes import MemoryNodes
from app.graph.nodes import RagNodes
from app.graph.state import (
    ChunksEvent,
    ConversationState,
    RAGState,
    TokenEvent,
    TurnContext,
)
from app.services.chat.chat_history.chat_memory import StoredTurn

Conversation = CompiledStateGraph[
    ConversationState, TurnContext, ConversationState, ConversationState
]

logger = logging.getLogger(__name__)

TurnEvent = ChunksEvent | TokenEvent
# A search, its grading and a reformulation are three supersteps; the rest is `rewrite`, `generate` or `not_found`, and a margin.
STEPS_PER_ATTEMPT = 3
STEPS_OUTSIDE_THE_LOOP = 5


class GraphBuilder:
    @staticmethod
    def build(checkpointer: BaseCheckpointSaver[str] | None = None) -> Conversation:
        """The conversation graph over the turn graph. It holds no collaborator, so one is built at startup and shared: each run brings its own `TurnContext`.

        The turn graph inside is compiled with `checkpointer=False`: only the conversation graph persists, and only what `ConversationState` names.
        """
        builder = StateGraph(ConversationState, context_schema=TurnContext)
        builder.add_node("load", MemoryNodes.load)
        builder.add_node("answer", MemoryNodes.answering(GraphBuilder.build_turn()))
        builder.add_node("remember", MemoryNodes.remember)
        builder.add_edge(START, "load")
        builder.add_edge("load", "answer")
        builder.add_edge("answer", "remember")
        builder.add_edge("remember", END)
        return builder.compile(checkpointer=checkpointer)

    @staticmethod
    def build_turn() -> CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState]:
        """The turn graph of 6.10, which keeps no state between turns."""
        builder = StateGraph(RAGState, context_schema=TurnContext)
        builder.add_node("recall", RagNodes.recall)
        builder.add_node("rewrite", RagNodes.rewrite)
        builder.add_node("retrieve", RagNodes.retrieve)
        builder.add_node("grade", RagNodes.grade)
        builder.add_node("reformulate", RagNodes.reformulate)
        builder.add_node("generate", RagNodes.generate)
        builder.add_node("not_found", RagNodes.not_found)
        builder.add_edge(START, "recall")
        builder.add_edge("recall", "rewrite")
        builder.add_edge("rewrite", "retrieve")
        builder.add_edge("retrieve", "grade")
        builder.add_conditional_edges("grade", RagNodes.after_grade)
        builder.add_conditional_edges("reformulate", RagNodes.after_reformulate)
        builder.add_edge("generate", END)
        builder.add_edge("not_found", END)
        return builder.compile(checkpointer=False)

    @staticmethod
    def recursion_limit(max_retries: int) -> int:
        """Supersteps the run may take. The attempt counter ends the loop; this is only a backstop, and reaching it is a bug (an error, not a refusal)."""
        return STEPS_PER_ATTEMPT * (max_retries + 1) + STEPS_OUTSIDE_THE_LOOP

    @staticmethod
    async def run(
        graph: Conversation,
        question: str,
        history: Sequence[StoredTurn],
        context: TurnContext,
        thread_id: str | None = None,
    ) -> AsyncGenerator[TurnEvent]:
        """The events of one turn: one `ChunksEvent`, then the answer's `TokenEvent`s.

        With a `thread_id` the turn is one step of that chat's thread: its earlier turns come from the checkpoint (or from `context.memory` when the
        checkpoint is missing or stale) and `history` is not read. With none, `history` is the input and nothing is kept. A checkpoint store that does
        not answer is a `ServiceUnavailableError`, with the class of the error logged and never its text (D8).

        Leaving the iterator early sets `context.stop` first, with no `await`: Starlette cancels a response with a scope that cancels every `await`
        inside it, which interrupts the graph's own cleanup and leaves a running step running (R0 of RAG-6.10).
        """
        limit = GraphBuilder.recursion_limit(context.chunk_grader.max_retries)
        config: RunnableConfig = {"recursion_limit": limit}
        turn: ConversationState = {"question": question}
        if thread_id is None:
            turn["messages"] = MemoryNodes.as_messages(history)
        else:
            config["configurable"] = {"thread_id": thread_id}
        # `subgraphs=True`: the turn graph runs inside the `answer` step, and its custom events carry the namespace of that step.
        # One checkpoint per turn (`durability="exit"`) instead of one per step; only a graph that has a checkpointer takes it.
        events = graph.astream(
            turn,
            config=config,
            context=context,
            stream_mode="custom",
            subgraphs=True,
            durability="exit" if graph.checkpointer else None,
        )
        try:
            async for _namespace, event in events:
                # Only `ChunksEvent` and `TokenEvent` are written to the custom stream; anything else is a bug, caught here and not in the route.
                if not isinstance(event, ChunksEvent | TokenEvent):
                    logger.error(
                        "the chat turn graph wrote an unknown event: %s",
                        type(event).__name__,
                    )
                    raise ServiceUnavailableError
                yield event
        except (psycopg.Error, PoolTimeout) as error:
            logger.warning(
                "the checkpoint store does not answer: %s", type(error).__name__
            )
            raise ServiceUnavailableError from error
        except GraphRecursionError as error:
            # The attempt counter should have ended the loop long before: a bug, so an error and never the refusal of a healthy turn.
            logger.error(
                "the chat turn graph hit its recursion limit: %s", type(error).__name__
            )
            raise ServiceUnavailableError from error
        finally:
            context.stop.set()
            # `astream` is an async generator; its own cleanup runs on `aclose`, as the model's stream is closed in `ChatService.stream_answer`.
            if isinstance(events, AsyncGenerator):
                await events.aclose()
