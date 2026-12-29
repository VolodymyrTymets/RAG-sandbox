"""`TurnConsumerService`: an event becomes memories, and what is skipped, committed or stops the run. Task: RAG-6.13 (ADR-151)."""

import asyncio
import logging
from collections.abc import Sequence

import psycopg
import pytest
from langgraph.store.base import BaseStore
from ollama import ResponseError
from utils.events import FakeEventConsumer
from utils.memory_recall import FakeMemoryRecall, memory_of
from utils.memory_store import FailingStore, new_store
from utils.tracing import FakeTracer

from app.core.errors import ServiceUnavailableError
from app.core.events import ConsumedEvent
from app.core.memory_store import MEMORY_NAMESPACE
from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.long_term_memory.memory_extractor import (
    MemoryExtractionSkipped,
    MemoryExtractionUnavailable,
    MemoryOp,
    MemoryPlan,
)
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.chat.long_term_memory.memory_writer import MemoryWriter
from app.services.chat.long_term_memory.turn_consumer import (
    TurnConsumerService,
    TurnConsumerUnavailable,
    TurnSummary,
)

ACCOUNT = "acct-1"
CHAT = "chat-1"
TURN = StoredTurn(
    "I use NestJS 11 with Prisma. How do I add a guard?", "Use @UseGuards()."
)


def event_of(seq: int = 2, offset: int = 0, account: str = ACCOUNT) -> ConsumedEvent:
    value = ChatTurnCompleted(account_id=account, session_id=CHAT, seq=seq)
    return ConsumedEvent(
        "chat.turn.completed",
        0,
        offset,
        CHAT.encode(),
        value.model_dump_json().encode(),
    )


class FakeTurns:
    """The chat tables as the consumer reads them: the turn of an id, or none; `error` is raised from every read."""

    def __init__(
        self, turn: StoredTurn | None = TURN, error: Exception | None = None
    ) -> None:
        self.turn = turn
        self.error = error
        self.reads: list[tuple[str, str, int]] = []

    async def read_turn(
        self, account_id: str, session_id: str, seq: int
    ) -> StoredTurn | None:
        self.reads.append((account_id, session_id, seq))
        if self.error is not None:
            raise self.error
        return self.turn


class FakeExtractor:
    """Gives `plan` (or raises `error`) and keeps what it was shown."""

    def __init__(
        self, plan: MemoryPlan | None = None, error: Exception | None = None
    ) -> None:
        self.plan = plan or MemoryPlan(
            ops=[MemoryOp(action="add", text="The user uses NestJS 11.")]
        )
        self.error = error
        self.calls: list[tuple[str, str, list[Memory]]] = []

    async def extract(
        self, question: str, answer: str, existing: Sequence[Memory]
    ) -> MemoryPlan:
        self.calls.append((question, answer, list(existing)))
        if self.error is not None:
            raise self.error
        return self.plan


class Harness:
    def __init__(
        self,
        events: list[ConsumedEvent],
        *,
        turns: FakeTurns | None = None,
        extractor: FakeExtractor | None = None,
        recall: FakeMemoryRecall | None = None,
        writer_store: BaseStore | None = None,
        tracer: FakeTracer | None = None,
    ) -> None:
        self.bus = FakeEventConsumer(events)
        self.turns = turns or FakeTurns()
        self.extractor = extractor or FakeExtractor()
        self.recall = recall or FakeMemoryRecall()
        self.store = new_store()
        self.service = TurnConsumerService(
            self.bus,
            self.turns,
            self.recall,
            self.extractor,
            MemoryWriter(writer_store or self.store, 100, 300),
            poll_seconds=0,
            chat_tracer=tracer,
        )

    async def run(self) -> TurnSummary:
        return await asyncio.wait_for(self.service.run(self.bus.stop), 5)

    async def stored(self) -> list[str]:
        found = await self.store.asearch((MEMORY_NAMESPACE, ACCOUNT), limit=100)
        return sorted(item.value["text"] for item in found)


async def test_an_event_is_read_extracted_written_and_then_committed() -> None:
    harness = Harness([event_of()])

    summary = await harness.run()

    assert harness.turns.reads == [(ACCOUNT, CHAT, 2)]
    assert harness.extractor.calls == [(TURN.question, TURN.answer, [])]
    assert await harness.stored() == ["The user uses NestJS 11."]
    assert (summary, len(harness.bus.commits)) == (TurnSummary(1, 1, 0), 1)


async def test_the_nearest_existing_memories_are_what_the_extractor_is_shown() -> None:
    near = [memory_of("The user uses Prisma.")]
    harness = Harness([event_of()], recall=FakeMemoryRecall(near))

    await harness.run()

    assert harness.recall.calls == [(ACCOUNT, TURN.question)]
    assert harness.extractor.calls[0][2] == near


async def test_the_same_event_delivered_twice_with_the_same_plan_adds_one_memory() -> (
    None
):
    harness = Harness([event_of(offset=0), event_of(offset=1)])

    summary = await harness.run()

    assert await harness.stored() == ["The user uses NestJS 11."]
    assert (summary.handled, len(harness.bus.commits)) == (2, 2)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(b"not json", id="not json"),
        pytest.param(b'{"account_id": "a"}', id="a missing field"),
        pytest.param(
            b'{"account_id":"a","session_id":"c","seq":2,"question":"q"}',
            id="a field the contract has not",
        ),
        pytest.param(None, id="no value"),
        pytest.param(
            b'{"account_id":"a","session_id":"c","seq":9223372036854775808}',
            id="a seq no message can have",
        ),
    ],
)
async def test_an_invalid_event_is_skipped_and_committed(value: bytes | None) -> None:
    harness = Harness([ConsumedEvent("chat.turn.completed", 0, 0, b"k", value)])

    summary = await harness.run()

    assert (summary, len(harness.bus.commits), harness.turns.reads) == (
        TurnSummary(0, 0, 1),
        1,
        [],
    )


async def test_an_id_with_a_nul_byte_is_skipped_before_it_reaches_a_query() -> None:
    harness = Harness([event_of(account="acct\x001")])

    summary = await harness.run()

    assert (summary.skipped, harness.turns.reads, len(harness.bus.commits)) == (
        1,
        [],
        1,
    )


async def test_a_turn_that_is_gone_is_skipped_and_committed() -> None:
    # A soft-deleted account, chat or message: `read_turn` finds nothing, and no model is asked.
    harness = Harness([event_of()], turns=FakeTurns(turn=None))

    summary = await harness.run()

    assert (summary.skipped, harness.extractor.calls, len(harness.bus.commits)) == (
        1,
        [],
        1,
    )


async def test_a_turn_the_model_garbles_is_skipped_and_committed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    harness = Harness(
        [event_of()], extractor=FakeExtractor(error=MemoryExtractionSkipped())
    )

    summary = await harness.run()

    assert (summary.skipped, await harness.stored(), len(harness.bus.commits)) == (
        1,
        [],
        1,
    )
    assert TURN.question not in caplog.text


async def test_a_model_that_is_down_stops_the_run_before_the_commit() -> None:
    harness = Harness(
        [event_of()],
        extractor=FakeExtractor(error=MemoryExtractionUnavailable("ConnectError")),
    )

    with pytest.raises(MemoryExtractionUnavailable):
        await harness.run()

    assert harness.bus.commits == []


async def test_a_store_that_is_down_stops_the_run_before_the_commit() -> None:
    harness = Harness([event_of()], writer_store=FailingStore(OSError("down")))

    with pytest.raises(TurnConsumerUnavailable, match="OSError"):
        await harness.run()

    assert harness.bus.commits == []


async def test_chat_tables_that_do_not_answer_stop_the_run_with_the_class_only() -> (
    None
):
    harness = Harness([event_of()], turns=FakeTurns(error=OSError("10.0.0.1 refused")))

    with pytest.raises(TurnConsumerUnavailable) as raised:
        await harness.run()

    assert (str(raised.value), harness.bus.commits) == ("OSError", [])


async def test_a_recall_that_does_not_answer_stops_the_run_before_the_commit() -> None:
    harness = Harness([event_of()], recall=FakeMemoryRecall(down=True))

    with pytest.raises(TurnConsumerUnavailable):
        await harness.run()

    assert harness.bus.commits == []


async def test_the_run_ends_with_status_when_the_stop_flag_is_set_before_any_event() -> (
    None
):
    harness = Harness([])
    harness.bus.stop.set()

    assert await harness.run() == TurnSummary(0, 0, 0)


class ScriptedRecall(FakeMemoryRecall):
    """A recall that gives its outcomes in order (an exception is raised, a list is returned); the last one repeats. Keeps every call."""

    def __init__(self, *outcomes: object) -> None:
        super().__init__()
        self._outcomes = list(outcomes)

    async def recall(self, account_id: str, query: str) -> list[Memory]:
        self.calls.append((account_id, query))
        outcome = (
            self._outcomes.pop(0) if len(self._outcomes) > 1 else self._outcomes[0]
        )
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, list)
        return outcome


def refused_by(cause: Exception) -> ServiceUnavailableError:
    """What `MemoryRecall` raises: a 503 that keeps the library's error as its cause."""
    error = ServiceUnavailableError()
    error.__cause__ = cause
    return error


async def test_a_turn_the_embedding_model_refuses_is_retried_then_probed_then_skipped() -> (
    None
):
    # The question fails twice, the harmless probe works: this turn alone is refused, the run goes on and commits.
    recall = ScriptedRecall(
        refused_by(ResponseError("bad input", 400)),
        refused_by(ResponseError("bad input", 400)),
        [],
    )
    harness = Harness([event_of()], recall=recall)

    summary = await harness.run()

    assert [query for _account, query in recall.calls] == [
        TURN.question,
        TURN.question,
        "ping",
    ]
    assert (summary, len(harness.bus.commits), harness.extractor.calls) == (
        TurnSummary(0, 0, 1),
        1,
        [],
    )


async def test_a_refusal_that_goes_away_on_the_second_try_is_an_ordinary_turn() -> None:
    recall = ScriptedRecall(refused_by(ResponseError("busy", 500)), [])
    harness = Harness([event_of()], recall=recall)

    summary = await harness.run()

    assert (summary.handled, await harness.stored()) == (
        1,
        ["The user uses NestJS 11."],
    )


async def test_a_model_that_refuses_the_probe_too_stops_the_run_before_the_commit() -> (
    None
):
    recall = ScriptedRecall(refused_by(ResponseError("gone", 500)))
    harness = Harness([event_of()], recall=recall)

    with pytest.raises(TurnConsumerUnavailable, match="ResponseError"):
        await harness.run()

    assert harness.bus.commits == []


async def test_a_text_postgres_refuses_is_skipped_at_once_with_no_retry() -> None:
    recall = ScriptedRecall(refused_by(psycopg.errors.DataError("bad")))
    harness = Harness([event_of()], recall=recall)

    summary = await harness.run()

    assert (summary.skipped, len(recall.calls), len(harness.bus.commits)) == (1, 1, 1)


async def test_the_writer_refused_by_the_model_is_retried_and_a_probe_decides() -> None:
    harness = Harness(
        [event_of()], writer_store=FailingStore(ResponseError("bad", 500))
    )

    summary = await harness.run()

    # The store refuses every call, but the probe goes through the recall (a fake that works): the turn is skipped, not the run stopped.
    assert (summary.skipped, len(harness.bus.commits)) == (1, 1)


async def test_a_handled_turn_is_traced_with_what_was_found_and_proposed() -> None:
    tracer = FakeTracer()
    near = [memory_of("The user uses Prisma.")]
    harness = Harness([event_of()], recall=FakeMemoryRecall(near), tracer=tracer)

    await harness.run()

    (trace,) = tracer.memory_traces
    assert (trace.question, trace.session_id, trace.seq) == (TURN.question, CHAT, 2)
    assert [memory.text for memory in trace.found or []] == ["The user uses Prisma."]
    assert [(op.action, op.text) for op in trace.operations or []] == [
        ("add", "The user uses NestJS 11.")
    ]
    assert (trace.applied, trace.dropped, trace.outcome) == (1, 0, "ok")


async def test_a_turn_the_model_garbles_is_traced_as_ended_with_a_note() -> None:
    tracer = FakeTracer()
    harness = Harness(
        [event_of()],
        extractor=FakeExtractor(error=MemoryExtractionSkipped()),
        tracer=tracer,
    )

    await harness.run()

    (trace,) = tracer.memory_traces
    assert (trace.outcome, trace.note, trace.operations) == (
        "error",
        "no usable plan",
        None,
    )


async def test_a_model_that_is_down_ends_the_trace_before_the_run_stops() -> None:
    tracer = FakeTracer()
    harness = Harness(
        [event_of()],
        extractor=FakeExtractor(error=MemoryExtractionUnavailable("ConnectError")),
        tracer=tracer,
    )

    with pytest.raises(MemoryExtractionUnavailable):
        await harness.run()

    (trace,) = tracer.memory_traces
    assert trace.outcome == "error"


async def test_an_event_that_is_not_a_turn_is_not_traced() -> None:
    tracer = FakeTracer()
    harness = Harness(
        [ConsumedEvent("chat.turn.completed", 0, 0, b"k", b"not json")], tracer=tracer
    )

    await harness.run()

    assert tracer.memory_traces == []
