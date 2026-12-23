"""What the steps of the chat turn share: the state, the collaborators of one run, and the events the turn streams. Task: RAG-6.10 (ADR-148).

The compiled graph holds no collaborator: each request hands its own `ChatService`, grader and reformulator in through `TurnContext`, because those are
built per request and the chat tests replace them with `dependency_overrides`.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol, TypedDict

from app.services.chat.chat import ChatService
from app.services.chat.chat_history import StoredTurn
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating


class RAGState(TypedDict, total=False):
    """What one step hands to the next. The input holds `question` and `history`; the steps add the rest."""

    # The user's question: what the prompt, the stored turn and the trace keep.
    question: str
    history: list[StoredTurn]
    # The question made standalone by the rewrite (6.4), or `question`: what the grader judges against.
    standalone: str
    # What the next search reads: `standalone` at first, then a reformulation.
    search_query: str
    # Every query searched so far, for the reformulator and for the repeat check.
    tried: list[str]
    chunks: list[RetrievedChunk]
    # Searches done, and the most retries the grader allows (0 while the technique is off).
    attempts: int
    max_retries: int
    accepted: bool
    repeat: bool
    # The client left (`TurnContext.stop`): the steps that would call a model or the database skip it and the turn ends as "not found", unread.
    abandoned: bool


@dataclass(frozen=True)
class ChunksEvent:
    """The chunks the answer is built from (none for "not found") and how many searches it took; sent once, before the first token."""

    chunks: list[RetrievedChunk]
    attempts: int


@dataclass(frozen=True)
class TokenEvent:
    """A piece of the answer, as `ChatService.stream_answer` yields it."""

    text: str


class TurnObserver(Protocol):
    """What the route wants to know while the turn runs (the trace of RAG-5.5); the steps call it and never read it."""

    def searching(self) -> None:
        """The first search is about to start: after the rewrite, so the `retrieval` step excludes it (ADR-139)."""

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        """The searches are over: these chunks go to the answer, after this many searches."""

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        """The model is about to be asked, with these chunks."""


class QuietObserver:
    """The observer that watches nothing: for a caller with no trace (the eval)."""

    def searching(self) -> None:
        return None

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        return None

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        return None


@dataclass
class TurnContext:
    """The collaborators of one run. `stop` is set by whoever abandons the turn: a graph stream that is only closed keeps its node running (R0)."""

    chat: ChatService
    grader: ChunkGrading
    reformulator: QueryReformulating
    observer: TurnObserver = field(default_factory=QuietObserver)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
