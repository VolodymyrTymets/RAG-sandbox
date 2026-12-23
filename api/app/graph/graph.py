"""The chat turn graph: assembly and run. Task: RAG-6.10 (ADR-148, chapter 3 of the maintainer's LangGraph guide)."""

import logging
from collections.abc import AsyncGenerator, Sequence

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.core.errors import ServiceUnavailableError
from app.graph.nodes import RagNodes
from app.graph.state import ChunksEvent, RAGState, TokenEvent, TurnContext
from app.services.chat.chat_history import StoredTurn

logger = logging.getLogger(__name__)

TurnEvent = ChunksEvent | TokenEvent
# A search, its grading and a reformulation are three supersteps; the rest is `rewrite`, `generate` or `not_found`, and a margin.
STEPS_PER_ATTEMPT = 3
STEPS_OUTSIDE_THE_LOOP = 4


class GraphBuilder:
    @staticmethod
    def build() -> CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState]:
        """The compiled graph. It holds no collaborator, so one is built at startup and shared: each run brings its own `TurnContext`."""
        builder = StateGraph(RAGState, context_schema=TurnContext)
        builder.add_node("rewrite", RagNodes.rewrite)
        builder.add_node("retrieve", RagNodes.retrieve)
        builder.add_node("grade", RagNodes.grade)
        builder.add_node("reformulate", RagNodes.reformulate)
        builder.add_node("generate", RagNodes.generate)
        builder.add_node("not_found", RagNodes.not_found)
        builder.add_edge(START, "rewrite")
        builder.add_edge("rewrite", "retrieve")
        builder.add_edge("retrieve", "grade")
        builder.add_conditional_edges("grade", RagNodes.after_grade)
        builder.add_conditional_edges("reformulate", RagNodes.after_reformulate)
        builder.add_edge("generate", END)
        builder.add_edge("not_found", END)
        return builder.compile()

    @staticmethod
    def recursion_limit(max_retries: int) -> int:
        """Supersteps the run may take. The attempt counter ends the loop; this is only a backstop, and reaching it is a bug (an error, not a refusal)."""
        return STEPS_PER_ATTEMPT * (max_retries + 1) + STEPS_OUTSIDE_THE_LOOP

    @staticmethod
    async def run(
        graph: CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState],
        question: str,
        history: Sequence[StoredTurn],
        context: TurnContext,
    ) -> AsyncGenerator[TurnEvent]:
        """The events of one turn: one `ChunksEvent`, then the answer's `TokenEvent`s.

        Leaving the iterator early sets `context.stop` first, with no `await`: Starlette cancels a response with a scope that cancels every `await`
        inside it, which interrupts the graph's own cleanup and leaves a running step running (R0 of RAG-6.10).
        """
        limit = GraphBuilder.recursion_limit(context.grader.max_retries)
        events = graph.astream(
            {"question": question, "history": list(history)},
            config={"recursion_limit": limit},
            context=context,
            stream_mode="custom",
        )
        try:
            async for event in events:
                # Only `ChunksEvent` and `TokenEvent` are written to the custom stream; anything else is a bug, caught here and not in the route.
                if not isinstance(event, ChunksEvent | TokenEvent):
                    logger.error(
                        "the chat turn graph wrote an unknown event: %s",
                        type(event).__name__,
                    )
                    raise ServiceUnavailableError
                yield event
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
