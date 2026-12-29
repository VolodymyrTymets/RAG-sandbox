"""The trace observer's `recall` report: held until the trace starts, so `retrieval` still excludes the rewrite (RAG-6.13, ADR-132, ADR-139)."""

from datetime import UTC, datetime
from unittest.mock import create_autospec

from utils.tracing import FakeTracer

from app.core.tracing import TracedMemory
from app.services.chat.chat import ChatService
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.chat.tracing.trace_observer import TraceObserver
from app.services.chat.tracing.turn_trace import TurnTrace

MEMORY = Memory("k1", "The user uses Prisma.", datetime(2026, 12, 28, 10, tzinfo=UTC))


def observer(tracer: FakeTracer) -> TraceObserver:
    traced = TraceObserver(
        TurnTrace(tracer), create_autospec(ChatService, instance=True), "qwen3:8b"
    )
    traced.begin("How do I connect?", "a1", "s1")
    return traced


def test_nothing_is_traced_until_the_first_search() -> None:
    tracer = FakeTracer()
    traced = observer(tracer)

    traced.recalled([MEMORY], 0.12)

    assert tracer.traces == []


def test_the_recall_is_written_when_the_trace_starts() -> None:
    tracer = FakeTracer()
    traced = observer(tracer)

    traced.recalled([MEMORY], 0.12)
    traced.searching()

    (trace,) = tracer.traces
    assert trace.recall == [TracedMemory("k1", "The user uses Prisma.")]
    assert trace.steps == ["recalled"]


def test_a_turn_with_no_memory_is_traced_as_before() -> None:
    tracer = FakeTracer()
    traced = observer(tracer)

    traced.searching()

    (trace,) = tracer.traces
    assert trace.recall is None
    assert trace.steps == []
