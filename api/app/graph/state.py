"""What the steps of the chat turn share: the state, the collaborators of one run, and the events the turn streams. Task: RAG-6.10 (ADR-148).

The compiled graph holds no collaborator: each request hands its own `ChatService`, grader and reformulator in through `TurnContext`, because those are
built per request and the chat tests replace them with `dependency_overrides`.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Annotated, Protocol, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.long_term_memory.memory_recall import Memory, MemoryRecalling
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating


class RAGState(TypedDict, total=False):
    """What one step hands to the next. The input holds `question` and `history`; the steps add the rest."""

    # The user's question: what the prompt, the stored turn and the trace keep.
    question: str
    history: list[StoredTurn]
    # The summary of the turns older than `history` (RAG-6.12), or empty: the rewrite reads it with them.
    summary: str
    # What the user's long-term memory holds that is near the question (RAG-6.13): read by the rewrite only. Here and never in `ConversationState`,
    # so no recalled text reaches a checkpoint, which no delete of a memory would reach.
    memories: list[Memory]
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
    # What the turn answered, written by `generate` or `not_found` and read by the conversation graph to remember the turn (RAG-6.12).
    answer: str


class ConversationState(TypedDict, total=False):
    """What the chat keeps for one chat session, a thread of the checkpointer (RAG-6.12, ADR-150).

    `messages`, `summary` and `turns` outlive the turn. `question`, `answer` and `abandoned` are checkpointed too but overwritten each run (`load` resets
    them), so a turn that ends early never leaves the last turn's values to the next one. The inner turn graph's own keys (the chunks, the attempts) are
    not here: they are rebuilt by its `rewrite` and never persisted.
    """

    # The last turns as a human and an AI message each, oldest first; `add_messages` merges by id and `RemoveMessage` drops one.
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str
    # How many stored turns of this chat the state accounts for: when it differs from the chat tables the state is rebuilt from them.
    turns: int
    question: str
    answer: str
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

    def recalled(self, memories: Sequence[Memory], seconds: float) -> None:
        """The user's memories found before the rewrite (RAG-6.13), and how long it took: reported only when there are some, so a turn with none is traced as before."""

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        """The searches are over: these chunks go to the answer, after this many searches."""

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        """The model is about to be asked, with these chunks."""


class TurnMemory(Protocol):
    """What the conversation graph reads from the chat tables when its state is missing or stale: one chat of one account (RAG-6.12)."""

    async def count_turns(self) -> int:
        """How many complete turns the chat holds; 0 for a chat that does not exist yet."""

    async def recent_turns(self, n: int) -> list[StoredTurn]:
        """The last `n` complete turns, oldest first."""


class QuietObserver:
    """The observer that watches nothing: for a caller with no trace (the eval)."""

    def searching(self) -> None:
        return None

    def recalled(self, memories: Sequence[Memory], seconds: float) -> None:
        return None

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        return None

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        return None


@dataclass
class TurnContext:
    """The collaborators of one run. `stop` is set by whoever abandons the turn: a graph stream that is only closed keeps its node running (R0)."""

    chat: ChatService
    chunk_grader: ChunkGrading
    query_reformulator: QueryReformulating
    observer: TurnObserver = field(default_factory=QuietObserver)
    # `None` for a caller with no stored chat (the eval): its history then comes in with the input and `load` leaves it alone.
    memory: TurnMemory | None = None
    # RAG-6.13: whose memories the `recall` step reads. `None` for a caller with no account (the eval): no embedding and no store read.
    account_id: str | None = None
    memory_recall: MemoryRecalling | None = None
    stop: asyncio.Event = field(default_factory=asyncio.Event)
