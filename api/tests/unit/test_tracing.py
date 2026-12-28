"""RAG-5.5: the tracer seam. The Langfuse SDK is real; only the sending of its spans is replaced."""

import json
import logging
import threading
from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from langfuse import Langfuse
from opentelemetry import trace as otel_trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from app.config import Settings
from app.core.tracing import (
    LangfuseTracer,
    NoopTracer,
    Outcome,
    TracedChunk,
    TracedMemory,
    TracedOperation,
    create_tracer,
)

CHUNK = TracedChunk("c1", "guards.md", ("Guards", "Roles"), 0.25, "A guard is a class.")
PROMPT = [{"role": "system", "content": "Answer."}, {"role": "human", "content": "Q?"}]


def traced_settings() -> Settings:
    # A key of its own per test: the SDK keeps one client per public key for the life of the process.
    return Settings(
        langfuse_base_url="http://localhost:3030",
        langfuse_public_key=SecretStr(f"pk-lf-{uuid4()}"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


def by_name(spans: tuple[ReadableSpan, ...]) -> dict[str, ReadableSpan]:
    return {span.name: span for span in spans}


def attribute(span: ReadableSpan, key: str) -> object:
    assert span.attributes is not None
    return span.attributes.get(f"langfuse.observation.{key}")


def test_without_settings_there_is_no_tracing() -> None:
    assert isinstance(create_tracer(Settings()), NoopTracer)


async def test_an_answered_chat_is_one_trace_with_its_two_steps(
    exporter: InMemorySpanExporter,
) -> None:
    global_provider = otel_trace.get_tracer_provider()
    tracer = create_tracer(traced_settings(), span_exporter=exporter)

    trace = tracer.start_chat("What is a guard?", account_id="a1", session_id=None)
    trace.retrieved([CHUNK], 1)
    trace.generation_started("qwen3:8b", PROMPT)
    trace.first_token()
    trace.generation_ended("A class.")
    trace.stored("s9")
    trace.end("A class.", "ok")
    trace.end("ignored", "error")
    await tracer.close()

    spans = by_name(exporter.get_finished_spans())
    assert sorted(spans) == ["chat", "generation", "retrieval"]
    chat, retrieval, generation = (
        spans["chat"],
        spans["retrieval"],
        spans["generation"],
    )
    assert chat.context is not None
    assert retrieval.parent is not None
    assert generation.parent is not None
    assert retrieval.parent.span_id == chat.context.span_id
    assert generation.parent.span_id == chat.context.span_id
    assert attribute(chat, "input") == "What is a guard?"
    assert attribute(chat, "output") == "A class."
    # The SDK stores each metadata value as JSON.
    assert json.loads(str(attribute(chat, "metadata.account_id"))) == "a1"
    assert json.loads(str(attribute(chat, "metadata.session_id"))) == "s9"
    assert attribute(chat, "level") is None
    assert json.loads(str(attribute(retrieval, "output"))) == [
        {
            "chunk_id": "c1",
            "source_path": "guards.md",
            "headings": ["Guards", "Roles"],
            "distance": 0.25,
            "text": "A guard is a class.",
        }
    ]
    assert attribute(generation, "model.name") == "qwen3:8b"
    assert json.loads(str(attribute(generation, "input"))) == PROMPT
    assert attribute(generation, "output") == "A class."
    assert attribute(generation, "completion_start_time") is not None
    assert generation.end_time is not None
    assert chat.end_time is not None
    assert generation.end_time < chat.end_time
    # The SDK must not have taken the global provider.
    assert otel_trace.get_tracer_provider() is global_provider


@pytest.mark.parametrize(
    ("outcome", "level"), [("error", "ERROR"), ("cancelled", "WARNING")]
)
async def test_a_chat_that_stops_in_retrieval_marks_the_open_steps(
    exporter: InMemorySpanExporter, outcome: Outcome, level: str
) -> None:
    tracer = create_tracer(traced_settings(), span_exporter=exporter)

    trace = tracer.start_chat("Q?", account_id="a1", session_id="s1")
    trace.end("", outcome)
    await tracer.close()

    spans = by_name(exporter.get_finished_spans())
    assert sorted(spans) == ["chat", "retrieval"]
    assert [attribute(span, "level") for span in spans.values()] == [level, level]
    assert [attribute(span, "status_message") for span in spans.values()] == [
        outcome,
        outcome,
    ]


async def test_close_does_not_wait_for_a_server_that_does_not_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    unblock = threading.Event()
    client = create_autospec(Langfuse, instance=True)
    client.shutdown.side_effect = lambda: unblock.wait(30)
    tracer = LangfuseTracer(client, shutdown_wait=0.05)

    try:
        with caplog.at_level(logging.WARNING, logger="app.core.tracing"):
            await tracer.close()
    finally:
        unblock.set()

    assert "unsent traces are lost" in caplog.text


async def test_recalled_memories_are_a_step_with_their_own_text_and_time(
    exporter: InMemorySpanExporter,
) -> None:
    tracer = create_tracer(traced_settings(), span_exporter=exporter)

    trace = tracer.start_chat("Q?", account_id="a1", session_id="s1")
    trace.recalled([TracedMemory("k1", "The user uses Prisma.")], 0.25)
    trace.retrieved([CHUNK], 1)
    trace.end("A.", "ok")
    await tracer.close()

    spans = by_name(exporter.get_finished_spans())
    assert sorted(spans) == ["chat", "recall", "retrieval"]
    recall = spans["recall"]
    assert recall.parent is not None
    assert spans["chat"].context is not None
    assert recall.parent.span_id == spans["chat"].context.span_id
    assert json.loads(str(attribute(recall, "output"))) == [
        {"key": "k1", "text": "The user uses Prisma."}
    ]
    assert json.loads(str(attribute(recall, "metadata.count"))) == 1
    assert json.loads(str(attribute(recall, "metadata.duration_ms"))) == 250


async def test_a_memory_extract_is_one_trace_with_a_write_step(
    exporter: InMemorySpanExporter,
) -> None:
    tracer = create_tracer(traced_settings(), span_exporter=exporter)

    trace = tracer.start_memory_extract("Q?", account_id="a1", session_id="s1", seq=4)
    trace.written(
        [TracedMemory("k1", "The user uses Prisma.")],
        [TracedOperation("add", None, "The user prefers short answers.")],
        1,
        0,
    )
    trace.end("ok")
    trace.end("error")
    await tracer.close()

    spans = by_name(exporter.get_finished_spans())
    assert sorted(spans) == ["memory-extract", "write"]
    root, write = spans["memory-extract"], spans["write"]
    assert root.context is not None and write.parent is not None
    assert write.parent.span_id == root.context.span_id
    assert attribute(root, "input") == "Q?"
    assert json.loads(str(attribute(root, "metadata.seq"))) == 4
    assert attribute(root, "level") is None
    assert json.loads(str(attribute(write, "output"))) == [
        {"action": "add", "key": None, "text": "The user prefers short answers."}
    ]
    assert json.loads(str(attribute(write, "metadata.applied"))) == 1


async def test_a_memory_extract_that_ends_early_says_why(
    exporter: InMemorySpanExporter,
) -> None:
    tracer = create_tracer(traced_settings(), span_exporter=exporter)

    trace = tracer.start_memory_extract("Q?", account_id="a1", session_id="s1", seq=2)
    trace.end("error", "no usable plan")
    await tracer.close()

    (root,) = exporter.get_finished_spans()
    assert attribute(root, "level") == "ERROR"
    assert json.loads(str(attribute(root, "metadata.note"))) == "no usable plan"


async def test_without_settings_the_memory_trace_does_nothing() -> None:
    trace = NoopTracer().start_memory_extract(
        "Q?", account_id="a1", session_id="s1", seq=1
    )

    trace.written([], [], 0, 0)
    trace.end("ok")
