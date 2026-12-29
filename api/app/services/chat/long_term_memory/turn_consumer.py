"""Reads `chat.turn.completed` events and updates the user's long-term memories from each turn. Task: RAG-6.13 (ADR-151).

The consumer pattern of `DocumentConsumerService` (ADR-118): one event at a time, committed after it is handled, so a crash in between reads it again
(at-least-once); a bad event is skipped and committed, because no dead-letter topic exists, and only a dead Kafka, Postgres or Ollama stops the run before
the commit. The event holds ids only: the turn is read from the chat tables, which is where a soft-deleted account, chat or message stops being read.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import psycopg
from ollama import ResponseError
from pydantic import ValidationError

from app.core.errors import ServiceUnavailableError
from app.core.events import ConsumedEvent, EventConsumer
from app.core.health import DEPENDENCY_ERRORS
from app.core.memory_store import MemoryStoreUnavailableError
from app.core.tracing import (
    ChatTracer,
    MemoryTrace,
    NoopTracer,
    TracedMemory,
    TracedOperation,
)
from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.long_term_memory.memory_extractor import (
    MemoryExtracting,
    MemoryExtractionSkipped,
)
from app.services.chat.long_term_memory.memory_recall import MemoryRecalling
from app.services.chat.long_term_memory.memory_writer import MemoryWriter

logger = logging.getLogger(__name__)

# A harmless account and question for the probe: the embedding model is asked for a vector, and the store has nothing under that namespace.
PROBE_ACCOUNT = "probe"
PROBE_QUERY = "ping"

# An unparseable event is logged by its key, which should be a chat id; this bounds what a malformed one can put in the log.
MAX_LOGGED_KEY_CHARS = 100


class TurnConsumerUnavailable(RuntimeError):
    """The chat tables do not answer. The message is the class of the cause, never its text (D8)."""


class TurnRefused(Exception):
    """The embedding model or Postgres refuses this turn's text although they answer a harmless one: the turn is skipped. The message is empty (D8)."""


class TurnReading(Protocol):
    """What the consumer reads the turn of an event with."""

    async def read_turn(
        self, account_id: str, session_id: str, seq: int
    ) -> StoredTurn | None: ...


@dataclass(frozen=True)
class TurnSummary:
    handled: int
    remembered: int
    skipped: int

    @property
    def events(self) -> int:
        return self.handled + self.skipped


class TurnConsumerService:
    def __init__(
        self,
        event_consumer: EventConsumer,
        turn_reader: TurnReading,
        memory_recall: MemoryRecalling,
        memory_extractor: MemoryExtracting,
        memory_writer: MemoryWriter,
        *,
        poll_seconds: float,
        chat_tracer: ChatTracer | None = None,
    ) -> None:
        self._chat_tracer: ChatTracer = chat_tracer or NoopTracer()
        self._event_consumer = event_consumer
        self._turn_reader = turn_reader
        self._memory_recall = memory_recall
        self._memory_extractor = memory_extractor
        self._memory_writer = memory_writer
        self._poll_seconds = poll_seconds

    async def run(self, stop: asyncio.Event) -> TurnSummary:
        """Handle events until `stop` is set; the event in hand is finished first.

        A broker, Ollama or database error ends the run before the commit, so the event is read again at the next start.
        """
        handled = remembered = skipped = 0
        while not stop.is_set():
            event = await self._event_consumer.poll(self._poll_seconds)
            if event is None:
                continue
            outcome = await self._handle(event)
            if outcome is None:
                skipped += 1
            else:
                handled += 1
                remembered += outcome
            # Committed after the event is handled, so a crash in between reads it again. A skipped event is committed too: one bad turn must not
            # block the partition.
            await self._event_consumer.commit(event)
        return TurnSummary(handled, remembered, skipped)

    async def _guarded[T](self, step: Callable[[], Awaitable[T]]) -> T:
        """Run a step that reads or writes the store, as the ingest consumer treats an embedding call (ADR-118).

        An error answer of the embedding model is asked once more, then a harmless text is embedded: if that works, only this turn is refused (`TurnRefused`);
        if it fails, the model is down and the run stops before the commit. Postgres refusing a text (`DataError`) is the turn's fault at once. Anything else
        that means "not answering" stops the run. Without this, one text the model always refuses would be read again after every restart, for every user.
        """
        for attempt in (1, 2):
            try:
                return await step()
            except ServiceUnavailableError as error:
                cause: BaseException | None = error.__cause__
                refused = isinstance(cause, ResponseError)
                bad_text = isinstance(cause, psycopg.errors.DataError)
                name = type(cause).__name__ if cause else "ServiceUnavailableError"
            except MemoryStoreUnavailableError as error:
                refused = error.model_refused
                bad_text = False
                name = str(error)
            if bad_text:
                raise TurnRefused
            if not refused:
                raise TurnConsumerUnavailable(name)
            if attempt == 1:
                logger.warning("the embedding model refused a turn, trying once more")
                continue
            await self._probe_or_raise()
            raise TurnRefused
        raise TurnRefused

    async def _probe_or_raise(self) -> None:
        try:
            await self._memory_recall.recall(PROBE_ACCOUNT, PROBE_QUERY)
        except ServiceUnavailableError as error:
            cause = error.__cause__
            raise TurnConsumerUnavailable(
                type(cause).__name__ if cause else "ServiceUnavailableError"
            ) from None

    async def _handle(self, event: ConsumedEvent) -> int | None:
        """The number of operations applied, or `None` for an event that was skipped (and logged)."""
        # Nothing is traced for an event that is not a readable turn; the trace starts with the turn, so it always has its question.
        try:
            turn_event = ChatTurnCompleted.model_validate_json(event.value or b"")
        except ValidationError:
            # Neither the error nor the value is logged: both repeat what was in the event. Its key is a chat id.
            key = (
                "none"
                if event.key is None
                else event.key.decode("utf-8", errors="replace")[:MAX_LOGGED_KEY_CHARS]
            )
            logger.warning(
                "skipped an invalid turn event at offset %d (key %s)",
                event.offset,
                key,
            )
            return None
        # Postgres refuses a NUL byte in a query; uncaught, the lookup would end the process before the commit and a restart would read the event again for ever.
        if "\x00" in turn_event.account_id or "\x00" in turn_event.session_id:
            logger.warning(
                "skipped a turn event at offset %d: an id is not valid", event.offset
            )
            return None
        try:
            turn = await self._turn_reader.read_turn(
                turn_event.account_id, turn_event.session_id, turn_event.seq
            )
        except DEPENDENCY_ERRORS as error:
            raise TurnConsumerUnavailable(type(error).__name__) from None
        if turn is None:
            logger.info(
                "skipped turn %d of a chat: it is gone, or its account or chat was deleted",
                turn_event.seq,
            )
            return None
        trace = self._chat_tracer.start_memory_extract(
            turn.question,
            account_id=turn_event.account_id,
            session_id=turn_event.session_id,
            seq=turn_event.seq,
        )
        try:
            return await self._remember(turn_event, turn, trace)
        except BaseException:
            # A dead service stops the run before the commit: the trace says the turn was not finished. Only the first end counts.
            trace.end("error", "stopped before the turn was finished")
            raise

    async def _remember(
        self, turn_event: ChatTurnCompleted, turn: StoredTurn, trace: MemoryTrace
    ) -> int | None:
        try:
            existing = await self._guarded(
                lambda: self._memory_recall.recall(turn_event.account_id, turn.question)
            )
            try:
                plan = await self._memory_extractor.extract(
                    turn.question, turn.answer, existing
                )
            except MemoryExtractionSkipped:
                logger.warning(
                    "skipped turn %d of a chat: no usable plan", turn_event.seq
                )
                trace.end("error", "no usable plan")
                return None
            summary = await self._guarded(
                lambda: self._memory_writer.apply(
                    turn_event.account_id, turn_event.session_id, turn_event.seq, plan
                )
            )
        except TurnRefused:
            logger.warning(
                "skipped turn %d of a chat: the store or the embedding model refuses its text",
                turn_event.seq,
            )
            trace.end("error", "the store or the embedding model refused the text")
            return None
        trace.written(
            [TracedMemory(memory.key, memory.text) for memory in existing],
            [TracedOperation(op.action, op.key, op.text) for op in plan.ops],
            summary.applied,
            summary.dropped,
        )
        trace.end("ok")
        logger.info(
            "turn %d of a chat: %d memories added, %d updated, %d deleted, %d dropped",
            turn_event.seq,
            summary.added,
            summary.updated,
            summary.deleted,
            summary.dropped,
        )
        return summary.applied
