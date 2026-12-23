"""The search of the chat turn graph as a `Searcher` for the retrieval scorer: the chunks the corrective loop ends with. Task: RAG-6.10.a (ADR-148).

`RetrievalScorer` asks a searcher for the chunks of a question. With the turn graph that is the `ChunksEvent` it sends before the answer: the
chunks of the accepted search, or none for a "not found" turn. The answer is not waited for: the first event ends the run, which sets the turn's
`stop` and closes the graph's stream (so the answering model, which `generate` may already have asked, is closed too).

The chunks went through the chat's own distance cutoff (`RETRIEVAL_MAX_DISTANCE`, ADR-123), which the raw search scorer does not apply, so the
scores are comparable only with another run through the same graph, such as the control with the loop off.
"""

import logging
from collections.abc import Sequence
from contextlib import aclosing

from langgraph.graph.state import CompiledStateGraph

from app.core.errors import ServiceUnavailableError
from app.graph.graph import GraphBuilder
from app.graph.state import ChunksEvent, RAGState, TurnContext
from app.services.chat.chat import ChatService
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating

logger = logging.getLogger(__name__)


class GraphSearcher:
    def __init__(
        self,
        graph: CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState],
        chat: ChatService,
        grader: ChunkGrading,
        reformulator: QueryReformulating,
        top_k: int,
    ) -> None:
        self._graph = graph
        self._chat = chat
        self._grader = grader
        self._reformulator = reformulator
        # What `chat` searches with (`RETRIEVAL_TOP_K`): the graph returns that many chunks and no other number.
        self._top_k = top_k

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        """The chunks the loop ends with for `question`; none when the turn ends "not found". A failing model or database raises, as in the chat."""
        if k != self._top_k:
            raise ValueError(f"the turn graph searches with k={self._top_k}, not k={k}")
        context = TurnContext(self._chat, self._grader, self._reformulator)
        async with aclosing(
            GraphBuilder.run(self._graph, question, [], context)
        ) as events:
            first = await anext(events, None)
        if not isinstance(first, ChunksEvent):
            # The graph always starts with the chunks; anything else is a bug, not a refusal (as in the route).
            logger.error("the chat turn graph sent no chunks first")
            raise ServiceUnavailableError
        return first.chunks[:k]

    async def unanswered(self, questions: Sequence[str]) -> int:
        """How many of `questions` end with no chunk, one after the other (the "not found" answer of P3)."""
        count = 0
        for question in questions:
            if not await self.search(question, self._top_k):
                count += 1
        return count
